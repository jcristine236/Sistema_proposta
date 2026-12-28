from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from cadastros.models import Categoria, Cliente
from core.datas import hoje
from core.models import Auditoria

from . import servicos
from .forms import ChaveForm, DispositivoForm, chaves_disponiveis
from .models import Ativacao, Chave, Dispositivo, Produto, Transferencia


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("jessica", password="segredo123")
        self.client.force_login(self.user)
        tipo = Categoria.objects.get(nome="Microsoft 365 / Office")
        self.office = Produto.objects.create(nome="Office 2021 Pro Plus", tipo=tipo, estoque_minimo=2)
        self.caddi = Cliente.objects.create(nome="CADDI")          # a CADDI é cliente e dona do estoque
        self.cli = Cliente.objects.create(nome="Monteiro")
        self.pc = Dispositivo.objects.create(cliente=self.cli, nome="FINANCEIRO-01", usuario="Ana")
        self.k1 = Chave.objects.create(cliente=self.cli, produto=self.office, chave="AAAAA-11111")
        self.k2 = Chave.objects.create(cliente=self.cli, produto=self.office, chave="BBBBB-22222")
        self.estoque = Chave.objects.create(cliente=self.caddi, produto=self.office, chave="CADDI-00001")


class RegrasTest(Base):
    def test_situacoes(self):
        self.assertEqual(self.k1.situacao, "disponivel")
        servicos.ativar(self.k1, self.pc, self.user)
        self.k1.refresh_from_db()
        self.assertEqual(self.k1.situacao, "em_uso")
        self.assertEqual(set(Chave.objects.situacao("disponivel")), {self.k2, self.estoque})
        self.assertEqual(list(Chave.objects.situacao("em_uso")), [self.k1])

    def test_ativar_chave_do_estoque_transfere_para_o_cliente(self):
        servicos.ativar(self.estoque, self.pc, self.user)
        self.estoque.refresh_from_db()
        self.assertEqual(self.estoque.cliente, self.cli)
        t = Transferencia.objects.get()
        self.assertEqual((t.de, t.para), (self.caddi, self.cli))
        self.assertTrue(Auditoria.objects.filter(acao="transferiu", cliente=self.caddi).exists())   # aparece nos dois clientes
        self.assertTrue(Auditoria.objects.filter(acao="transferiu", cliente=self.cli).exists())

    def test_nao_transfere_chave_em_uso_em_outro_cliente(self):
        multi = Chave.objects.create(cliente=self.caddi, produto=self.office, chave="ESET-10", ativacoes_max=10)
        servicos.ativar(multi, Dispositivo.objects.create(cliente=self.caddi, nome="SRV-AD01"))
        with self.assertRaises(ValidationError):
            servicos.ativar(multi, self.pc)

    def test_transferir_manual(self):
        servicos.transferir(self.k2, self.caddi, self.user, observacao="devolvida ao estoque")
        self.k2.refresh_from_db()
        self.assertEqual(self.k2.cliente, self.caddi)
        servicos.ativar(self.k1, self.pc)
        with self.assertRaises(ValidationError):      # em uso no cliente atual: precisa desativar antes
            servicos.transferir(self.k1, self.caddi)

    def test_nao_ativa_duas_vezes_chave_unica(self):
        servicos.ativar(self.k1, self.pc)
        with self.assertRaises(ValidationError):
            servicos.ativar(self.k1, Dispositivo.objects.create(cliente=self.cli, nome="RH-02"))

    def test_chave_multipla(self):
        eset = Chave.objects.create(cliente=self.cli, produto=self.office, chave="ESET-2", ativacoes_max=2)
        servicos.ativar(eset, self.pc)
        self.assertEqual(eset.situacao, "disponivel")
        servicos.ativar(eset, Dispositivo.objects.create(cliente=self.cli, nome="X"))
        self.assertEqual(Chave.objects.get(pk=eset.pk).situacao, "em_uso")

    def test_desativar_mantem_historico_e_volta_disponivel(self):
        a = servicos.ativar(self.k1, self.pc)
        servicos.desativar(a, Ativacao.Motivo.FORMATACAO, self.user)
        self.assertEqual(Ativacao.objects.count(), 1)
        a.refresh_from_db()
        self.assertFalse(a.ativa)
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "disponivel")

    def test_troca_por_erro_de_licenca(self):
        a = servicos.ativar(self.k1, self.pc, self.user)
        nova = servicos.trocar(a, self.k2, Ativacao.Motivo.ERRO_LICENCA, self.user)
        a.refresh_from_db()
        self.assertEqual((a.substituida_por, nova.dispositivo, a.situacao), (nova, self.pc, "substituida"))
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "invalida")
        self.assertEqual(self.pc.ativacoes.count(), 2)

    def test_vencida_nao_ativa(self):
        k = Chave.objects.create(cliente=self.cli, produto=self.office, chave="ANUAL-1", modalidade="anual",
                                 vencimento=hoje() - timedelta(days=1))
        self.assertEqual(k.situacao, "vencida")
        with self.assertRaises(ValidationError):
            servicos.ativar(k, self.pc)

    def test_inutilizar_encerra_ativacoes(self):
        a = servicos.ativar(self.k1, self.pc)
        servicos.inutilizar(self.k1, "Bloqueada pela Microsoft", user=self.user)
        a.refresh_from_db()
        self.assertFalse(a.ativa)
        servicos.reativar_chave(self.k1)
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "disponivel")

    def test_nao_reduz_ativacoes_abaixo_do_uso(self):
        eset = Chave.objects.create(cliente=self.cli, produto=self.office, chave="ESET-5", ativacoes_max=5)
        servicos.ativar(eset, self.pc)
        servicos.ativar(eset, Dispositivo.objects.create(cliente=self.cli, nome="Y"))
        dados = {"produto": self.office.pk, "chave": "ESET-5", "modalidade": "perpetua", "ativacoes_max": 1, "avisar": "on"}
        f = ChaveForm(dados, instance=eset)
        self.assertFalse(f.is_valid())
        self.assertIn("ativacoes_max", f.errors)

    def test_nao_muda_cliente_de_dispositivo_com_licenca_ativa(self):
        servicos.ativar(self.k1, self.pc)
        f = DispositivoForm({"cliente": self.caddi.pk, "nome": self.pc.nome, "tipo": "desktop", "ativo": "on"}, instance=self.pc)
        self.assertFalse(f.is_valid())
        self.assertIn("cliente", f.errors)

    def test_disponiveis_do_cliente_e_do_estoque(self):
        outro = Cliente.objects.create(nome="Outro")
        Chave.objects.create(cliente=outro, produto=self.office, chave="DE-OUTRO")
        disp = list(chaves_disponiveis(self.cli))
        self.assertEqual([c.chave for c in disp], ["AAAAA-11111", "BBBBB-22222", "CADDI-00001"])  # do cliente primeiro


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   LICENCAS_NOTIFICAR_PARA=["interno@caddi.com.br"])
class TelasTest(Base):
    def test_paginas(self):
        a = servicos.ativar(self.k1, self.pc)
        urls = [reverse("estoque:chaves"), reverse("estoque:compra"), reverse("estoque:chave", args=[self.k1.pk]),
                reverse("estoque:chave_editar", args=[self.k1.pk]), reverse("estoque:chave_ativar", args=[self.k2.pk]),
                reverse("estoque:desativar", args=[a.pk]), reverse("estoque:trocar", args=[a.pk]),
                reverse("estoque:dispositivos"), reverse("estoque:dispositivo", args=[self.pc.pk]),
                reverse("estoque:dispositivo_novo"), reverse("estoque:produtos"), reverse("estoque:produto_novo"),
                reverse("estoque:chaves_exportar"), self.cli.get_absolute_url() + "?aba=licencas",
                self.cli.get_absolute_url() + "?aba=dispositivos", reverse("core:inicio")]
        for u in urls:
            self.assertEqual(self.client.get(u).status_code, 200, u)
        for p in ["?situacao=disponivel", "?situacao=em_uso", "?situacao=vencida", "?situacao=invalida",
                  f"?produto={self.office.pk}", f"?cliente={self.cli.pk}", "?q=FINANCEIRO", "?ordem=vencimento", "?ordem=cliente"]:
            self.assertEqual(self.client.get(reverse("estoque:chaves") + p).status_code, 200, p)

    def test_cadastro_em_lote_no_estoque_da_caddi(self):
        r = self.client.post(reverse("estoque:compra"), {
            "cliente": self.caddi.pk, "produto": self.office.pk, "chaves": "CCC-1\nCCC-2\n\nCCC-3\nCCC-2",
            "modalidade": "perpetua", "ativacoes_max": 1, "data_compra": "2026-11-30", "valor": "899.90"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Chave.objects.filter(chave__startswith="CCC-", cliente=self.caddi).count(), 3)
        r = self.client.post(reverse("estoque:compra"), {"cliente": self.caddi.pk, "produto": self.office.pk, "chaves": "CCC-1",
                                                         "modalidade": "perpetua", "ativacoes_max": 1})
        self.assertEqual(r.status_code, 200)

    def test_ativar_criando_dispositivo(self):
        r = self.client.post(reverse("estoque:chave_ativar", args=[self.estoque.pk]), {
            "cliente": self.cli.pk, "dispositivo": "", "novo_nome": "NOTE-JOAO", "novo_tipo": "notebook", "data": hoje().isoformat()})
        self.assertEqual(r.status_code, 302)
        d = Dispositivo.objects.get(nome="NOTE-JOAO")
        self.assertTrue(d.ativacoes.filter(chave=self.estoque, desativada_em__isnull=True).exists())
        self.assertEqual(Chave.objects.get(pk=self.estoque.pk).cliente, self.cli)

    def test_trocar_com_chave_nova_pela_tela(self):
        a = servicos.ativar(self.k1, self.pc)
        r = self.client.post(reverse("estoque:trocar", args=[a.pk]), {
            "origem": "nova", "nova_chave": "ZZZZZ-99999", "nova_valor": "950", "motivo": "erro_licenca",
            "destino_antiga": "inutilizar", "data": hoje().isoformat()})
        self.assertEqual(r.status_code, 302)
        nova = Chave.objects.get(chave="ZZZZZ-99999")
        self.assertEqual((nova.produto, nova.cliente), (self.office, self.cli))
        self.assertTrue(self.pc.ativacoes.filter(chave=nova, desativada_em__isnull=True).exists())
        self.assertTrue(Chave.objects.get(pk=self.k1.pk).invalida)

    def test_desativar_pela_tela(self):
        a = servicos.ativar(self.k1, self.pc)
        r = self.client.post(reverse("estoque:desativar", args=[a.pk]), {
            "motivo": "troca_equipamento", "destino": "estoque", "data": hoje().isoformat()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "disponivel")
        self.assertContains(self.client.get(reverse("estoque:dispositivo", args=[self.pc.pk])), "Desativada")

    def test_transferir_pela_tela(self):
        r = self.client.post(reverse("estoque:chave_transferir", args=[self.estoque.pk]), {"para": self.cli.pk, "data": hoje().isoformat()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Chave.objects.get(pk=self.estoque.pk).cliente, self.cli)

    def test_nao_abre_ativacao_de_chave_inutilizada(self):
        servicos.inutilizar(self.k1, "bloqueada")
        r = self.client.get(reverse("estoque:chave_ativar", args=[self.k1.pk]))
        self.assertRedirects(r, reverse("estoque:chave", args=[self.k1.pk]))

    def test_nao_exclui_com_historico(self):
        servicos.ativar(self.k1, self.pc)
        self.client.post(reverse("estoque:chave_excluir", args=[self.k1.pk]))
        self.client.post(reverse("estoque:dispositivo_excluir", args=[self.pc.pk]))
        self.assertTrue(Chave.objects.filter(pk=self.k1.pk).exists())
        self.assertTrue(Dispositivo.objects.filter(pk=self.pc.pk).exists())

    def test_aviso_de_assinatura_no_email(self):
        from core import avisos
        ref = date(2026, 11, 30)
        Chave.objects.create(cliente=self.caddi, produto=self.office, chave="M365-ANUAL", modalidade="anual", vencimento=ref + timedelta(days=10))
        Chave.objects.create(cliente=self.caddi, produto=self.office, chave="PERPETUA", modalidade="perpetua", vencimento=ref + timedelta(days=10))
        Chave.objects.create(cliente=self.caddi, produto=self.office, chave="AUTO", modalidade="anual", vencimento=ref + timedelta(days=10), avisar=False)
        e = avisos.executar(ref)
        self.assertEqual(e.quantidade, 1)
        self.assertIn("M365-ANUAL", mail.outbox[0].alternatives[0][0])
        self.assertEqual(avisos.executar(ref).status, "nada")


class AuditoriaTransferenciaTest(Base):
    def test_transferencia_aparece_uma_vez_na_licenca_e_nos_dois_clientes(self):
        from core.auditoria import historico_de
        servicos.transferir(self.estoque, self.cli, self.user)
        self.assertEqual([r.acao for r in historico_de(self.estoque)], ["transferiu"])
        self.assertTrue(self.caddi.auditoria.filter(acao="transferiu").exists())
        self.assertTrue(self.cli.auditoria.filter(acao="transferiu").exists())
