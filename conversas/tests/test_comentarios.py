"""Comentários das publicações: webhook do Facebook e do Instagram, importação, responder em público e no
privado, ocultar, excluir, criar lead e ligação com os posts do Marketing."""

import json
from datetime import timedelta
from unittest import mock

from django.utils import timezone

from conversas.models import Comentario, PublicacaoRede
from conversas.tests.test_redes import RedesBase, assinar
from fila.models import Trabalho
from fila.trabalhador import executar
from painel.tests.test_login import SENHA


class ComentariosBase(RedesBase):
    def mudanca(self, obj, eid, campo, valor):
        corpo = json.dumps({"object": obj, "entry": [{"id": eid, "time": 1, "changes": [
            {"field": campo, "value": valor}]}]}).encode()
        return self.client.post("/api/conversas/meta", corpo, content_type="application/json",
                                HTTP_X_HUB_SIGNATURE_256=assinar(corpo))

    def fb(self, cid="500_9_1", texto="Quanto custa a instalação?", verbo="add", de=("111", "João Lima"),
           pai="500_9", **extra):
        return self.mudanca("page", "500", "feed", {
            "item": "comment", "verb": verbo, "comment_id": cid, "post_id": "500_9", "parent_id": pai,
            "from": {"id": de[0], "name": de[1]}, "message": texto, "created_time": int(timezone.now().timestamp()),
            **extra})

    def ig(self, cid="17900", texto="Atendem em Campinas?", usuario="bia.obras", uid="IG55", pai=None):
        v = {"id": cid, "text": texto, "from": {"id": uid, "username": usuario}, "media": {"id": "1799"}}
        if pai:
            v["parent_id"] = pai
        return self.mudanca("instagram", "700", "comments", v)


class WebhookComentariosTest(ComentariosBase):
    def test_facebook_entra_na_fila(self):
        self.assertEqual(self.fb().json()["novas"], 1)
        c = Comentario.objects.get()
        self.assertEqual((c.rede, c.autor_nome, c.texto, c.pendente), ("facebook", "João Lima",
                                                                       "Quanto custa a instalação?", True))
        self.assertTrue(Trabalho.objects.filter(nome="conversas.info_publicacao").exists())
        with mock.patch("conversas.meta._req", return_value={"message": "Post da promoção",
                                                             "permalink_url": "https://fb.com/p/9"}):
            executar(Trabalho.objects.get(nome="conversas.info_publicacao"))
        self.assertEqual(PublicacaoRede.objects.get().texto, "Post da promoção")
        # resposta da página (pelo app da Meta) tira da fila; nova resposta do cliente devolve
        self.fb(cid="500_9_2", texto="Mandamos no direct!", de=("500", "CADDI"), pai="500_9_1")
        c.refresh_from_db()
        self.assertFalse(c.pendente)
        self.fb(cid="500_9_3", texto="Não chegou", pai="500_9_1")
        c.refresh_from_db()
        self.assertTrue(c.pendente)
        self.fb(cid="500_9_3", verbo="hide")
        self.assertTrue(Comentario.objects.get(externo_id="500_9_3").oculto)
        self.fb(cid="500_9_1", verbo="remove")
        self.assertTrue(Comentario.objects.get(externo_id="500_9_1").apagado)

    def test_instagram_e_respostas_do_perfil(self):
        self.ig()
        self.ig(cid="17901", texto="@bia.obras atendemos sim!", usuario="caddi.oficial", uid="700", pai="17900")
        c = Comentario.objects.get(externo_id="17900")
        self.assertEqual(c.autor_nome, "@bia.obras")
        self.assertFalse(c.pendente)
        self.assertTrue(Comentario.objects.get(externo_id="17901").nosso)

    def test_desligado_nao_entra(self):
        self.conta.comentarios = False
        self.conta.save()
        self.fb()
        self.assertFalse(Comentario.objects.exists())

    def test_importar_recentes(self):
        fb = {"data": [{"id": "500_1", "message": "Post antigo", "permalink_url": "https://fb/1",
                        "created_time": "2026-12-01T10:00:00+0000", "comments": {"data": [
                            {"id": "c1", "from": {"id": "9", "name": "Ana"}, "message": "Gostei",
                             "created_time": "2026-12-01T11:00:00+0000",
                             "comments": {"data": [{"id": "c2", "from": {"id": "500", "name": "CADDI"},
                                                    "message": "Obrigado!", "created_time": "2026-12-01T12:00:00+0000"}]}}]}}]}
        ig = {"data": [{"id": "m1", "caption": "Foto", "permalink": "https://ig/p/1", "timestamp": "2026-12-02T10:00:00+0000",
                        "comments": {"data": [{"id": "i1", "text": "Top", "username": "zeca",
                                               "timestamp": "2026-12-02T11:00:00+0000"}]}}]}
        from conversas.comentarios import importar

        with mock.patch("conversas.meta._req", side_effect=[fb, ig]):
            self.assertEqual(importar(self.conta), 3)
        self.assertTrue(Comentario.objects.get(externo_id="c1").respondido)
        self.assertTrue(Comentario.objects.get(externo_id="i1").pendente)
        self.assertEqual(PublicacaoRede.objects.get(externo_id="m1").link, "https://ig/p/1")


class AcoesTest(ComentariosBase):
    def setUp(self):
        super().setUp()
        self.login()

    def test_tela_e_responder_em_publico(self):
        self.ig()
        r = self.client.get("/admin/conversas/comentarios")
        self.assertContains(r, "Atendem em Campinas?")
        self.assertContains(r, "1 sem resposta")
        c = Comentario.objects.get()
        with mock.patch("conversas.meta._req", return_value={"id": "17950"}) as req:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "responder", "texto": "@bia.obras sim!"})
        self.assertEqual(req.call_args.args[1:4], ("POST", "17900/replies", {"message": "@bia.obras sim!"}))
        c.refresh_from_db()
        self.assertTrue(c.respondido)
        nossa = Comentario.objects.get(externo_id="17950")
        self.assertEqual((nossa.nosso, nossa.autor, nossa.pai), (True, self.eu, c))
        self.ig(cid="17950", texto="@bia.obras sim!", usuario="caddi.oficial", uid="700", pai="17900")  # eco
        self.assertEqual(Comentario.objects.count(), 2)
        self.assertNotContains(self.client.get("/admin/conversas/comentarios"), "Atendem em Campinas?")

    def test_privado_uma_vez_e_ate_7_dias(self):
        self.fb()
        c = Comentario.objects.get()
        with mock.patch("conversas.meta._req", return_value={"message_id": "m"}) as req:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "privado", "texto": "Oi João, segue o valor"})
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "privado", "texto": "De novo"})
        self.assertEqual(req.call_count, 1)
        self.assertEqual(req.call_args.args[2:4], ("500/messages", {"recipient": {"comment_id": "500_9_1"},
                                                                    "message": {"text": "Oi João, segue o valor"}}))
        self.assertIn("só uma", self.client.session["coment_erro"])
        Comentario.objects.filter(pk=c.pk).update(privada_em=None, data=timezone.now() - timedelta(days=8))
        with mock.patch("conversas.meta._req") as req:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "privado", "texto": "Oi"})
        req.assert_not_called()

    def test_ocultar_excluir_resolver_e_lead(self):
        self.fb()
        c = Comentario.objects.get()
        with mock.patch("conversas.meta._req", return_value={"success": True}) as req:
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "ocultar"})
            self.assertEqual(req.call_args.args[1:4], ("POST", "500_9_1", {"is_hidden": True}))
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "excluir"})
            self.assertEqual(req.call_args.args[1:3], ("DELETE", "500_9_1"))
        c.refresh_from_db()
        self.assertTrue(c.oculto and c.apagado)
        self.fb(cid="500_9_5", texto="Ótimo trabalho")
        c2 = Comentario.objects.get(externo_id="500_9_5")
        self.client.post(f"/admin/conversas/comentarios/{c2.id}", {"acao": "resolver"})
        c2.refresh_from_db()
        self.assertFalse(c2.pendente)
        self.client.post(f"/admin/conversas/comentarios/{c2.id}", {"acao": "lead"})
        c2.refresh_from_db()
        self.assertEqual((c2.pessoa.nome, c2.contato.origem), ("João Lima", "Facebook"))
        self.fb(cid="500_9_6", texto="Mais uma dúvida")
        self.assertEqual(Comentario.objects.get(externo_id="500_9_6").pessoa, c2.pessoa)  # já reconhecido

    def test_erro_de_permissao_explicado(self):
        from conversas.meta import ErroMeta

        self.fb()
        c = Comentario.objects.get()
        with mock.patch("conversas.meta._req", side_effect=ErroMeta("Meta 403: x", 403, 200)):
            self.client.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "responder", "texto": "Oi"})
        self.assertIn("Conecte a página de novo", self.client.session["coment_erro"])

    def test_vendedor_responde_mas_nao_exclui(self):
        self.fb()
        c = Comentario.objects.get()
        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        r = outro.get("/admin/conversas/comentarios")
        self.assertContains(r, "Quanto custa")
        self.assertNotContains(r, 'value="excluir"')
        with mock.patch("conversas.meta._req") as req:
            outro.post(f"/admin/conversas/comentarios/{c.id}", {"acao": "excluir"})
        req.assert_not_called()

    def test_contagem_no_post_do_marketing(self):
        from marketing.models import Post, PostDestino

        post = Post.objects.create(empresa=self.caddi, texto="Promo", situacao="publicado")
        PostDestino.objects.create(post=post, conta=self.conta, rede="facebook", nome="CADDI", situacao="publicado",
                                   publicado_id="500_9", link="https://fb/500_9")
        self.fb()
        self.fb(cid="500_9_7", texto="Quero!")
        r = self.client.get(f"/admin/marketing/redes/{post.id}")
        self.assertContains(r, "2 comentários")
