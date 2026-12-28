"""Outras redes: login de cada rede, escolha das contas, renovação do acesso, posts (LinkedIn, YouTube, Google,
TikTok, Threads, X, Pinterest, Telegram), comentários e avaliações, e o bot do Telegram na Caixa de entrada.
As APIs são simuladas por endereço (FalsaAPI)."""

import json
import time
from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from conversas import provedores
from conversas.models import Comentario, ContaRede, Conversa, Mensagem
from conversas.tests.test_anexos_canais import ComPasta
from fila.models import Trabalho
from fila.trabalhador import executar
from integracoes import cofre
from marketing.models import Post, PostDestino

CHAVES = dict(LINKEDIN_CLIENT_ID="li", LINKEDIN_CLIENT_SECRET="ls", GOOGLE_CLIENT_ID="gi", GOOGLE_CLIENT_SECRET="gs",
              TIKTOK_CLIENT_KEY="ti", TIKTOK_CLIENT_SECRET="ts", PINTEREST_APP_ID="pi", PINTEREST_APP_SECRET="ps",
              X_CLIENT_ID="xi", X_CLIENT_SECRET="xs", THREADS_APP_ID="thi", THREADS_APP_SECRET="ths",
              PUBLIC_BASE_URL="https://crm.exemplo.com")


class FalsaAPI:
    """Responde pelo método e por um trecho do endereço; a primeira regra que casa é usada (e consumida se `vezes`)."""

    def __init__(self, *regras):
        self.regras = [list(r) + [None] * (5 - len(r)) for r in regras]
        self.chamadas = []

    def __call__(self, req, timeout):
        corpo = req.data or b""
        self.chamadas.append((req.get_method(), req.full_url, corpo, dict(req.header_items())))
        for r in self.regras:
            metodo, trecho, resposta, cab, vezes = r
            if metodo == req.get_method() and trecho in req.full_url and vezes != 0:
                if vezes:
                    r[4] = vezes - 1
                status = 200
                if isinstance(resposta, tuple):
                    status, resposta = resposta
                bruto = resposta if isinstance(resposta, bytes) else json.dumps(resposta).encode()
                return status, {k.lower(): v for k, v in (cab or {}).items()}, bruto
        raise AssertionError(f"chamada inesperada: {req.get_method()} {req.full_url}")

    def urls(self, metodo=None):
        return [u for m, u, *_ in self.chamadas if metodo in (None, m)]

    def corpo(self, trecho):
        for _m, u, c, _h in self.chamadas:
            if trecho in u:
                return c
        raise AssertionError(trecho)


def api(*regras):
    f = FalsaAPI(*regras)
    return f, mock.patch("conversas.provedores.base._abrir", side_effect=f)


@override_settings(**CHAVES)
class Base(ComPasta):
    def setUp(self):
        super().setUp()
        self.login()

    def conta(self, rede, externo, nome="Conta", usuario="", cred=None, **extra):
        cid = provedores.nova_credencial()
        cofre.guardar(self.caddi, provedores.cofre_chave(cid), cred or {"access": "TK"})
        return ContaRede.objects.create(empresa=self.caddi, rede=rede, externo_id=externo, nome=nome, usuario=usuario,
                                        credencial=cid, token_webhook=f"tw-{rede}-{externo}"[:64], extra=extra)

    def rodar(self, nome):
        for t in Trabalho.objects.filter(nome=nome, estado="pendente"):
            Trabalho.objects.filter(pk=t.pk).update(executar_em=timezone.now())
            t.refresh_from_db()
            executar(t)


class ConectarTest(Base):
    def test_pagina_lista_as_redes(self):
        r = self.client.get("/admin/conversas/redes")
        for nome in ("LinkedIn", "YouTube", "Google (Perfil da Empresa)", "TikTok", "Threads", "X (Twitter)",
                     "Pinterest", "Telegram"):
            self.assertContains(r, nome)
        self.assertContains(r, "/admin/conversas/redes/linkedin/conectar")
        with override_settings(LINKEDIN_CLIENT_ID=""):
            self.assertNotContains(self.client.get("/admin/conversas/redes"), "/admin/conversas/redes/linkedin/conectar")

    def test_login_linkedin_com_uma_pagina(self):
        r = self.client.get("/admin/conversas/redes/linkedin/conectar")
        self.assertTrue(r["Location"].startswith("https://www.linkedin.com/oauth/v2/authorization?"))
        estado = self.client.session["rede_login"]["estado"]
        self.assertIn(f"state={estado}", r["Location"])
        f, p = api(("POST", "/oauth/v2/accessToken", {"access_token": "A1", "expires_in": 5184000, "refresh_token": "R1"}),
                   ("GET", "/rest/organizationAcls", {"elements": [{"organization": "urn:li:organization:77"}]}),
                   ("GET", "/rest/organizations/77", {"localizedName": "CADDI Interfonia", "vanityName": "caddi"}),
                   ("GET", "/rest/posts", {"elements": []}))
        with p:
            r = self.client.get(f"/admin/conversas/redes/linkedin/retorno?code=C&state={estado}")
            self.rodar("conversas.comentarios_conta")
        self.assertRedirects(r, "/admin/conversas/redes", fetch_redirect_response=False)
        c = ContaRede.objects.get()
        self.assertEqual((c.rede, c.externo_id, c.nome, c.usuario), ("linkedin", "urn:li:organization:77",
                                                                     "CADDI Interfonia", "caddi"))
        cred = cofre.ler(self.caddi, provedores.cofre_chave(c.credencial))
        self.assertEqual((cred["access"], cred["refresh"]), ("A1", "R1"))
        self.assertIn(b"code=C", f.corpo("accessToken"))
        self.assertContains(self.client.get("/admin/conversas/redes"), "CADDI Interfonia")

    def test_estado_errado_recusa(self):
        self.client.get("/admin/conversas/redes/youtube/conectar")
        with mock.patch("conversas.provedores.base._abrir") as abrir:
            self.client.get("/admin/conversas/redes/youtube/retorno?code=C&state=outro")
        abrir.assert_not_called()
        self.assertFalse(ContaRede.objects.exists())
        self.assertIn("não confere", self.client.session["redes_erro"])

    def test_pinterest_escolhe_pastas_e_x_usa_pkce(self):
        self.client.get("/admin/conversas/redes/pinterest/conectar")
        estado = self.client.session["rede_login"]["estado"]
        f, p = api(("POST", "/v5/oauth/token", {"access_token": "P", "refresh_token": "PR", "expires_in": 2592000}),
                   ("GET", "/v5/user_account", {"username": "caddi"}),
                   ("GET", "/v5/boards", {"items": [{"id": "b1", "name": "Interfones"}, {"id": "b2", "name": "Câmeras"}]}))
        with p:
            r = self.client.get(f"/admin/conversas/redes/pinterest/retorno?code=C&state={estado}")
        self.assertRedirects(r, "/admin/conversas/redes/escolher", fetch_redirect_response=False)
        self.assertTrue(f.chamadas[0][3]["Authorization"].startswith("Basic "))
        tela = self.client.get("/admin/conversas/redes/escolher")
        self.assertContains(tela, "Interfones")
        self.assertNotContains(tela, '"P"')  # nada de token na página
        self.client.post("/admin/conversas/redes/escolher", {"conta": ["b2"]})
        self.assertEqual(list(ContaRede.objects.values_list("nome", flat=True)), ["Câmeras"])
        # X: login com PKCE
        r = self.client.get("/admin/conversas/redes/x/conectar")
        self.assertIn("code_challenge_method=S256", r["Location"])

    def test_renova_acesso_vencido_e_desligar_apaga_cofre(self):
        c = self.conta("youtube", "UC1", cred={"access": "velho", "refresh": "R", "expira": int(time.time()) - 10})
        f, p = api(("POST", "oauth2.googleapis.com/token", {"access_token": "novo", "expires_in": 3600}),
                   ("POST", "oauth2.googleapis.com/revoke", {}))
        with p:
            self.assertEqual(provedores.token(c), "novo")
            self.assertEqual(cofre.ler(self.caddi, provedores.cofre_chave(c.credencial))["refresh"], "R")
            self.client.post(f"/admin/conversas/redes/conta/{c.id}", {"acao": "remover"})
        self.assertFalse(ContaRede.objects.exists())
        self.assertIsNone(cofre.ler(self.caddi, provedores.cofre_chave(c.credencial)))

    def test_vendedor_nao_conecta(self):
        from painel.tests.test_login import SENHA

        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        r = outro.get("/admin/conversas/redes/linkedin/conectar")
        self.assertNotIn("linkedin.com", r.get("Location", ""))
        self.assertNotIn("rede_login", outro.session)


class PublicarTest(Base):
    def post(self, contas, midias=(), texto="Manutenção de interfones #condominio"):
        from marketing import redes

        p = Post.objects.create(empresa=self.caddi, texto=texto, situacao="agendado", agendado_para=timezone.now())
        if midias:
            redes.guardar_midias(p, list(midias))
        for c in contas:
            PostDestino.objects.create(post=p, conta_rede=c, rede=c.rede, nome=c.nome)
        return p

    def publicar(self, p):
        from marketing import redes

        return redes.publicar(Post.objects.get(pk=p.pk))

    IMG = {"nome": "a.jpg", "mime": "image/jpeg", "conteudo": b"\xff\xd8img"}
    VID = {"nome": "v.mp4", "mime": "video/mp4", "conteudo": b"\x00\x00video"}

    def test_destinos_aparecem_no_editor_e_limites(self):
        self.conta("x", "9", "CADDI", "caddi")
        self.conta("telegram", "55", "Bot")  # sem canal: não publica
        r = self.client.get("/admin/marketing/redes/novo")
        self.assertContains(r, "X (Twitter)")
        self.assertNotContains(r, ">Bot<")
        x = ContaRede.objects.get(rede="x")
        yt = self.conta("youtube", "UC1", "Canal")
        r = self.client.post("/admin/marketing/redes/novo", {
            "acao": "agendar", "texto": "a" * 300, "destino": [f"r{x.id}", f"r{yt.id}"],
            "data": (timezone.localdate() + timedelta(days=1)).isoformat(), "hora": "10:00"})
        self.assertContains(r, "X (Twitter): o texto vai até 280 caracteres")
        self.assertContains(r, "YouTube: publica só vídeo")

    def test_linkedin_x_pinterest_google_publicam(self):
        li = self.conta("linkedin", "urn:li:organization:77", "CADDI")
        x = self.conta("x", "9", "CADDI", "caddi")
        pin = self.conta("pinterest", "b1", "Interfones", "caddi")
        gb = self.conta("google", "accounts/1/locations/2", "CADDI Campinas")
        p = self.post([li, x, pin, gb], [self.IMG])
        f, mp = api(
            ("POST", "/rest/images?action=initializeUpload", {"value": {"uploadUrl": "https://up.linkedin.com/i1",
                                                                        "image": "urn:li:image:1"}}),
            ("PUT", "up.linkedin.com/i1", b""),
            ("POST", "/rest/posts", (201, b""), {"x-restli-id": "urn:li:share:555"}),
            ("POST", "api.x.com/2/media/upload", {"data": {"id": "m1"}}),
            ("POST", "api.x.com/2/tweets", {"data": {"id": "t1"}}),
            ("POST", "api.pinterest.com/v5/pins", {"id": "pin1"}),
            ("POST", "/localPosts", {"name": "accounts/1/locations/2/localPosts/9", "searchUrl": "https://g.co/p/9"}))
        with mp:
            self.assertEqual(self.publicar(p), "fim")
        d = {x.rede: x for x in PostDestino.objects.filter(post=p)}
        self.assertEqual({k: v.situacao for k, v in d.items()}, dict.fromkeys(d, "publicado"))
        self.assertEqual(d["linkedin"].link, "https://www.linkedin.com/feed/update/urn:li:share:555/")
        self.assertEqual(d["x"].link, "https://x.com/caddi/status/t1")
        self.assertEqual(d["google"].link, "https://g.co/p/9")
        corpo = json.loads(f.corpo("/rest/posts"))
        self.assertEqual(corpo["content"], {"media": {"id": "urn:li:image:1"}})
        self.assertIn("{hashtag|\\#|condominio}", corpo["commentary"])
        self.assertEqual(json.loads(f.corpo("/2/tweets"))["media"], {"media_ids": ["m1"]})
        self.assertTrue(json.loads(f.corpo("/v5/pins"))["media_source"]["url"].startswith(
            "https://crm.exemplo.com/api/marketing/midia/"))
        self.assertEqual(Post.objects.get(pk=p.pk).situacao, "publicado")

    def test_youtube_envia_video(self):
        yt = self.conta("youtube", "UC1", "Canal")
        p = self.post([yt], [self.VID], texto="Como funciona o interfone\nDetalhes")
        f, mp = api(("POST", "upload/youtube/v3/videos", {}, {"Location": "https://upload.youtube/sessao"}),
                    ("PUT", "upload.youtube/sessao", {"id": "vid1"}))
        with mp:
            self.publicar(p)
        d = PostDestino.objects.get(post=p)
        self.assertEqual((d.situacao, d.link), ("publicado", "https://www.youtube.com/watch?v=vid1"))
        self.assertEqual(json.loads(f.corpo("upload/youtube"))["snippet"]["title"], "Como funciona o interfone")
        self.assertEqual(f.corpo("upload.youtube/sessao"), b"\x00\x00video")

    def test_threads_e_tiktok_esperam_o_processamento(self):
        th = self.conta("threads", "u1", "CADDI", "caddi")
        tk = self.conta("tiktok", "o1", "CADDI", "caddi")
        p = self.post([th, tk], [self.VID])
        f, mp = api(("POST", "graph.threads.net/v1.0/u1/threads_publish", {"id": "th9"}),
                    ("POST", "graph.threads.net/v1.0/u1/threads", {"id": "cont1"}),
                    ("GET", "graph.threads.net/v1.0/cont1", {"status": "IN_PROGRESS"}, None, 1),
                    ("GET", "graph.threads.net/v1.0/cont1", {"status": "FINISHED"}),
                    ("GET", "graph.threads.net/v1.0/th9", {"permalink": "https://threads.net/@caddi/post/x"}),
                    ("POST", "creator_info/query", {"data": {"privacy_level_options": ["SELF_ONLY"]},
                                                    "error": {"code": "ok"}}),
                    ("POST", "video/init", {"data": {"publish_id": "pub1", "upload_url": "https://up.tiktok/u"},
                                            "error": {"code": "ok"}}),
                    ("PUT", "up.tiktok/u", b""),
                    ("POST", "status/fetch", {"data": {"status": "PROCESSING_UPLOAD"}, "error": {"code": "ok"}}, None, 1),
                    ("POST", "status/fetch", {"data": {"status": "PUBLISH_COMPLETE",
                                                       "publicaly_available_post_id": [7001]}, "error": {"code": "ok"}}))
        with mp:
            self.assertEqual(self.publicar(p), "esperar")
            self.assertEqual(set(PostDestino.objects.filter(post=p).values_list("situacao", flat=True)), {"processando"})
            self.assertEqual(self.publicar(p), "fim")
        d = {x.rede: x for x in PostDestino.objects.filter(post=p)}
        self.assertEqual(d["threads"].link, "https://threads.net/@caddi/post/x")
        self.assertEqual(d["tiktok"].link, "https://www.tiktok.com/@caddi/video/7001")
        self.assertEqual(json.loads(f.corpo("video/init"))["post_info"]["privacy_level"], "SELF_ONLY")
        self.assertEqual(len([u for u in f.urls("POST") if "/threads?" in u or u.endswith("/u1/threads")]), 1)

    def test_falha_explicada_e_temporaria_tenta_de_novo(self):
        li = self.conta("linkedin", "urn:li:organization:77", "CADDI")
        x = self.conta("x", "9", "CADDI", "caddi")
        p = self.post([li, x])
        f, mp = api(("POST", "/rest/posts", (403, {"message": "Not enough permissions"})),
                    ("POST", "api.x.com/2/tweets", (503, {"title": "Service Unavailable"}), None, 1),
                    ("POST", "api.x.com/2/tweets", {"data": {"id": "t2"}}))
        with mp:
            self.assertEqual(self.publicar(p), "esperar")
            self.assertEqual(self.publicar(p), "fim")
        d = {x.rede: x for x in PostDestino.objects.filter(post=p)}
        self.assertEqual(d["linkedin"].situacao, "falhou")
        self.assertIn("Conecte de novo", d["linkedin"].erro)
        self.assertEqual(d["x"].situacao, "publicado")
        self.assertEqual(Post.objects.get(pk=p.pk).situacao, "parcial")

    def test_telegram_publica_no_canal(self):
        tg = self.conta("telegram", "55", "Bot", "caddibot", canal_id=-100123, canal_nome="CADDI News",
                        canal_usuario="caddinews")
        p = self.post([tg], [self.IMG, self.IMG])
        f, mp = api(("POST", "/sendMediaGroup", {"ok": True, "result": [{"message_id": 42}, {"message_id": 43}]}))
        with mp:
            self.publicar(p)
        d = PostDestino.objects.get(post=p)
        self.assertEqual((d.situacao, d.link), ("publicado", "https://t.me/caddinews/42"))
        self.assertIn(b'attach://f1', f.corpo("sendMediaGroup"))


class ComentariosRedesTest(Base):
    def buscar(self, conta, *regras):
        f, mp = api(*regras)
        with mp:
            from conversas.comentarios import buscar_da_rede

            buscar_da_rede(conta)
        return f

    def test_youtube_traz_responde_oculta_e_exclui(self):
        yt = self.conta("youtube", "UC1", "Canal CADDI")
        self.buscar(yt, ("GET", "/commentThreads", {"items": [{"snippet": {"videoId": "v1", "topLevelComment": {
            "id": "c1", "snippet": {"authorDisplayName": "Rui", "authorChannelId": {"value": "UCx"},
                                    "textOriginal": "Faz em Campinas?", "publishedAt": "2026-12-20T10:00:00Z"}}},
            "replies": {"comments": [{"id": "c1.r", "snippet": {"authorDisplayName": "Canal CADDI",
                                                                 "authorChannelId": {"value": "UC1"},
                                                                 "textOriginal": "Fazemos!", "publishedAt": "2026-12-20T11:00:00Z"}}]}}]}),
            ("GET", "/youtube/v3/videos", {"items": [{"id": "v1", "snippet": {"title": "Interfone novo"}}]}))
        c = Comentario.objects.get(externo_id="c1")
        self.assertFalse(c.pendente)  # já respondido pelo canal
        self.assertEqual(c.publicacao.texto, "Interfone novo")
        tela = self.client.get("/admin/conversas/comentarios?ver=todos")
        self.assertContains(tela, "Faz em Campinas?")
        self.assertContains(tela, 'value="ocultar"')
        self.assertNotContains(tela, 'value="privado"')
        f, mp = api(("POST", "/youtube/v3/comments?part=snippet", {"id": "c1.r2"}),
                    ("POST", "setModerationStatus", {}))
        with mp:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "responder", "texto": "Atendemos sim"})
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "ocultar"})
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "excluir"})
        self.assertEqual(json.loads(f.corpo("comments?part=snippet"))["snippet"], {"parentId": "c1",
                                                                                     "textOriginal": "Atendemos sim"})
        self.assertIn("moderationStatus=heldForReview", f.urls("POST")[1])
        self.assertIn("moderationStatus=rejected", f.urls("POST")[2])
        c.refresh_from_db()
        self.assertTrue(c.oculto and c.apagado)
        self.assertTrue(Comentario.objects.get(externo_id="c1.r2").nosso)

    def test_avaliacoes_do_google(self):
        gb = self.conta("google", "accounts/1/locations/2", "CADDI Campinas")
        self.buscar(gb, ("GET", "/reviews", {"reviews": [
            {"name": "accounts/1/locations/2/reviews/r1", "reviewer": {"displayName": "Ana"}, "starRating": "FOUR",
             "comment": "Bom atendimento", "createTime": "2026-12-10T10:00:00Z"}]}))
        c = Comentario.objects.get()
        self.assertEqual((c.nota, c.estrelas, c.pendente), (4, "★★★★☆", True))
        tela = self.client.get("/admin/conversas/comentarios")
        self.assertContains(tela, "★★★★☆")
        self.assertNotContains(tela, 'value="ocultar"')
        f, mp = api(("PUT", "/reviews/r1/reply", {}))
        with mp:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "responder", "texto": "Obrigado, Ana!"})
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "responder", "texto": "Obrigado mesmo!"})
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "ocultar"})
        self.assertEqual(len(f.chamadas), 2)
        r = Comentario.objects.get(externo_id="accounts/1/locations/2/reviews/r1/reply")
        self.assertEqual(r.texto, "Obrigado mesmo!")
        self.assertIn("não deixa ocultar", self.client.session["coment_erro"])

    def test_threads_e_linkedin(self):
        th = self.conta("threads", "u1", "CADDI", "caddi")
        self.buscar(th, ("GET", "/u1/threads", {"data": [{"id": "p1", "text": "Novidade", "permalink": "https://t/p1"}]}),
                    ("GET", "/p1/conversation", {"data": [{"id": "r1", "text": "Quero!", "username": "bia",
                                                          "replied_to": {"id": "p1"}, "timestamp": "2026-12-20T10:00:00+0000"}]}))
        c = Comentario.objects.get(externo_id="r1")
        f, mp = api(("POST", "/u1/threads_publish", {"id": "r2"}), ("POST", "/u1/threads", {"id": "cont"}),
                    ("POST", "/r1/manage_reply", {"success": True}))
        with mp:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "responder", "texto": "@bia chama no direct"})
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "ocultar"})
        self.assertIn(b"reply_to_id=r1", f.corpo("/u1/threads"))
        self.assertIn(b"hide=true", f.corpo("manage_reply"))
        li = self.conta("linkedin", "urn:li:organization:77", "CADDI")
        self.buscar(li, ("GET", "/rest/posts", {"elements": [{"id": "urn:li:share:1", "commentary": "Post"}]}),
                    ("GET", "/socialActions/", {"elements": [{"commentUrn": "urn:li:comment:(urn:li:activity:1,99)",
                                                             "actor": "urn:li:person:x", "message": {"text": "Top"},
                                                             "created": {"time": 1766000000000}}]}))
        c = Comentario.objects.get(externo_id="urn:li:comment:(urn:li:activity:1,99)")
        f, mp = api(("POST", "/comments", (201, b""), {"x-restli-id": "urn:li:comment:(urn:li:activity:1,100)"}),
                    ("DELETE", "/comments/99", (204, b"")))
        with mp:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "responder", "texto": "Valeu!"})
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "excluir"})
        corpo = json.loads(f.corpo("/comments"))
        self.assertEqual((corpo["actor"], corpo["parentComment"]), ("urn:li:organization:77", c.externo_id))
        self.assertIn("actor=urn", f.urls("DELETE")[0])

    def test_busca_periodica_por_conta_e_erro_guardado(self):
        self.conta("youtube", "UC1")
        self.conta("x", "9")  # sem comentários pela API
        from fila.tarefas import enfileirar

        enfileirar("conversas.comentarios_redes")
        self.rodar("conversas.comentarios_redes")
        self.assertEqual(Trabalho.objects.filter(nome="conversas.comentarios_conta").count(), 1)
        f, mp = api(("GET", "/commentThreads", (403, {"error": {"message": "insufficientPermissions"}})))
        with mp:
            self.rodar("conversas.comentarios_conta")
        self.assertIn("falta de permissão", ContaRede.objects.get(rede="youtube").erro)


class TelegramTest(Base):
    def ligar(self, canal=""):
        f, mp = api(("POST", "/getMe", {"ok": True, "result": {"id": 55, "first_name": "CADDI", "username": "caddibot"}}),
                    ("POST", "/getChatMember", {"ok": True, "result": {"status": "administrator",
                                                                       "can_post_messages": True}}),
                    ("POST", "/getChat", {"ok": True, "result": {"id": -100123, "title": "CADDI News",
                                                                 "username": "caddinews"}}),
                    ("POST", "/setWebhook", {"ok": True, "result": True}))
        with mp:
            self.client.post("/admin/conversas/redes/telegram", {"token": "55:AAA", "canal": canal})
        return f

    def webhook(self, update, segredo=None):
        c = ContaRede.objects.get(rede="telegram")
        if segredo is None:
            segredo = cofre.ler(self.caddi, provedores.cofre_chave(c.credencial))["segredo"]
        return self.client.post(f"/api/conversas/telegram/{c.token_webhook}", json.dumps(update),
                                content_type="application/json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=segredo)

    def msg(self, mid=1, texto="Oi, quero um orçamento", **extra):
        return {"update_id": mid, "message": {"message_id": mid, "date": int(timezone.now().timestamp()),
                                              "chat": {"id": 900, "type": "private"},
                                              "from": {"id": 900, "first_name": "Carla", "last_name": "Dias",
                                                       "username": "carlad"}, "text": texto, **extra}}

    def test_liga_bot_e_canal(self):
        f = self.ligar("@caddinews")
        c = ContaRede.objects.get()
        self.assertEqual((c.usuario, c.extra["canal_nome"]), ("caddibot", "CADDI News"))
        webhook = json.loads(f.corpo("setWebhook"))
        self.assertEqual(webhook["url"], f"https://crm.exemplo.com/api/conversas/telegram/{c.token_webhook}")
        self.assertTrue(webhook["secret_token"])
        self.assertIn("bot55:AAA/getMe", f.urls()[0])
        tela = self.client.get("/admin/conversas/redes")
        self.assertContains(tela, "Canal: CADDI News")
        self.assertNotContains(tela, "55:AAA")

    def test_mensagem_vira_conversa_e_lead_e_resposta(self):
        self.ligar()
        self.assertEqual(self.webhook(self.msg(), segredo="errado").status_code, 403)
        self.assertEqual(self.webhook(self.msg()).status_code, 200)
        self.webhook(self.msg())  # repetida
        c = Conversa.objects.get()
        self.assertEqual((c.canal, c.nome, c.email, c.chave), ("telegram", "Carla Dias", "@carlad", "900"))
        self.assertEqual(c.mensagens.count(), 1)
        self.assertEqual(c.pessoa.nome, "Carla Dias")
        tela = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertContains(tela, "Sai pelo bot da empresa no Telegram")
        f, mp = api(("POST", "/sendMessage", {"ok": True, "result": {"message_id": 2}}))
        with mp:
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Olá Carla!"})
        self.assertEqual(json.loads(f.corpo("sendMessage")), {"chat_id": "900", "text": "Olá Carla!"})
        self.assertEqual(c.mensagens.filter(direcao="saida").get().situacao, "enviada")

    def test_foto_recebida_e_baixada(self):
        self.ligar()
        self.webhook(self.msg(texto="", caption="Esse modelo", photo=[{"file_id": "p1", "file_size": 10},
                                                                       {"file_id": "p2", "file_size": 900}]))
        m = Mensagem.objects.get()
        self.assertEqual((m.texto, m.anexos_obs), ("Esse modelo", "baixando"))
        f, mp = api(("POST", "/getFile", {"ok": True, "result": {"file_path": "photos/f.jpg"}}),
                    ("GET", "/file/bot55:AAA/photos/f.jpg", b"\xff\xd8foto"))
        with mp:
            self.rodar("conversas.baixar_midia_telegram")
        self.assertEqual(json.loads(f.corpo("getFile")), {"file_id": "p2"})
        m.refresh_from_db()
        self.assertEqual((m.arquivos.count(), m.anexos_obs), (1, ""))

    def test_grupo_ignorado(self):
        self.ligar()
        u = self.msg()
        u["message"]["chat"] = {"id": -5, "type": "group"}
        self.webhook(u)
        self.assertFalse(Conversa.objects.exists())
