"""Facebook (Messenger) e Instagram (Direct): conexão das páginas, webhook assinado, envio com as regras de
prazo da Meta, arquivos e vínculo com o contato."""

import hashlib
import hmac
import json
from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from contatos.models import Atividade
from conversas import social
from conversas.models import ContaSocial, Conversa, Mensagem
from conversas.tests.test_anexos_canais import ComPasta
from fila.models import Trabalho
from fila.trabalhador import executar
from integracoes import cofre
from painel.tests.test_login import SENHA

META = dict(META_APP_ID="111", META_APP_SECRET="segredo-app", META_WEBHOOK_VERIFY_TOKEN="verifica-123")


def assinar(corpo, segredo="segredo-app"):
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


@override_settings(**META)
class RedesBase(ComPasta):
    def setUp(self):
        super().setUp()
        self.conta = ContaSocial.objects.create(empresa=self.caddi, page_id="500", page_nome="CADDI", ig_id="700",
                                                ig_usuario="caddi.oficial", token_webhook="w" * 40)
        cofre.guardar(self.caddi, self.conta.cofre, {"token": "TOKEN-PAGINA"})

    def evento(self, obj, eid, messaging, segredo="segredo-app", url="/api/conversas/meta"):
        corpo = json.dumps({"object": obj, "entry": [{"id": eid, "time": 1, "messaging": messaging}]}).encode()
        return self.client.post(url, corpo, content_type="application/json",
                                HTTP_X_HUB_SIGNATURE_256=assinar(corpo, segredo))

    def dm(self, mid="m1", texto="Oi, vi o post", quem="IGSID9", eco=False, ts=None, **msg):
        ts = ts or int(timezone.now().timestamp() * 1000)
        m = {"mid": mid, "text": texto, **msg}
        if eco:
            m["is_echo"] = True
        ev = {"sender": {"id": "700" if eco else quem}, "recipient": {"id": quem if eco else "700"},
              "timestamp": ts, "message": m}
        return self.evento("instagram", "700", [ev])

    def perfil(self, resp=None):
        """Roda a tarefa que busca o nome do perfil."""
        resp = resp or {"name": "Bia Souza", "username": "bia.obras"}
        with mock.patch("conversas.meta._req", return_value=resp):
            for t in Trabalho.objects.filter(nome="conversas.perfil_social", estado="pendente"):
                executar(t)


class WebhookRedesTest(RedesBase):
    def test_verificacao_e_assinatura(self):
        r = self.client.get("/api/conversas/meta", {"hub.mode": "subscribe", "hub.verify_token": "verifica-123",
                                                    "hub.challenge": "42"})
        self.assertEqual(r.content, b"42")
        self.assertEqual(self.dm().status_code, 200)
        corpo = json.dumps({"object": "instagram", "entry": []}).encode()
        r = self.client.post("/api/conversas/meta", corpo, content_type="application/json",
                             HTTP_X_HUB_SIGNATURE_256="sha256=errado")
        self.assertEqual(r.status_code, 403)

    def test_direct_vira_conversa_e_lead(self):
        self.assertEqual(self.dm().json()["novas"], 1)
        c = Conversa.objects.get()
        self.assertEqual((c.canal, c.caixa, c.chave, c.nome), ("instagram", "700", "IGSID9", "Instagram"))
        self.assertIsNone(c.responsavel)
        self.perfil()
        c.refresh_from_db()
        self.assertEqual((c.nome, c.email), ("Bia Souza", "@bia.obras"))
        self.assertEqual(c.contato.origem, "Instagram")
        self.assertEqual(c.pessoa.nome, "Bia Souza")
        self.assertTrue(Atividade.objects.filter(tipo="instagram").exists())
        # repetida não entra; eco do app do Instagram entra como enviada
        self.dm()
        self.dm(mid="m2", texto="Olá Bia!", eco=True)
        self.assertEqual(Mensagem.objects.count(), 2)
        self.assertEqual(Mensagem.objects.get(message_id="m2").origem, "app_meta")

    def test_messenger_e_leitura(self):
        ev = {"sender": {"id": "PSID1"}, "recipient": {"id": "500"}, "timestamp": int(timezone.now().timestamp() * 1000),
              "message": {"mid": "f1", "text": "Bom dia"}}
        self.evento("page", "500", [ev])
        c = Conversa.objects.get(canal="messenger")
        Mensagem.objects.create(empresa=self.caddi, conversa=c, direcao="saida", origem="crm", texto="x",
                                data=timezone.now() - timedelta(minutes=1), chave="meta:f2", message_id="f2",
                                situacao="enviada")
        self.evento("page", "500", [{"sender": {"id": "PSID1"}, "recipient": {"id": "500"},
                                     "read": {"watermark": int(timezone.now().timestamp() * 1000)}}])
        self.assertEqual(Mensagem.objects.get(message_id="f2").situacao, "lida")

    def test_canal_desligado_e_conta_de_outro(self):
        self.conta.instagram = False
        self.conta.save()
        self.assertEqual(self.dm().json()["novas"], 0)
        self.assertEqual(self.evento("instagram", "999", []).json()["novas"], 0)

    def test_midia_baixada_pela_fila(self):
        self.dm(texto="", attachments=[{"type": "image", "payload": {"url": "https://lookaside.fbsbx.com/x/foto"}},
                                       {"type": "image", "payload": {"url": "https://malicioso.com/x"}}])
        m = Mensagem.objects.get()
        self.assertEqual(m.anexos_obs, "baixando")
        t = Trabalho.objects.get(nome="conversas.baixar_midia_social")
        with mock.patch("conversas.meta._abrir", return_value=(200, b"JPEG", "image/jpeg")) as abre:
            executar(t)
        self.assertEqual(abre.call_count, 1)  # host fora da Meta não é baixado
        m.refresh_from_db()
        self.assertEqual(m.anexos_obs, "")
        self.assertTrue(m.arquivos.get().nome.startswith("imagem-"))


class EnvioRedesTest(RedesBase):
    def setUp(self):
        super().setUp()
        self.login()

    def conversa(self, horas):
        self.dm(ts=int((timezone.now() - timedelta(hours=horas)).timestamp() * 1000))
        return Conversa.objects.get()

    def test_dentro_de_24h(self):
        c = self.conversa(2)
        with mock.patch("conversas.meta._req", return_value={"message_id": "out1"}) as req:
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Oi Bia, tudo bem?"})
        args = req.call_args.args
        self.assertEqual((args[0], args[2]), ("TOKEN-PAGINA", "500/messages"))
        self.assertEqual(args[3], {"recipient": {"id": "IGSID9"}, "messaging_type": "RESPONSE",
                                   "message": {"text": "Oi Bia, tudo bem?"}})
        m = Mensagem.objects.get(message_id="out1")
        self.assertEqual((m.situacao, m.autor, m.origem), ("enviada", self.eu, "crm"))
        self.dm(mid="out1", texto="Oi Bia, tudo bem?", eco=True)  # eco não duplica
        self.assertEqual(Mensagem.objects.count(), 2)

    def test_entre_24h_e_7_dias_vai_como_humano(self):
        c = self.conversa(48)
        r = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertContains(r, "atendimento humano")
        with mock.patch("conversas.meta._req", return_value={"message_id": "out2"}) as req:
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Retomando"})
        self.assertEqual(req.call_args.args[3]["tag"], "HUMAN_AGENT")

    def test_depois_de_7_dias_bloqueia(self):
        c = self.conversa(24 * 8)
        r = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertContains(r, "Passaram mais de 7 dias")
        with mock.patch("conversas.meta._req") as req:
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Oi"})
        req.assert_not_called()

    def test_anexo_vai_por_link_temporario(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        c = self.conversa(1)
        with mock.patch("conversas.meta._req", side_effect=[{"message_id": "t1"}, {"message_id": "t2"}]) as req:
            self.client.post(f"/admin/conversas/{c.id}/responder", {
                "texto": "Segue a proposta", "anexos": [SimpleUploadedFile("proposta.pdf", b"%PDF", "application/pdf")]})
        anexo = req.call_args_list[1].args[3]["message"]["attachment"]
        self.assertEqual(anexo["type"], "file")
        caminho = anexo["payload"]["url"].split("testserver", 1)[-1]
        outro = self.client_class()  # a Meta busca sem login
        r = outro.get(caminho)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF")
        self.assertEqual(outro.get(caminho + "x").status_code, 404)
        self.assertEqual(Mensagem.objects.filter(conversa=c, direcao="saida").count(), 2)  # texto + eco do anexo

    def test_falha_desfaz_a_mensagem(self):
        from conversas.meta import ErroMeta

        c = self.conversa(1)
        with mock.patch("conversas.meta._req", side_effect=ErroMeta("Meta 400: parâmetro inválido", 400, 100)):
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Oi"})
        self.assertEqual(Mensagem.objects.filter(direcao="saida").count(), 0)
        c.refresh_from_db()
        self.assertEqual(c.ultima_direcao, "entrada")
        self.assertIn("Não enviou", self.client.session["conversas_erro"])

    def test_vincular_a_pessoa_e_chamar_no_negocio(self):
        self.conta.criar_leads = False
        self.conta.save()
        c = self.conversa(1)
        self.perfil()
        c.refresh_from_db()
        self.assertIsNone(c.pessoa)
        r = self.client.get("/admin/conversas/pessoas", {"q": "ana"})
        self.assertEqual(r.json()["pessoas"][0]["id"], self.ana.id)
        self.client.post(f"/admin/conversas/{c.id}/acao", {"acao": "vincular", "pessoa": self.ana.id})
        c.refresh_from_db()
        self.assertEqual((c.pessoa, c.contato), (self.ana, self.org))
        from conversas.ouvintes import canais

        ops = canais(self.caddi, pessoa_id=self.ana.id)
        self.assertIn(("instagram", f"/admin/conversas?c={c.id}#fim"), [(o["canal"], o["url"]) for o in ops])


@override_settings(**META)
class ConexaoTest(ComPasta):
    def setUp(self):
        super().setUp()
        self.login()

    def test_login_e_escolha_das_paginas(self):
        r = self.client.get("/admin/conversas/redes")
        self.assertContains(r, "Conectar com o Facebook")
        self.assertIn("connect.facebook.net", r["Content-Security-Policy"])
        paginas = {"data": [{"id": "500", "name": "CADDI", "access_token": "TP1",
                             "instagram_business_account": {"id": "700", "username": "caddi.oficial"}},
                            {"id": "501", "name": "Outra", "access_token": "TP2"}]}
        with mock.patch("conversas.meta._req", return_value={"access_token": "LONGO"}):
            r = self.client.post("/admin/conversas/redes", {"acao": "login", "token": "CURTO"})
        self.assertRedirects(r, "/admin/conversas/redes/paginas", fetch_redirect_response=False)
        with mock.patch("conversas.meta._req", return_value=paginas):
            r = self.client.get("/admin/conversas/redes/paginas")
        self.assertContains(r, "@caddi.oficial")
        self.assertNotContains(r, "TP1")
        with mock.patch("conversas.meta._req", side_effect=[paginas, {"success": True}]) as req:
            self.client.post("/admin/conversas/redes/paginas", {"pagina": ["500"]})
        self.assertEqual(req.call_args.args[2], "500/subscribed_apps")
        conta = ContaSocial.objects.get()
        self.assertEqual((conta.page_id, conta.ig_id), ("500", "700"))
        self.assertEqual(cofre.ler(self.caddi, conta.cofre)["token"], "TP1")
        self.assertIsNone(cofre.ler(self.caddi, social.COFRE_USUARIO))  # acesso do usuário não fica guardado
        with mock.patch("conversas.meta._req", return_value={}):
            self.client.post("/admin/conversas/redes", {"acao": "remover", "conta": conta.id})
        self.assertFalse(ContaSocial.objects.exists())
        self.assertIsNone(cofre.ler(self.caddi, "meta.pagina.500"))

    def test_app_proprio(self):
        info = {"id": "600", "name": "KOLP", "instagram_business_account": {"id": "800", "username": "kolp"}}
        with mock.patch("conversas.meta._req", side_effect=[info, {"success": True}]):
            self.client.post("/admin/conversas/redes", {"acao": "manual", "page_id": "600", "token": "TK",
                                                        "app_secret": "seg-cli"})
        conta = ContaSocial.objects.get()
        self.assertTrue(conta.app_proprio)
        corpo = json.dumps({"object": "page", "entry": [{"id": "600", "messaging": [{
            "sender": {"id": "P1"}, "recipient": {"id": "600"}, "timestamp": 1767000000000,
            "message": {"mid": "x1", "text": "oi"}}]}]}).encode()
        url = f"/api/conversas/meta/{conta.token_webhook}"
        r = self.client.post(url, corpo, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=assinar(corpo, "seg-cli"))
        self.assertEqual(r.json()["novas"], 1)
        r = self.client.get("/admin/conversas/redes")
        self.assertContains(r, url)
        self.assertNotContains(r, "seg-cli")

    def test_vendedor_nao_configura(self):
        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        self.assertEqual(outro.get("/admin/conversas/redes").status_code, 302)
