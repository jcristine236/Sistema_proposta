"""Cofre de credenciais e entrada de webhooks."""

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings

from fila import trabalhador as tb
from integracoes import cofre
from integracoes.models import Credencial, Webhook
from integracoes.webhooks import receptor, token_confere
from nucleo.models import Empresa
from publico.tests.fabrica import semear

CHAVE_A, CHAVE_B = Fernet.generate_key().decode(), Fernet.generate_key().decode()
PROCESSADOS = []


def _sem_periodicas():
    from django.utils import timezone

    from fila.models import Periodica
    from fila.tarefas import periodicas

    for nome in periodicas():
        Periodica.objects.update_or_create(nome=nome, defaults={"ultima": timezone.now()})


@receptor("teste")
class Teste:
    def autenticar(self, request):
        if not token_confere(request.GET.get("token"), "segredo"):
            return False
        return Empresa.objects.get(slug="caddi")

    def processar(self, webhook):
        if "explode" in webhook.corpo and not PROCESSADOS:
            PROCESSADOS.append("falhou")
            raise RuntimeError("primeira vez falha")
        PROCESSADOS.append(webhook.corpo)

    def desafio(self, request):
        from django.http import HttpResponse

        return HttpResponse(request.GET.get("eco", ""))


class CofreTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        semear()

    def setUp(self):
        self.caddi = Empresa.objects.get(slug="caddi")

    @override_settings(CHAVE_COFRE=CHAVE_A)
    def test_guarda_cifrado_e_le(self):
        cofre.guardar(self.caddi, "smtp", {"senha": "s3nh@"}, conta="envio@caddi.com")
        c = Credencial.objects.get(empresa=self.caddi, provedor="smtp")
        self.assertNotIn("s3nh@", c.cifrado)
        self.assertEqual(cofre.ler(self.caddi, "smtp"), {"senha": "s3nh@"})
        self.assertIsNone(cofre.ler(Empresa.objects.get(slug="kolp"), "smtp"))  # outra empresa não vê

    @override_settings(CHAVE_COFRE=CHAVE_A)
    def test_guardar_de_novo_substitui(self):
        cofre.guardar(self.caddi, "smtp", {"v": 1})
        cofre.guardar(self.caddi, "smtp", {"v": 2})
        self.assertEqual(Credencial.objects.filter(empresa=self.caddi).count(), 1)
        self.assertEqual(cofre.ler(self.caddi, "smtp"), {"v": 2})

    def test_troca_de_chave(self):
        with override_settings(CHAVE_COFRE=CHAVE_A):
            cofre.guardar(self.caddi, "smtp", {"v": 1})
        with override_settings(CHAVE_COFRE=f"{CHAVE_B},{CHAVE_A}"):
            self.assertEqual(cofre.recifrar(), 1)
        with override_settings(CHAVE_COFRE=CHAVE_B):  # a antiga já pode sair
            self.assertEqual(cofre.ler(self.caddi, "smtp"), {"v": 1})
        with override_settings(CHAVE_COFRE=CHAVE_A), self.assertRaises(cofre.CofreIlegivel):
            cofre.ler(self.caddi, "smtp")

    @override_settings(CHAVE_COFRE="", DEBUG=False)
    def test_producao_exige_chave(self):
        with self.assertRaises(ImproperlyConfigured):
            cofre.cifrar({"x": 1})

    @override_settings(CHAVE_COFRE=CHAVE_A)
    def test_apagar(self):
        cofre.guardar(self.caddi, "smtp", {"v": 1})
        self.assertTrue(cofre.apagar(self.caddi, "smtp"))
        self.assertIsNone(cofre.ler(self.caddi, "smtp"))


class WebhookTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        semear()

    def setUp(self):
        PROCESSADOS.clear()
        _sem_periodicas()

    def test_guarda_responde_e_processa_na_fila(self):
        r = self.client.post("/webhooks/teste?token=segredo", "evento-1", content_type="text/plain")
        self.assertEqual(r.status_code, 200)
        w = Webhook.objects.get()
        self.assertEqual((w.provedor, w.empresa.slug, w.processado_em), ("teste", "caddi", None))
        tb.ciclo()
        w.refresh_from_db()
        self.assertIsNotNone(w.processado_em)
        self.assertEqual(PROCESSADOS, ["evento-1"])

    def test_erro_no_processamento_tenta_de_novo(self):
        from fila.models import Trabalho
        from django.utils import timezone

        self.client.post("/webhooks/teste?token=segredo", "explode", content_type="text/plain")
        tb.ciclo()
        w = Webhook.objects.get()
        self.assertIn("primeira vez falha", w.erro)
        Trabalho.objects.update(executar_em=timezone.now())
        tb.ciclo()
        w.refresh_from_db()
        self.assertIsNotNone(w.processado_em)

    def test_token_errado(self):
        self.assertEqual(self.client.post("/webhooks/teste?token=x", "a", content_type="text/plain").status_code, 401)
        self.assertFalse(Webhook.objects.exists())

    def test_provedor_desconhecido(self):
        self.assertEqual(self.client.post("/webhooks/nada", "a", content_type="text/plain").status_code, 404)

    def test_desafio_get(self):
        self.assertEqual(self.client.get("/webhooks/teste?eco=123").content, b"123")

    def test_corpo_grande(self):
        r = self.client.post("/webhooks/teste?token=segredo", "x" * 1_000_001, content_type="text/plain")
        self.assertEqual(r.status_code, 413)
