from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from licencas.models import Cliente, TipoLicenca, hoje

from . import servicos
from .models import Ativacao, Chave, Dispositivo, Produto


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("jessica", password="segredo123")
        self.client.force_login(self.user)
        tipo = TipoLicenca.objects.get(nome="Microsoft 365 / Office")
        self.office = Produto.objects.create(nome="Office 2021 Pro Plus", tipo=tipo, estoque_minimo=2)
        self.cli = Cliente.objects.create(nome="Monteiro")
        self.pc = Dispositivo.objects.create(cliente=self.cli, nome="FINANCEIRO-01", usuario="Ana")
        self.k1 = Chave.objects.create(produto=self.office, chave="AAAAA-11111")
        self.k2 = Chave.objects.create(produto=self.office, chave="BBBBB-22222")


class RegrasTest(Base):
    def test_situacoes(self):
        self.assertEqual(self.k1.situacao, "disponivel")
        servicos.ativar(self.k1, self.pc, self.user)
        self.k1.refresh_from_db()
        self.assertEqual(self.k1.situacao, "em_uso")
        self.assertEqual(list(Chave.objects.situacao("disponivel")), [self.k2])
        self.assertEqual(list(Chave.objects.situacao("em_uso")), [self.k1])

    def test_nao_ativa_duas_vezes_chave_unica(self):
        servicos.ativar(self.k1, self.pc)
        outro = Dispositivo.objects.create(cliente=self.cli, nome="RH-02")
        with self.assertRaises(ValidationError):
            servicos.ativar(self.k1, outro)

    def test_chave_multipla(self):
        eset = Chave.objects.create(produto=self.office, chave="ESET-10", ativacoes_max=2)
        servicos.ativar(eset, self.pc)
        self.assertEqual(eset.situacao, "disponivel")
        servicos.ativar(eset, Dispositivo.objects.create(cliente=self.cli, nome="X"))
        self.assertEqual(Chave.objects.get(pk=eset.pk).situacao, "em_uso")

    def test_desativar_mantem_historico_e_volta_estoque(self):
        a = servicos.ativar(self.k1, self.pc)
        servicos.desativar(a, Ativacao.Motivo.FORMATACAO, self.user)
        self.assertEqual(Ativacao.objects.count(), 1)          # não apaga
        a.refresh_from_db()
        self.assertFalse(a.ativa)
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "disponivel")

    def test_desativar_inutilizando(self):
        a = servicos.ativar(self.k1, self.pc)
        servicos.desativar(a, Ativacao.Motivo.ERRO_LICENCA, inutilizar_chave=True)
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "invalida")
        with self.assertRaises(ValidationError):
            servicos.ativar(Chave.objects.get(pk=self.k1.pk), self.pc)

    def test_troca_por_erro_de_licenca(self):
        a = servicos.ativar(self.k1, self.pc, self.user)
        nova = servicos.trocar(a, self.k2, Ativacao.Motivo.ERRO_LICENCA, self.user)
        a.refresh_from_db()
        self.assertEqual(a.substituida_por, nova)
        self.assertEqual(nova.dispositivo, self.pc)            # mesmo dispositivo
        self.assertEqual(a.situacao, "substituida")
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "invalida")
        self.assertEqual(Chave.objects.get(pk=self.k2.pk).situacao, "em_uso")
        self.assertEqual(self.pc.ativacoes.count(), 2)         # histórico do dispositivo tem as duas

    def test_vencida_nao_ativa(self):
        k = Chave.objects.create(produto=self.office, chave="ANUAL-1", modalidade="anual",
                                 vencimento=date.today() - timedelta(days=1))
        self.assertEqual(k.situacao, "vencida")
        self.assertIn(k, Chave.objects.situacao("vencida"))
        with self.assertRaises(ValidationError):
            servicos.ativar(k, self.pc)

    def test_inutilizar_encerra_ativacoes(self):
        a = servicos.ativar(self.k1, self.pc)
        servicos.inutilizar(self.k1, "Bloqueada pela Microsoft")
        a.refresh_from_db()
        self.assertFalse(a.ativa)
        servicos.reativar_chave(self.k1)
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "disponivel")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   LICENCAS_NOTIFICAR_PARA=["interno@caddi.com.br"])
class TelasTest(Base):
    def test_paginas(self):
        a = servicos.ativar(self.k1, self.pc)
        urls = [reverse("estoque:painel"), reverse("estoque:chaves"), reverse("estoque:compra"),
                reverse("estoque:chave", args=[self.k1.pk]), reverse("estoque:chave_editar", args=[self.k1.pk]),
                reverse("estoque:chave_ativar", args=[self.k2.pk]), reverse("estoque:desativar", args=[a.pk]),
                reverse("estoque:trocar", args=[a.pk]), reverse("estoque:dispositivos"),
                reverse("estoque:dispositivo", args=[self.pc.pk]), reverse("estoque:dispositivo_novo"),
                reverse("estoque:produtos"), reverse("estoque:produto_novo"), reverse("estoque:chaves_exportar"),
                reverse("cliente_detalhe", args=[self.cli.pk])]
        for u in urls:
            self.assertEqual(self.client.get(u).status_code, 200, u)
        for p in ["?situacao=disponivel", "?situacao=em_uso", "?situacao=vencida", "?situacao=invalida",
                  f"?produto={self.office.pk}", f"?cliente={self.cli.pk}", "?q=FINANCEIRO", "?ordem=vencimento"]:
            self.assertEqual(self.client.get(reverse("estoque:chaves") + p).status_code, 200, p)

    def test_compra_em_lote(self):
        r = self.client.post(reverse("estoque:compra"), {
            "produto": self.office.pk, "chaves": "CCC-1\nCCC-2\n\nCCC-3\nCCC-2", "modalidade": "perpetua",
            "ativacoes_max": 1, "data_compra": "2026-11-30", "valor": "899.90"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Chave.objects.filter(chave__startswith="CCC-").count(), 3)  # duplicada ignorada
        r = self.client.post(reverse("estoque:compra"), {"produto": self.office.pk, "chaves": "CCC-1",
                                                         "modalidade": "perpetua", "ativacoes_max": 1})
        self.assertEqual(r.status_code, 200)  # já cadastrada → erro no formulário

    def test_ativar_criando_dispositivo(self):
        r = self.client.post(reverse("estoque:chave_ativar", args=[self.k1.pk]), {
            "cliente": self.cli.pk, "dispositivo": "", "novo_nome": "NOTE-JOAO", "novo_tipo": "notebook",
            "data": hoje().isoformat()})
        self.assertEqual(r.status_code, 302)
        d = Dispositivo.objects.get(nome="NOTE-JOAO")
        self.assertTrue(d.ativacoes.filter(chave=self.k1, desativada_em__isnull=True).exists())

    def test_trocar_com_chave_nova_pela_tela(self):
        a = servicos.ativar(self.k1, self.pc)
        r = self.client.post(reverse("estoque:trocar", args=[a.pk]), {
            "origem": "nova", "nova_chave": "ZZZZZ-99999", "nova_valor": "950", "motivo": "erro_licenca",
            "destino_antiga": "inutilizar", "data": hoje().isoformat()})
        self.assertEqual(r.status_code, 302)
        nova = Chave.objects.get(chave="ZZZZZ-99999")
        self.assertEqual(nova.produto, self.office)
        self.assertTrue(self.pc.ativacoes.filter(chave=nova, desativada_em__isnull=True).exists())
        self.assertTrue(Chave.objects.get(pk=self.k1.pk).invalida)

    def test_desativar_pela_tela(self):
        a = servicos.ativar(self.k1, self.pc)
        r = self.client.post(reverse("estoque:desativar", args=[a.pk]), {
            "motivo": "troca_equipamento", "destino": "estoque", "data": hoje().isoformat()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Chave.objects.get(pk=self.k1.pk).situacao, "disponivel")
        self.assertContains(self.client.get(reverse("estoque:dispositivo", args=[self.pc.pk])), "Desativada")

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

    def test_aviso_assinatura_no_email(self):
        from django.core import mail
        from licencas.servicos import executar_avisos
        ref = date(2026, 11, 30)
        Chave.objects.create(produto=self.office, chave="M365-ANUAL", modalidade="anual", vencimento=ref + timedelta(days=10))
        Chave.objects.create(produto=self.office, chave="PERPETUA", modalidade="perpetua", vencimento=ref + timedelta(days=10))
        n, _, _ = executar_avisos(ref)
        self.assertEqual(n, 1)
        self.assertIn("M365-ANUAL", mail.outbox[0].alternatives[0][0])
        self.assertEqual(executar_avisos(ref)[0], 0)
