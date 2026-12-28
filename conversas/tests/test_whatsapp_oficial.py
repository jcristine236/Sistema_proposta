"""API oficial do WhatsApp (Meta): cadastro incorporado, webhook assinado, janela de 24 h, modelos e mídia."""

import hashlib
import hmac
import json
from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from conversas.models import Arquivo, ConfigWhatsapp, Conversa, Mensagem
from conversas.tests.test_whatsapp import WhatsappBase
from fila.models import Trabalho
from integracoes import cofre

META = dict(META_APP_ID="111", META_APP_SECRET="segredo-app", META_WA_CONFIG_ID="222",
            META_WEBHOOK_VERIFY_TOKEN="verifica-123")
MODELO = {"nome": "retomar", "idioma": "pt_BR", "categoria": "UTILITY", "corpo": "Oi {{1}}, podemos falar sobre {{2}}?",
          "variaveis": ["1", "2"], "nomeadas": False}


def assinar(corpo: bytes, segredo="segredo-app"):
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


@override_settings(**META)
class OficialBase(WhatsappBase):
    def setUp(self):
        super().setUp()
        self.cfg.provedor, self.cfg.url, self.cfg.instancia = "oficial", "", ""
        self.cfg.waba_id, self.cfg.phone_number_id = "900", "800"
        self.cfg.save()
        cofre.guardar(self.caddi, "whatsapp.meta", {"token": "TOKEN-CLIENTE"})

    def meta_evento(self, value, assinatura=None):
        corpo = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "900", "changes": [
            {"field": "messages", "value": {"messaging_product": "whatsapp",
                                            "metadata": {"phone_number_id": "800"}, **value}}]}]}).encode()
        return self.client.post("/api/conversas/whatsapp-oficial", corpo, content_type="application/json",
                                HTTP_X_HUB_SIGNATURE_256=assinatura or assinar(corpo))

    def recebida(self, mid="wamid.A", texto="Quero saber o preço", ts=None, **tipo):
        msg = {"from": "551998887766", "id": mid, "timestamp": str(ts or int(timezone.now().timestamp())),
               "type": "text", "text": {"body": texto}}
        msg.update(tipo)
        return self.meta_evento({"contacts": [{"wa_id": "551998887766", "profile": {"name": "Ana S."}}],
                                 "messages": [msg]})


class WebhookMetaTest(OficialBase):
    def test_verificacao_do_endereco(self):
        r = self.client.get("/api/conversas/whatsapp-oficial", {"hub.mode": "subscribe",
                                                                "hub.verify_token": "verifica-123", "hub.challenge": "987"})
        self.assertEqual(r.content, b"987")
        r = self.client.get("/api/conversas/whatsapp-oficial", {"hub.mode": "subscribe", "hub.verify_token": "x",
                                                                "hub.challenge": "987"})
        self.assertEqual(r.status_code, 403)

    def test_mensagem_assinada_entra(self):
        self.assertEqual(self.recebida().json()["novas"], 1)
        c = Conversa.objects.get()
        self.assertEqual((c.pessoa, c.canal), (self.ana, "whatsapp"))
        self.assertEqual(Mensagem.objects.get().texto, "Quero saber o preço")

    def test_assinatura_errada_recusada(self):
        r = self.meta_evento({"messages": [{"from": "551998887766", "id": "x", "type": "text",
                                            "text": {"body": "oi"}}]}, assinatura="sha256=00")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Mensagem.objects.exists())

    def test_numero_de_outra_empresa_ignorado(self):
        self.cfg.phone_number_id = "outro"
        self.cfg.save()
        self.assertEqual(self.recebida().json()["novas"], 0)

    def test_midia_vai_para_a_fila_e_baixa(self):
        self.recebida(mid="wamid.M", type="document", text=None,
                      document={"id": "MID1", "filename": "planta.pdf", "mime_type": "application/pdf"})
        m = Mensagem.objects.get()
        self.assertEqual(m.anexos_obs, "baixando")
        t = Trabalho.objects.get(nome="conversas.baixar_midia_wa")
        with mock.patch("conversas.meta.baixar_midia", return_value=(b"%PDF-1", "application/pdf")) as baixa:
            from fila.trabalhador import executar

            executar(t)
        self.assertEqual(baixa.call_args.args[1], "MID1")
        m.refresh_from_db()
        self.assertEqual(m.anexos_obs, "")
        a = Arquivo.objects.get()
        self.assertEqual(a.nome, "planta.pdf")

    def test_status_e_falha(self):
        Mensagem.objects.create(empresa=self.caddi, conversa=self._conversa(), direcao="saida", origem="crm",
                                texto="x", data=timezone.now(), chave="wa:wamid.S", message_id="wamid.S",
                                situacao="enviada")
        self.meta_evento({"statuses": [{"id": "wamid.S", "status": "read", "recipient_id": "551998887766"}]})
        self.assertEqual(Mensagem.objects.get().situacao, "lida")
        self.meta_evento({"statuses": [{"id": "wamid.S", "status": "failed",
                                        "errors": [{"code": 131047, "title": "Re-engagement message"}]}]})
        m = Mensagem.objects.get()
        self.assertEqual(m.situacao, "falhou")
        self.assertIn("24 horas", m.anexos_obs)

    def _conversa(self):
        return Conversa.objects.create(empresa=self.caddi, canal="whatsapp", caixa="whatsapp", chave="551998887766",
                                       email="5519998887766", nome="Ana", pessoa=self.ana, contato=self.org)


class EnvioOficialTest(OficialBase):
    def setUp(self):
        super().setUp()
        self.login()

    def test_fora_da_janela_pede_modelo(self):
        with mock.patch("conversas.meta.modelos", return_value=[MODELO]):
            r = self.client.get(f"/admin/conversas/whatsapp?pessoa={self.ana.id}")
        self.assertContains(r, "modelo aprovado pela Meta")
        self.assertContains(r, 'value="retomar|pt_BR"')
        with mock.patch("conversas.meta.enviar_modelo", return_value="wamid.T") as env:
            r = self.client.post("/admin/conversas/whatsapp", {"pessoa": self.ana.id, "numero": "5519998887766",
                                                               "modelo": "retomar|pt_BR", "v1": "Ana", "v2": "o orçamento"})
        self.assertEqual(env.call_args.args[1:], ("5519998887766", MODELO, ["Ana", "o orçamento"]))
        m = Mensagem.objects.get(message_id="wamid.T")
        self.assertEqual(m.texto, "Oi Ana, podemos falar sobre o orçamento?")
        # texto livre recusado fora da janela
        c = m.conversa
        with mock.patch("conversas.meta.enviar_texto") as txt:
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Oi de novo"})
        txt.assert_not_called()

    def test_dentro_da_janela_texto_livre(self):
        self.recebida(ts=int((timezone.now() - timedelta(hours=2)).timestamp()))
        c = Conversa.objects.get()
        r = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertNotContains(r, "Enviar modelo")
        with mock.patch("conversas.meta.enviar_texto", return_value="wamid.L") as txt:
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Custa R$ 500."})
        self.assertEqual(txt.call_args.args[1:], ("551998887766", "Custa R$ 500."))
        self.assertTrue(Mensagem.objects.filter(message_id="wamid.L", situacao="enviada").exists())

    def test_janela_vencida_na_caixa_mostra_modelos(self):
        self.recebida(ts=int((timezone.now() - timedelta(hours=30)).timestamp()))
        c = Conversa.objects.get()
        with mock.patch("conversas.meta.modelos", return_value=[MODELO]):
            r = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertContains(r, "Enviar modelo")
        with mock.patch("conversas.meta.enviar_modelo", return_value="wamid.X"):
            self.client.post("/admin/conversas/whatsapp/modelo", {"c": c.id, "modelo": "retomar|pt_BR", "v1": "Ana"})
        self.assertFalse(Mensagem.objects.filter(message_id="wamid.X").exists())  # faltou variável
        self.assertEqual(self.client.session.get("conversas_erro"), "Preencha todas as variáveis do modelo.")


@override_settings(**META)
class CadastroTest(WhatsappBase):
    def setUp(self):
        super().setUp()
        ConfigWhatsapp.objects.all().delete()
        self.login()

    def test_tela_carrega_sdk_so_aqui(self):
        r = self.client.get("/admin/conversas/whatsapp/config")
        self.assertContains(r, "Conectar com o Facebook")
        self.assertIn("https://connect.facebook.net", r["Content-Security-Policy"])
        self.assertEqual(r["Cross-Origin-Opener-Policy"], "same-origin-allow-popups")
        self.assertNotIn("facebook", self.client.get("/admin/conversas")["Content-Security-Policy"])

    def test_cadastro_incorporado(self):
        with mock.patch("conversas.meta.trocar_codigo", return_value="TOKEN-NOVO"), \
                mock.patch("conversas.meta.assinar_app") as assina, \
                mock.patch("conversas.meta.registrar_numero", return_value="123456"), \
                mock.patch("conversas.meta.numero_info", return_value={"display_phone_number": "+55 19 3333-4444",
                                                                       "verified_name": "CADDI"}):
            r = self.client.post("/admin/conversas/whatsapp/oficial", {"code": "C0D", "waba_id": "900",
                                                                       "phone_number_id": "800"})
        self.assertEqual(r.json(), {"ok": True})
        assina.assert_called_once_with("TOKEN-NOVO", "900")
        cfg = ConfigWhatsapp.objects.get()
        self.assertEqual((cfg.provedor, cfg.estado, cfg.numero, cfg.nome_verificado), ("oficial", "open", "551933334444", "CADDI"))
        self.assertEqual(cofre.ler(self.caddi, "whatsapp.meta")["token"], "TOKEN-NOVO")
        r = self.client.get("/admin/conversas/whatsapp/config")
        self.assertContains(r, "Conectado pela API oficial")
        self.assertNotContains(r, "TOKEN-NOVO")

    def test_app_proprio_com_webhook_da_empresa(self):
        with mock.patch("conversas.meta.numero_info", return_value={"display_phone_number": "5519999990000"}):
            self.client.post("/admin/conversas/whatsapp/config", {"acao": "oficial_manual", "phone_number_id": "801",
                                                                  "waba_id": "901", "token": "TK", "app_secret": "seg-cli"})
        cfg = ConfigWhatsapp.objects.get()
        self.assertTrue(cfg.app_proprio and cfg.conectado)
        url = f"/api/conversas/whatsapp-oficial/{cfg.token_webhook}"
        r = self.client.get(url, {"hub.mode": "subscribe", "hub.verify_token": cfg.token_webhook, "hub.challenge": "5"})
        self.assertEqual(r.content, b"5")
        corpo = json.dumps({"entry": [{"changes": [{"field": "messages", "value": {
            "metadata": {"phone_number_id": "801"},
            "messages": [{"from": "551998887766", "id": "w1", "type": "text", "text": {"body": "oi"}}]}}]}]}).encode()
        r = self.client.post(url, corpo, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=assinar(corpo, "seg-cli"))
        self.assertEqual(r.json()["novas"], 1)
        r = self.client.post(url, corpo, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=assinar(corpo))
        self.assertEqual(r.status_code, 403)  # assinado com a chave da plataforma, não a do cliente

    def test_numero_ja_usado_por_outra_empresa(self):
        from nucleo.models import Empresa

        outra = Empresa.objects.exclude(pk=self.caddi.pk).first()
        ConfigWhatsapp.objects.create(empresa=outra, provedor="oficial", phone_number_id="800", token_webhook="x" * 40,
                                      estado="open")
        with mock.patch("conversas.meta.trocar_codigo", return_value="T"), mock.patch("conversas.meta.assinar_app"), \
                mock.patch("conversas.meta.registrar_numero", return_value="1"), \
                mock.patch("conversas.meta.numero_info", return_value={}):
            r = self.client.post("/admin/conversas/whatsapp/oficial", {"code": "C", "waba_id": "900",
                                                                       "phone_number_id": "800"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("outra empresa", r.json()["erro"])


class ModelosTest(OficialBase):
    def test_filtra_modelos_que_o_crm_preenche(self):
        from conversas import meta

        resp = {"data": [
            {"name": "ok", "language": "pt_BR", "status": "APPROVED", "category": "UTILITY",
             "components": [{"type": "BODY", "text": "Olá {{1}}"}]},
            {"name": "com_imagem", "language": "pt_BR", "status": "APPROVED",
             "components": [{"type": "HEADER", "format": "IMAGE"}, {"type": "BODY", "text": "x"}]},
            {"name": "nomeado", "language": "en_US", "status": "APPROVED", "parameter_format": "NAMED",
             "components": [{"type": "BODY", "text": "Hi {{first_name}}"}]}]}
        with mock.patch("conversas.meta._req", return_value=resp):
            lista = meta.modelos({"token": "t", "waba": "900", "phone": "800"})
        self.assertEqual([m["nome"] for m in lista], ["nomeado", "ok"])
        with mock.patch("conversas.meta._req", return_value={"messages": [{"id": "w"}]}) as req:
            meta.enviar_modelo({"token": "t", "phone": "800"}, "5511", lista[0], ["Ana"])
        p = req.call_args.args[3]["template"]["components"][0]["parameters"][0]
        self.assertEqual(p, {"type": "text", "text": "Ana", "parameter_name": "first_name"})
