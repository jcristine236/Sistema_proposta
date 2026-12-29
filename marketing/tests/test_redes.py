"""Posts agendados no Facebook e no Instagram: editor, conferências, fila, publicação e link das mídias."""

import io
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from conversas.models import ContaSocial
from conversas.tests.test_anexos_canais import ComPasta
from fila.models import Trabalho
from fila.trabalhador import executar
from integracoes import cofre
from marketing.models import Post, PostDestino, PostMidia
from painel.tests.test_login import SENHA


def png():
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGBA", (40, 30), (255, 0, 0, 128)).save(b, "PNG")
    return SimpleUploadedFile("arte.png", b.getvalue(), content_type="image/png")


@override_settings(PUBLIC_BASE_URL="https://crm.exemplo.com")
class PostsBase(ComPasta):
    def setUp(self):
        super().setUp()
        self.conta = ContaSocial.objects.create(empresa=self.caddi, page_id="500", page_nome="CADDI", ig_id="700",
                                                ig_usuario="caddi.oficial", token_webhook="w" * 40)
        cofre.guardar(self.caddi, self.conta.cofre, {"token": "TP"})
        self.login()
        self.fb, self.ig = f"{self.conta.id}:facebook", f"{self.conta.id}:instagram"

    def criar(self, acao="agendar", destinos=None, midias=None, texto="Promoção de interfones #condominio", quando=None):
        quando = quando or timezone.localtime() + timedelta(days=2)
        dados = {"acao": acao, "texto": texto, "destino": destinos or [self.fb, self.ig],
                 "data": quando.date().isoformat(), "hora": quando.strftime("%H:%M")}
        if midias is not None:
            dados["midias"] = midias
        return self.client.post("/admin/marketing/redes/novo", dados)

    def rodar(self, respostas):
        with mock.patch("conversas.meta._req", side_effect=respostas) as req:
            for t in Trabalho.objects.filter(nome="marketing.publicar_post", estado="pendente"):
                Trabalho.objects.filter(pk=t.pk).update(executar_em=timezone.now())
                t.refresh_from_db()
                executar(t)
        return req


class EditorTest(PostsBase):
    def test_agenda_e_aparece_no_calendario(self):
        r = self.criar(midias=[png()])
        post = Post.objects.get()
        self.assertRedirects(r, f"/admin/marketing/redes/{post.id}", fetch_redirect_response=False)
        self.assertEqual(post.situacao, "agendado")
        self.assertEqual(set(post.destinos.values_list("rede", flat=True)), {"facebook", "instagram"})
        m = PostMidia.objects.get()
        self.assertEqual((m.mime, m.nome), ("image/jpeg", "arte.jpg"))  # PNG virou JPG para o Instagram
        t = Trabalho.objects.get(nome="marketing.publicar_post")
        self.assertAlmostEqual(t.executar_em.timestamp(), post.agendado_para.timestamp(), delta=1)
        mes = timezone.localtime(post.agendado_para)
        r = self.client.get(f"/admin/marketing/redes?mes={mes.year}-{mes.month}")
        self.assertContains(r, f"/admin/marketing/redes/{post.id}")
        self.assertContains(r, "Promoção de interfones")

    def test_instagram_sem_imagem_nao_agenda(self):
        r = self.criar()
        self.assertContains(r, "O Instagram não publica só texto")
        self.assertEqual(Post.objects.get().situacao, "rascunho")
        self.assertFalse(Trabalho.objects.filter(nome="marketing.publicar_post").exists())

    def test_hora_passada_e_rascunho(self):
        r = self.criar(destinos=[self.fb], quando=timezone.localtime() - timedelta(hours=2))
        self.assertContains(r, "Essa hora já passou")
        self.criar(acao="rascunho", destinos=[self.fb], texto="Ideia")
        self.assertTrue(Post.objects.filter(texto="Ideia", situacao="rascunho").exists())

    def test_cancelar_e_duplicar(self):
        self.criar(destinos=[self.fb])
        post = Post.objects.get()
        self.client.post(f"/admin/marketing/redes/{post.id}/acao", {"acao": "cancelar"})
        post.refresh_from_db()
        self.assertEqual(post.situacao, "rascunho")
        self.rodar([])  # o trabalho antigo não publica rascunho
        self.client.post(f"/admin/marketing/redes/{post.id}/acao", {"acao": "duplicar"})
        self.assertEqual(Post.objects.count(), 2)

    def test_vendedor_so_ve(self):
        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        self.assertEqual(outro.get("/admin/marketing/redes").status_code, 200)
        r = outro.post("/admin/marketing/redes/novo", {"acao": "rascunho", "texto": "x"})
        self.assertRedirects(r, "/admin/sem-permissao", fetch_redirect_response=False)


class PublicarTest(PostsBase):
    def test_facebook_e_instagram_com_imagem(self):
        self.criar(acao="publicar", midias=[png()])
        req = self.rodar([
            {"id": "f1", "post_id": "500_f1"},          # Facebook: foto
            {"id": "c1"},                                # Instagram: contêiner
            {"status_code": "FINISHED"},                 # pronto
            {"id": "ig1"},                               # publicado
            {"permalink": "https://www.instagram.com/p/abc/"}])
        post = Post.objects.get()
        self.assertEqual(post.situacao, "publicado")
        fb = PostDestino.objects.get(rede="facebook")
        self.assertEqual((fb.publicado_id, fb.link), ("500_f1", "https://www.facebook.com/500_f1"))
        self.assertEqual(PostDestino.objects.get(rede="instagram").link, "https://www.instagram.com/p/abc/")
        foto = req.call_args_list[0].args
        self.assertEqual((foto[0], foto[2]), ("TP", "500/photos"))
        self.assertTrue(foto[3]["url"].startswith("https://crm.exemplo.com/api/marketing/midia/"))
        caminho = foto[3]["url"].split("crm.exemplo.com", 1)[1]
        anon = self.client_class()
        r = anon.get(caminho)
        self.assertEqual(r["Content-Type"], "image/jpeg")
        self.assertEqual(anon.get(caminho[:-2] + "xx").status_code, 404)
        self.assertEqual(req.call_args_list[3].args[3], {"creation_id": "c1"})

    def test_video_do_instagram_espera_processar(self):
        video = SimpleUploadedFile("reel.mp4", b"\x00\x00\x00 ftypmp4", content_type="video/mp4")
        self.criar(acao="publicar", destinos=[self.ig], midias=[video])
        self.rodar([{"id": "c9"}, {"status_code": "IN_PROGRESS"}])
        d = PostDestino.objects.get()
        self.assertEqual((d.situacao, d.etapa["conteiner"]), ("processando", "c9"))
        self.assertEqual(Post.objects.get().situacao, "publicando")
        self.assertTrue(Trabalho.objects.filter(nome="marketing.publicar_post", estado="pendente").exists())
        req = self.rodar([{"status_code": "FINISHED"}, {"id": "ig9"}, {"permalink": "https://www.instagram.com/reel/x/"}])
        self.assertEqual(req.call_args_list[0].args[2], "c9")  # não cria outro contêiner
        self.assertEqual(Post.objects.get().situacao, "publicado")

    def test_carrossel_e_album(self):
        self.criar(acao="publicar", midias=[png(), png()])
        req = self.rodar([{"id": "p1"}, {"id": "p2"}, {"id": "500_alb"},
                          {"id": "k1"}, {"id": "k2"}, {"id": "car"}, {"status_code": "FINISHED"}, {"id": "ig2"},
                          {"permalink": "https://www.instagram.com/p/car/"}])
        chamadas = [c.args for c in req.call_args_list]
        self.assertEqual(chamadas[2][3]["attached_media"], [{"media_fbid": "p1"}, {"media_fbid": "p2"}])
        self.assertEqual(chamadas[5][3]["children"], "k1,k2")
        self.assertEqual(Post.objects.get().situacao, "publicado")

    def test_falha_em_uma_rede_fica_parcial_e_tenta_de_novo(self):
        from conversas.meta import ErroMeta

        self.criar(acao="publicar", midias=[png()])
        self.rodar([{"id": "f1", "post_id": "500_f1"}, ErroMeta("Meta 403: sem permissão", 403, 200)])
        post = Post.objects.get()
        self.assertEqual(post.situacao, "parcial")
        ig = PostDestino.objects.get(rede="instagram")
        self.assertIn("Conecte a página de novo", ig.erro)
        r = self.client.get(f"/admin/marketing/redes/{post.id}")
        self.assertContains(r, "ver publicação")
        self.client.post(f"/admin/marketing/redes/{post.id}/acao", {"acao": "tentar"})
        req = self.rodar([{"id": "c1"}, {"status_code": "FINISHED"}, {"id": "ig1"}, {"permalink": "https://i/p"}])
        self.assertEqual(req.call_args_list[0].args[2], "700/media")  # o Facebook não sai de novo
        self.assertEqual(Post.objects.get().situacao, "publicado")

    @override_settings(PUBLIC_BASE_URL="")
    def test_sem_endereco_publico_explica(self):
        type(self.caddi).objects.filter(pk=self.caddi.pk).update(dominio_propostas="")
        self.criar(acao="publicar", destinos=[self.fb], midias=[png()])
        self.rodar([])
        self.assertIn("endereço público", PostDestino.objects.get().erro)


class CentralRedesTest(PostsBase):
    def test_central_mostra_contas_kpis_e_passos(self):
        self.criar(destinos=[self.fb])
        self.assertEqual(Post.objects.get().situacao, "agendado")
        r = self.client.get("/admin/marketing/redes/central")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Central de redes sociais")
        self.assertContains(r, "@caddi.oficial")
        self.assertContains(r, "Promoção de interfones")  # próximo post
        for rede in ("LinkedIn", "YouTube", "TikTok", "Pinterest", "Telegram", "@BotFather"):
            self.assertContains(r, rede)
        self.assertContains(r, "/admin/conversas/redes#rede-telegram")
        self.assertContains(r, "Em breve nesta plataforma")  # LinkedIn sem app configurado

    def test_nova_campanha_escolhe_o_tipo(self):
        r = self.client.get("/admin/marketing/campanhas/tipo")
        self.assertEqual(r.status_code, 200)
        for t in ("E-mail marketing", "Redes sociais", "Cadência", "Google Ads", "WhatsApp em massa"):
            self.assertContains(r, t)
        self.assertContains(r, 'href="/admin/marketing/campanhas/nova"')
        self.assertContains(r, 'href="/admin/marketing/redes/novo"')
