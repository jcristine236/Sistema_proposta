from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Cliente, Licenca, Notificacao, TipoLicenca
from .servicos import avisos_pendentes, executar_avisos, marco_atual

REF = date(2026, 11, 30)


class RegrasTest(TestCase):
    def test_marcos(self):
        casos = {31: None, 30: "30", 20: "30", 15: "15", 10: "15", 7: "7", 5: "7", 3: "3", 1: "3", 0: "0"}
        for dias, esperado in casos.items():
            self.assertEqual(marco_atual(REF + timedelta(days=dias), REF, [30, 15, 7, 3, 0]), esperado, dias)
        self.assertEqual(marco_atual(REF - timedelta(days=1), REF), "vencida:2026-11-30")
        self.assertIsNone(marco_atual(None, REF))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   LICENCAS_NOTIFICAR_PARA=["interno@caddi.com.br"], LICENCAS_MARCOS_DIAS=[30, 15, 7, 3, 0])
class FluxoTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("jessica", password="segredo123")
        self.client.force_login(self.user)
        self.tipo = TipoLicenca.objects.get(nome="Antivírus")
        self.cli = Cliente.objects.create(nome="Cliente Teste")
        self.venc = Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="ESET", vencimento=REF - timedelta(days=10))
        self.prox = Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Office", vencimento=REF + timedelta(days=5),
                                           periodicidade="anual", numero_serie="ABCD-1234")
        self.longe = Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Domínio", vencimento=REF + timedelta(days=200))
        Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Sem data")
        Licenca.objects.create(cliente=self.cli, tipo=self.tipo, produto="Cancelada", vencimento=REF, ativo=False)

    def test_ciclo_de_avisos(self):
        n, _, _ = executar_avisos(REF)
        self.assertEqual(n, 2)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("1 a vencer e 1 vencida", mail.outbox[0].subject)
        self.assertEqual(executar_avisos(REF)[0], 0)          # não repete no mesmo dia
        ids = [l.id for l in avisos_pendentes(REF + timedelta(days=1))]
        self.assertEqual(ids, [self.venc.id])                 # vencida avisa todo dia; a outra segue no marco 7
        ids = [l.id for l in avisos_pendentes(REF + timedelta(days=2))]
        self.assertIn(self.prox.id, ids)                      # chegou no marco 3

    def test_baixa_para_avisos(self):
        r = self.client.post(reverse("licenca_baixa", args=[self.venc.pk]), {"vencimento_novo": "2027-11-20", "valor": "150.00"})
        self.assertEqual(r.status_code, 302)
        self.venc.refresh_from_db()
        self.assertEqual(self.venc.vencimento, date(2027, 11, 20))
        self.assertEqual(self.venc.renovacoes.count(), 1)
        self.assertNotIn(self.venc.id, [l.id for l in avisos_pendentes(REF)])

    def test_sugestao_vencimento(self):
        self.assertEqual(self.prox.sugerir_proximo_vencimento(), self.prox.vencimento.replace(year=self.prox.vencimento.year + 1))

    def test_paginas(self):
        with mock.patch("licencas.models.hoje", return_value=REF), mock.patch("licencas.views.hoje", return_value=REF):
            urls = [reverse("dashboard"), reverse("licencas_lista"), reverse("clientes_lista"), reverse("tipos_lista"),
                    reverse("licenca_nova"), reverse("cliente_novo"), reverse("tipo_novo"),
                    reverse("licenca_detalhe", args=[self.prox.pk]), reverse("licenca_editar", args=[self.prox.pk]),
                    reverse("cliente_detalhe", args=[self.cli.pk]), reverse("cliente_editar", args=[self.cli.pk]),
                    reverse("tipo_editar", args=[self.tipo.pk]), reverse("licencas_exportar")]
            for u in urls:
                self.assertEqual(self.client.get(u).status_code, 200, u)
            for p in ["?situacao=vencida", "?situacao=pendentes", "?situacao=todas&mes=2026-12", "?ordem=distante",
                      f"?cliente={self.cli.pk}&tipo={self.tipo.pk}", "?q=abcd", "?de=2026-01-01&ate=2026-12-31"]:
                self.assertEqual(self.client.get(reverse("licencas_lista") + p).status_code, 200, p)

    def test_filtros_e_ordem(self):
        with mock.patch("licencas.views.hoje", return_value=REF), mock.patch("licencas.models.hoje", return_value=REF):
            r = self.client.get(reverse("licencas_lista") + "?q=abcd-1234")
            self.assertEqual([l.pk for l in r.context["pagina"]], [self.prox.pk])
            r = self.client.get(reverse("licencas_lista") + "?situacao=vencida")
            self.assertEqual([l.pk for l in r.context["pagina"]], [self.venc.pk])
            r = self.client.get(reverse("licencas_lista") + "?ordem=distante")
            self.assertEqual(r.context["pagina"][0].pk, self.longe.pk)
            r = self.client.get(reverse("licencas_lista") + "?ordem=proximo")
            self.assertEqual(r.context["pagina"][0].pk, self.venc.pk)
            self.assertEqual(r.context["pagina"][len(r.context["pagina"]) - 1].produto, "Sem data")  # sem data por último

    def test_crud(self):
        r = self.client.post(reverse("licenca_nova"), {"cliente": self.cli.pk, "tipo": self.tipo.pk, "produto": "Novo ESET",
                                                       "vencimento": "2027-01-10", "quantidade": 5, "ativo": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Licenca.objects.filter(produto="Novo ESET", quantidade=5).exists())
        r = self.client.post(reverse("tipo_novo"), {"nome": "VPN", "icone": "bi-shield-lock", "cor": "#123456",
                                                    "periodicidade_padrao": "anual", "ordem": 9, "ativo": "on"})
        self.assertEqual(r.status_code, 302)
        r = self.client.post(reverse("tipo_excluir", args=[self.tipo.pk]))
        self.assertTrue(TipoLicenca.objects.filter(pk=self.tipo.pk).exists())  # protegido: tem licenças

    def test_login_obrigatorio(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)
