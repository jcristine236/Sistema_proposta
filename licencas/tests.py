from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from cadastros.models import Categoria, Cliente
from core import avisos
from core.models import Auditoria

from .models import Licenca, Renovacao

REF = date(2026, 11, 30)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   LICENCAS_NOTIFICAR_PARA=["interno@caddi.com.br"], LICENCAS_MARCOS_DIAS=[30, 15, 7, 3, 0])
class VencimentosTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("jessica", password="segredo123")
        self.client.force_login(self.user)
        self.tipo = Categoria.objects.get(nome="Antivírus")
        self.cli = Cliente.objects.create(nome="Cliente Teste")
        self.venc = Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="ESET", vencimento=REF - timedelta(days=10))
        self.prox = Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Office", vencimento=REF + timedelta(days=5),
                                           periodicidade="anual", numero_serie="ABCD-1234")
        self.longe = Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Domínio", vencimento=REF + timedelta(days=200))
        Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Sem data")
        Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Cancelado", vencimento=REF, ativo=False)

    def test_ciclo_de_avisos(self):
        self.assertEqual(avisos.executar(REF).quantidade, 2)
        self.assertIn("1 a vencer e 1 vencido", mail.outbox[0].subject)
        self.assertEqual(avisos.executar(REF).status, "nada")              # não repete no mesmo dia
        itens = avisos.pendentes(REF + timedelta(days=1), [30, 15, 7, 3, 0])["vencimentos"]
        self.assertEqual([i.obj.pk for i in itens], [self.venc.pk])         # vencido avisa todo dia
        itens = avisos.pendentes(REF + timedelta(days=2), [30, 15, 7, 3, 0])["vencimentos"]
        self.assertIn(self.prox.pk, [i.obj.pk for i in itens])              # chegou no marco 3

    def test_baixa_registra_renovacao_e_auditoria(self):
        r = self.client.post(reverse("licencas:baixa", args=[self.venc.pk]), {"vencimento_novo": "2027-11-20", "valor": "150.00"})
        self.assertEqual(r.status_code, 302)
        self.venc.refresh_from_db()
        self.assertEqual(self.venc.vencimento, date(2027, 11, 20))
        self.assertEqual(self.venc.renovacoes.get().tipo, Renovacao.Tipo.RENOVACAO)
        self.assertTrue(Auditoria.objects.filter(acao="renovou", cliente=self.cli).exists())
        self.assertNotIn(self.venc.pk, [i.obj.pk for i in avisos.pendentes(REF, [30, 15, 7, 3, 0])["vencimentos"]])

    def test_editar_data_vira_correcao_no_historico(self):
        dados = {"cliente": self.cli.pk, "tipo": self.tipo.pk, "produto": "Office", "vencimento": "2027-03-01",
                 "avisar": "on", "ativo": "on", "periodicidade": "anual", "numero_serie": "ABCD-1234"}
        self.client.post(reverse("licencas:editar", args=[self.prox.pk]), dados)
        ren = self.prox.renovacoes.get()
        self.assertEqual((ren.tipo, ren.vencimento_novo), (Renovacao.Tipo.CORRECAO, date(2027, 3, 1)))
        reg = Auditoria.objects.get(acao="alterou")
        self.assertIn("Vencimento", reg.alteracoes)

    def test_nao_exclui_com_historico(self):
        self.client.post(reverse("licencas:baixa", args=[self.venc.pk]), {"vencimento_novo": "2027-11-20"})
        self.client.post(reverse("licencas:excluir", args=[self.venc.pk]))
        self.assertTrue(Licenca.objects.filter(pk=self.venc.pk).exists())
        self.client.post(reverse("licencas:excluir", args=[self.longe.pk]))  # sem histórico: pode (cadastro por engano)
        self.assertFalse(Licenca.objects.filter(pk=self.longe.pk).exists())

    def test_sugestao_vencimento(self):
        self.assertEqual(self.longe.sugerir_proximo_vencimento(), self.longe.vencimento.replace(year=self.longe.vencimento.year + 1))

    def test_paginas_filtros_e_ordem(self):
        with mock.patch("licencas.models.hoje", return_value=REF), mock.patch("licencas.views.hoje", return_value=REF):
            for u in [reverse("licencas:lista"), reverse("licencas:novo"), reverse("licencas:exportar"),
                      reverse("licencas:detalhe", args=[self.prox.pk]), reverse("licencas:editar", args=[self.prox.pk]),
                      self.cli.get_absolute_url() + "?aba=vencimentos", reverse("core:inicio")]:
                self.assertEqual(self.client.get(u).status_code, 200, u)
            lista = reverse("licencas:lista")
            r = self.client.get(lista, {"q": "abcd-1234"})
            self.assertEqual([l.pk for l in r.context["pagina"]], [self.prox.pk])
            r = self.client.get(lista, {"situacao": "vencida"})
            self.assertEqual([l.pk for l in r.context["pagina"]], [self.venc.pk])
            r = self.client.get(lista, {"ordem": "distante"})
            self.assertEqual(r.context["pagina"][0].pk, self.longe.pk)
            r = self.client.get(lista, {"ordem": "proximo"})
            self.assertEqual(r.context["pagina"][0].pk, self.venc.pk)
            self.assertEqual(list(r.context["pagina"])[-1].produto, "Sem data")   # sem data por último
            for p in ["?situacao=pendentes", "?situacao=todas&mes=2026-12", f"?cliente={self.cli.pk}&tipo={self.tipo.pk}",
                      "?de=2026-01-01&ate=2026-12-31"]:
                self.assertEqual(self.client.get(lista + p).status_code, 200, p)

    def test_criar_pela_tela(self):
        r = self.client.post(reverse("licencas:novo"), {"cliente": self.cli.pk, "tipo": self.tipo.pk, "produto": "Registro.br",
                                                         "vencimento": "2027-01-10", "avisar": "on", "ativo": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Auditoria.objects.filter(acao="criou", objeto__contains="Registro.br").exists())
