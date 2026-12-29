"""Cadência com cara de e-mail pessoal, envio pelo Microsoft 365, ritmo por caixa, leitura de respostas
e devoluções, avisos do provedor, checagem de domínio e revisão de conteúdo."""

import json
from datetime import timedelta
from unittest import mock

from django.core import mail
from cryptography.fernet import Fernet
from django.test import override_settings
from django.utils import timezone

from agenda.models import Tarefa
from integracoes import cofre
from marketing import cadencias as cd
from marketing import caixa_entrada as cx
from marketing import envio as sv
from marketing import render as rd
from marketing import ritmo
from marketing.models import (Assinatura, CaixaEnvio, Cadencia, Envio, EstadoEnvio, EstadoInscricao, Inscricao,
                              MensagemRecebida, Passo, Supressao)
from marketing.tests.test_marketing import BLOCOS, Comum
from nucleo.models import Usuario


CHAVE = Fernet.generate_key().decode()


@override_settings(CHAVE_COFRE=CHAVE)
class Base(Comum):
    def setUp(self):
        super().setUp()
        self.eu = Usuario.objects.get(email="admin@propostas.local")
        self.cad = Cadencia.objects.create(empresa=self.caddi, nome="Prospecção", dias_uteis=False, hora_inicio=0,
                                           hora_fim=24, sair_quando=dict(cd.SAIDAS_PADRAO))
        Passo.objects.create(cadencia=self.cad, ordem=0, tipo="email", modelo=self.modelo, espera_dias=0)
        Passo.objects.create(cadencia=self.cad, ordem=1, tipo="email", modelo=self.modelo, espera_dias=3)
        Assinatura.objects.create(empresa=self.caddi, usuario=self.eu, texto="Ana Admin\n**CADDI**")

    def inscrever(self, pessoa=None):
        i, problema = cd.inscrever(self.cad, pessoa=pessoa or self.ana, responsavel=self.eu)
        self.assertEqual(problema, "")
        return i

    def passo_e_envio(self):
        Inscricao.objects.update(proximo_em=timezone.now())
        CaixaEnvio.objects.update(proximo_livre_em=None)
        cd.avancar()
        Envio.objects.filter(estado=EstadoEnvio.FILA).update(enviar_em=timezone.now())
        from fila.models import Trabalho

        Trabalho.objects.filter(estado="pendente").update(executar_em=timezone.now())
        self.rodar_fila()


class EstiloPessoalTest(Base):
    def test_html_sem_marca_pixel_nem_links_trocados(self):
        m = rd.montar_pessoal(self.caddi, "Oi", rd.validar_blocos(BLOCOS), rd.Destino(nome="Ana"), assinatura="Fulano",
                              token="tok", texto_saida="Responda sair.")
        self.assertNotIn("/e/a/tok.gif", m.html)
        self.assertNotIn("/e/c/tok", m.html)
        self.assertNotIn("<h1", m.html)
        self.assertNotIn("<table", m.html)
        self.assertIn('href="https://caddi.com.br/comprar"', m.html)
        self.assertIn("Fulano", m.html)
        self.assertIn("Responda sair.", m.texto)

    def test_smtp_sem_cabecalhos_de_massa_e_acompanhamento_na_mesma_conversa(self):
        self.inscrever()
        self.passo_e_envio()
        primeiro = mail.outbox[-1]
        self.assertNotIn("List-Unsubscribe", primeiro.extra_headers)
        self.assertNotIn("X-Envio", primeiro.extra_headers)
        self.assertIn("Ana Admin", primeiro.alternatives[0][0])
        self.assertIn("sair", primeiro.body)
        e1 = Envio.objects.get()
        self.assertTrue(e1.message_id.startswith("<"))
        self.assertEqual(primeiro.extra_headers["Message-ID"], e1.message_id)
        self.passo_e_envio()
        segundo = mail.outbox[-1]
        self.assertEqual(segundo.subject, f"RE: {primeiro.subject}")
        self.assertEqual(segundo.extra_headers["In-Reply-To"], e1.message_id)
        self.assertIn(e1.message_id, segundo.extra_headers["References"])
        e2 = Envio.objects.exclude(pk=e1.pk).get()
        self.assertEqual(e2.conversa_id, e1.message_id)

    def test_vendedor_do_mesmo_dominio_envia_em_nome_proprio(self):
        self.eu.email = "ana.admin@caddi.com.br"
        self.eu.save()
        self.inscrever()
        self.passo_e_envio()
        self.assertEqual(mail.outbox[-1].from_email, "Administrador <ana.admin@caddi.com.br>"
                         if self.eu.nome == "Administrador" else f"{self.eu.nome} <ana.admin@caddi.com.br>")
        self.assertEqual(mail.outbox[-1].reply_to, [])

    def test_estilo_campanha_continua_com_layout(self):
        self.cad.estilo = "marketing"
        self.cad.save()
        self.inscrever()
        self.passo_e_envio()
        self.assertIn("<table", mail.outbox[-1].alternatives[0][0])


class FakeGraph:
    def __init__(self):
        self.chamadas = []
        self.n = 0

    def __call__(self, empresa, metodo, caminho, corpo=None, params=None):
        self.chamadas.append((metodo, caminho, corpo))
        if metodo == "POST" and caminho.endswith("/messages"):
            self.n += 1
            return {"id": f"ID{self.n}", "internetMessageId": f"<m{self.n}@caddi.com.br>", "conversationId": "CONV1"}
        if caminho.endswith("/createReply"):
            self.n += 1
            return {"id": f"ID{self.n}", "internetMessageId": f"<m{self.n}@caddi.com.br>", "conversationId": "CONV1",
                    "body": {"content": "<html><body><div>histórico</div></body></html>"}}
        return {}


class Microsoft365Test(Base):
    def setUp(self):
        super().setUp()
        self.config.provedor, self.config.canal_cadencias = "smtp", "microsoft365"
        self.config.save()
        cofre.guardar(self.caddi, "microsoft365", {"tenant": "t", "client_id": "c", "client_secret": "s"})

    def test_sai_da_caixa_do_vendedor_e_responde_na_mesma_conversa(self):
        fake = FakeGraph()
        with mock.patch("integracoes.microsoft.chamar", fake):
            self.inscrever()
            self.passo_e_envio()
            self.passo_e_envio()
        caminhos = [c[1] for c in fake.chamadas]
        self.assertEqual(caminhos[0], "/users/admin%40propostas.local/messages")
        self.assertEqual(caminhos[1], "/users/admin%40propostas.local/messages/ID1/send")
        self.assertEqual(caminhos[2], "/users/admin%40propostas.local/messages/ID1/createReply")
        patch = fake.chamadas[3][2]
        self.assertTrue(patch["body"]["content"].startswith("<html><body><html>"))  # texto novo acima do histórico
        self.assertIn("histórico", patch["body"]["content"])
        e1, e2 = Envio.objects.order_by("enviado_em")
        self.assertEqual((e1.caixa, e1.conversa_id, e1.graph_id), ("admin@propostas.local", "CONV1", "ID1"))
        self.assertEqual(e2.estado, EstadoEnvio.ENVIADO)
        self.assertEqual(len(mail.outbox), 0)  # nada pelo SMTP

    def test_erro_permanente_marca_falha_sem_repetir(self):
        from integracoes.microsoft import ErroMicrosoft

        with mock.patch("integracoes.microsoft.chamar", side_effect=ErroMicrosoft("Microsoft 403: Access denied", 403)):
            self.inscrever()
            self.passo_e_envio()
        e = Envio.objects.get()
        self.assertEqual(e.estado, EstadoEnvio.FALHOU)
        self.assertIn("403", e.erro)

    def test_token_e_chamada_http(self):
        from django.core.cache import cache

        from integracoes import microsoft

        cache.clear()
        respostas = [{"access_token": "TK", "expires_in": 3600}, {"displayName": "Admin"}]
        with mock.patch("integracoes.microsoft._http", side_effect=respostas) as h:
            self.assertEqual(microsoft.testar(self.caddi, "admin@propostas.local"), "Admin")
        self.assertIn("/t/oauth2/v2.0/token", h.call_args_list[0].args[1])
        self.assertEqual(h.call_args_list[1].args[3]["Authorization"], "Bearer TK")
        self.assertEqual(h.call_args_list[1].args[3]["Prefer"], 'IdType="ImmutableId"')


class RitmoTest(Base):
    def test_limite_diario_e_intervalo(self):
        self.config.limite_diario_caixa, self.config.intervalo_min_seg, self.config.intervalo_max_seg = 2, 100, 100
        self.config.save()
        caixa = "contato@caddi.com.br"
        a = ritmo.reservar(self.caddi, caixa, self.cad, self.config)
        b = ritmo.reservar(self.caddi, caixa, self.cad, self.config)
        c = ritmo.reservar(self.caddi, caixa, self.cad, self.config)
        self.assertEqual((b - a).total_seconds(), 100)
        self.assertGreater(timezone.localtime(c).date(), timezone.localtime(a).date())

    def test_devolucoes_pausam_a_caixa_e_a_cadencia_espera(self):
        caixa = "contato@caddi.com.br"
        for n in range(20):
            Envio.objects.create(empresa=self.caddi, email=f"x{n}@x.com", token=sv.novo_token(), caixa=caixa,
                                 estado=EstadoEnvio.DEVOLVIDO if n < 2 else EstadoEnvio.ENVIADO, enviado_em=timezone.now())
        CaixaEnvio.objects.create(empresa=self.caddi, email=caixa)
        self.assertTrue(ritmo.conferir(self.caddi, caixa))
        i = self.inscrever()
        cd.avancar()
        i.refresh_from_db()
        self.assertEqual(i.passo_atual, 0)
        self.assertGreater(i.proximo_em, timezone.now() + timedelta(hours=12))
        self.assertFalse(Envio.objects.filter(inscricao=i).exists())
        # retomar pela tela
        self.login()
        c = CaixaEnvio.objects.get()
        self.client.post(f"/admin/marketing/saude/caixas/{c.id}/retomar")
        c.refresh_from_db()
        self.assertEqual(c.pausada_motivo, "")

    @override_settings(VERIFICAR_DNS_EMAIL=True)
    def test_dominio_sem_email_nao_entra(self):
        import dns.resolver

        with mock.patch("dns.resolver.Resolver.resolve", side_effect=dns.resolver.NXDOMAIN):
            _, problema = cd.inscrever(self.cad, pessoa=self.ana)
        self.assertIn("não existe", problema)


class CaixaEntradaTest(Base):
    def setUp(self):
        super().setUp()
        self.i = self.inscrever()
        self.passo_e_envio()
        self.e = Envio.objects.get()

    def recebida(self, **kw):
        dados = {"chave": f"k{MensagemRecebida.objects.count()}", "caixa": self.e.caixa, "de": "ana@acme.com",
                 "assunto": f"RE: {self.e.assunto}", "texto": "Oi! Tenho interesse, me liga amanhã.\n\nDe: CADDI\n> texto",
                 "cabecalhos": {"in-reply-to": self.e.message_id}}
        dados.update(kw)
        return cx.Recebida(**dados)

    def test_resposta_tira_da_cadencia_e_cria_tarefa(self):
        self.assertEqual(cx.processar(self.caddi, self.recebida()), "resposta")
        self.i.refresh_from_db()
        self.assertEqual(self.i.estado, EstadoInscricao.SAIU)
        self.assertEqual(self.i.motivo_saida, "Respondeu o e-mail")
        self.e.refresh_from_db()
        self.assertIsNotNone(self.e.respondido_em)
        t = Tarefa.objects.get(modulo="marketing", titulo__startswith="Responder")
        self.assertEqual(t.responsavel, self.eu)
        self.assertIn("me liga amanhã", t.notas)
        self.assertNotIn("> texto", t.notas)
        # a mesma mensagem não é processada duas vezes
        self.assertIsNone(cx.processar(self.caddi, self.recebida(chave="k0")))

    def test_pedido_para_sair(self):
        self.assertEqual(cx.processar(self.caddi, self.recebida(texto="Por favor, me remova da lista.")), "saida")
        self.assertTrue(Supressao.objects.filter(email="ana@acme.com", motivo="descadastro").exists())
        self.assertFalse(Tarefa.objects.filter(titulo__startswith="Responder").exists())

    def test_resposta_automatica_nao_interrompe(self):
        r = self.recebida(assunto="Resposta automática: estou de férias", cabecalhos={"auto-submitted": "auto-replied"})
        self.assertEqual(cx.processar(self.caddi, r), "automatica")
        self.i.refresh_from_db()
        self.assertEqual(self.i.estado, EstadoInscricao.ATIVA)

    def test_devolucao_pelo_corpo(self):
        r = self.recebida(de="postmaster@outlook.com", assunto="Não é possível entregar: Oi", cabecalhos={},
                          texto="Não foi possível entregar a mensagem para ana@acme.com. 550 5.1.1 User unknown")
        self.assertEqual(cx.processar(self.caddi, r), "devolucao")
        self.e.refresh_from_db()
        self.assertEqual(self.e.estado, EstadoEnvio.DEVOLVIDO)
        self.assertTrue(Supressao.objects.filter(email="ana@acme.com", motivo="devolucao").exists())
        self.i.refresh_from_db()
        self.assertEqual(self.i.estado, EstadoInscricao.SAIU)

    def test_devolucao_temporaria_nao_bloqueia(self):
        r = self.recebida(de="mailer-daemon@x.com", assunto="Delivery Status Notification (Failure)", cabecalhos={},
                          texto="ana@acme.com: 452 4.2.2 Mailbox full")
        self.assertEqual(cx.processar(self.caddi, r), "devolucao_temp")
        self.assertFalse(Supressao.objects.exists())

    def test_email_qualquer_da_caixa_e_ignorado(self):
        r = self.recebida(de="fornecedor@y.com", assunto="Boleto", cabecalhos={}, texto="segue boleto")
        self.assertEqual(cx.processar(self.caddi, r), "outra")
        self.i.refresh_from_db()
        self.assertEqual(self.i.estado, EstadoInscricao.ATIVA)

    def test_leitura_microsoft(self):
        msg = {"id": "X1", "internetMessageId": "<resp@acme.com>", "conversationId": "",
               "from": {"emailAddress": {"address": "Ana@Acme.com"}}, "subject": "RE: oi",
               "receivedDateTime": "2026-12-20T10:00:00Z", "body": {"contentType": "html", "content": "<p>Pode ligar</p>"},
               "internetMessageHeaders": [{"name": "In-Reply-To", "value": self.e.message_id}]}
        c = CaixaEnvio.objects.get(email=self.e.caixa)
        with mock.patch("integracoes.microsoft.recebidas", return_value=[msg]) as rec:
            self.assertEqual(cx.ler_microsoft(self.caddi, c), 1)
        self.assertRegex(rec.call_args.args[2], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        c.refresh_from_db()
        self.assertIsNotNone(c.ultima_leitura_em)
        self.assertEqual(MensagemRecebida.objects.get().tipo, "resposta")

    def test_dsn_por_imap(self):
        bruto = (
            "From: Mail Delivery System <MAILER-DAEMON@mx.x.com>\r\nTo: contato@caddi.com.br\r\n"
            "Subject: Undelivered Mail Returned to Sender\r\nMessage-ID: <dsn1@mx.x.com>\r\n"
            "Content-Type: multipart/report; report-type=delivery-status; boundary=\"B\"\r\nMIME-Version: 1.0\r\n\r\n"
            "--B\r\nContent-Type: text/plain\r\n\r\nCould not deliver.\r\n"
            "--B\r\nContent-Type: message/delivery-status\r\n\r\nFinal-Recipient: rfc822; ana@acme.com\r\nStatus: 5.1.1\r\n\r\n"
            f"--B\r\nContent-Type: text/rfc822-headers\r\n\r\nMessage-ID: {self.e.message_id}\r\n\r\n--B--\r\n").encode()
        r = cx._de_email(self.e.caixa, "1", bruto)
        self.assertEqual(cx.classificar(r), "devolucao")
        self.assertEqual(cx.processar(self.caddi, r), "devolucao")
        self.e.refresh_from_db()
        self.assertEqual(self.e.estado, EstadoEnvio.DEVOLVIDO)


@override_settings(CHAVE_COFRE=CHAVE)
class AvisosProvedorTest(Comum):
    def setUp(self):
        super().setUp()
        self.config.token_avisos = "segredo123"
        self.config.save()
        self.e = Envio.objects.create(empresa=self.caddi, pessoa=self.ana, email="ana@acme.com", token=sv.novo_token(),
                                      estado=EstadoEnvio.ENVIADO, enviado_em=timezone.now(), message_id="<abc@caddi.com.br>")

    def test_ses_bounce(self):
        notif = {"notificationType": "Bounce", "bounce": {"bounceType": "Permanent", "bouncedRecipients": [
            {"emailAddress": "ana@acme.com", "diagnosticCode": "550 user unknown"}]},
                 "mail": {"headers": [{"name": "Message-ID", "value": "<abc@caddi.com.br>"}]}}
        corpo = {"Type": "Notification", "Message": json.dumps(notif)}
        r = self.client.post("/webhooks/ses?empresa=caddi&t=segredo123", json.dumps(corpo), content_type="text/plain")
        self.assertEqual(r.status_code, 200)
        self.rodar_fila()
        self.e.refresh_from_db()
        self.assertEqual(self.e.estado, EstadoEnvio.DEVOLVIDO)
        self.assertTrue(Supressao.objects.filter(email="ana@acme.com", motivo="devolucao").exists())

    def test_ses_confirmacao_so_em_host_da_aws(self):
        corpo = {"Type": "SubscriptionConfirmation", "SubscribeURL": "https://malicioso.com/confirmar"}
        with mock.patch("urllib.request.urlopen") as u:
            self.client.post("/webhooks/ses?empresa=caddi&t=segredo123", json.dumps(corpo), content_type="text/plain")
            self.rodar_fila()
        u.assert_not_called()

    def test_brevo_spam_e_token_errado(self):
        self.assertEqual(self.client.post("/webhooks/brevo?empresa=caddi&t=errado", "{}",
                                          content_type="application/json").status_code, 401)
        self.client.post("/webhooks/brevo?empresa=caddi&t=segredo123",
                         json.dumps({"event": "spam", "email": "ana@acme.com"}), content_type="application/json")
        self.client.post("/webhooks/brevo?empresa=caddi&t=segredo123",
                         json.dumps({"event": "soft_bounce", "email": "bia@x.com"}), content_type="application/json")
        self.rodar_fila()
        self.assertEqual(list(Supressao.objects.values_list("email", "motivo")), [("ana@acme.com", "reclamacao")])


class DominioRevisaoTest(Base):
    def test_checagem_microsoft365(self):
        from marketing import dominio

        txt = {"caddi.com.br": ["v=spf1 include:spf.protection.outlook.com -all"], "_dmarc.caddi.com.br": []}
        with mock.patch.object(dominio, "_mx", return_value=["caddi-com-br.mail.protection.outlook.com"]), \
                mock.patch.object(dominio, "_txt", side_effect=lambda n: txt.get(n, [])), \
                mock.patch.object(dominio, "_cname", return_value=""):
            itens = {i.nome: i for i in dominio.verificar("caddi.com.br", "microsoft365", "brevo")}
        self.assertEqual(itens["MX (recebimento)"].situacao, "ok")
        self.assertEqual(itens["SPF"].situacao, "erro")
        self.assertIn("include:spf.brevo.com", itens["SPF"].corrigir)
        self.assertEqual(itens["DKIM (Microsoft 365)"].situacao, "erro")
        self.assertEqual(itens["DMARC"].situacao, "erro")
        self.assertIn("news.caddi.com.br", itens["Separação de reputação"].corrigir)

    def test_revisao_aponta_problemas(self):
        from marketing.revisao import revisar

        self.modelo.assunto = "PROMOÇÃO imperdível!!"
        self.modelo.blocos = BLOCOS + [{"tipo": "texto", "texto": "Olá {{contato.primeiro_nome}} [a](https://a.com)"}]
        self.modelo.save()
        self.cad.rastrear_cliques, self.cad.texto_saida = True, ""
        passos = list(self.cad.passos.select_related("modelo"))
        passos[1].espera_dias = 1
        textos = " | ".join(t for _, t in revisar(self.cad, passos, self.config))
        for trecho in ("Rastrear cliques", "Sem frase de saída", "menos de 2 dias", "MAIÚSCULAS", "imperdível",
                       "3 links", "sem valor padrão"):
            self.assertIn(trecho, textos)

    def test_telas(self):
        self.login()
        from marketing import dominio

        with mock.patch.object(dominio, "verificar", return_value=[dominio.Item("SPF", "ok", "v=spf1 -all")]):
            r = self.client.get("/admin/marketing/saude?verificar=1")
        self.assertContains(r, "v=spf1 -all")
        r = self.client.get(f"/admin/marketing/cadencias/{self.cad.id}")
        self.assertContains(r, "Revisão de entregabilidade")
        self.client.post("/admin/marketing/assinatura", {"texto": "Fulano\nCADDI"})
        self.assertEqual(Assinatura.objects.get(usuario=self.eu).texto, "Fulano\nCADDI")
        self.assertContains(self.client.get("/admin/marketing/assinatura"), "Fulano")
        # sem validação, ligar o Microsoft 365 leva ao passo a passo
        r = self.client.post("/admin/marketing/envio", {"acao": "cadencias", "canal_cadencias": "microsoft365",
                                                        "limite_diario_caixa": "35"})
        self.assertRedirects(r, "/admin/marketing/envio/microsoft365", fetch_redirect_response=False)
        self.client.post("/admin/marketing/envio/microsoft365", {"acao": "salvar", "tenant": "T", "client_id": "C",
                                                                 "client_secret": "S", "segredo_expira": "2027-12-01"})
        r = self.client.post("/admin/marketing/envio", {"acao": "cadencias", "canal_cadencias": "smtp",
                                                        "limite_diario_caixa": "35"})
        self.assertRedirects(r, "/admin/marketing/envio?ok=1", fetch_redirect_response=False)
        self.config.refresh_from_db()
        self.assertEqual((self.config.canal_cadencias, self.config.limite_diario_caixa), ("smtp", 35))
        self.assertEqual(cofre.ler(self.caddi, "microsoft365")["client_secret"], "S")
        r = self.client.get("/admin/marketing/envio")
        self.assertNotContains(r, 'value="S"')
        self.client.post("/admin/marketing/envio", {"acao": "token"})
        self.config.refresh_from_db()
        self.assertTrue(self.config.token_avisos)
        self.assertContains(self.client.get("/admin/marketing/envio"), f"t={self.config.token_avisos}")

    def test_previa_usa_endereco_relativo_do_logo(self):
        m = rd.montar(self.caddi, "a", BLOCOS, rd.Destino(), previa=True)
        self.assertRegex(m.html, r'<img src="/empresas/caddi/')
        m = rd.montar(self.caddi, "a", BLOCOS, rd.Destino())
        self.assertRegex(m.html, r'<img src="https?://[^"]+/empresas/caddi/')


class AssinaturaVisualTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def salvar(self, **extra):
        dados = {"modo": "visual", "nome": "Ana <b>Admin</b>", "cargo": "Comercial", "empresa": "CADDI",
                 "email": "ana@caddi.com.br", "celular": "(11) 99999-0000", "whatsapp": "1", "site": "www.caddi.com.br",
                 "layout": "lado", "cor": "#123456", "rede_linkedin": "linkedin.com/company/caddi",
                 "rede_instagram": "javascript:alert(1)", **extra}
        return self.client.post("/admin/marketing/assinatura", dados)

    def test_gera_html_seguro_com_redes_e_whatsapp(self):
        from marketing import assinatura as visual

        self.salvar()
        a = Assinatura.objects.get(usuario=self.eu)
        self.assertEqual(a.modo, "visual")
        self.assertEqual(a.dados["redes"], {"linkedin": "https://linkedin.com/company/caddi"})
        html = visual.html(a.dados, "https://crm.x")
        self.assertIn("Ana &lt;b&gt;Admin&lt;/b&gt;", html)
        self.assertNotIn("<b>Admin", html)
        self.assertIn("https://wa.me/5511999990000", html)
        self.assertIn("#123456", html)
        self.assertNotIn("javascript", html)

    def test_imagem_so_do_crm_ou_https(self):
        r = self.salvar(foto="http://evil/x.png\" onerror=\"x", logo="/uploads/../segredo")
        self.assertContains(r, "Imagem recusada")
        a = Assinatura.objects.get(usuario=self.eu)
        self.assertNotIn("foto", a.dados)
        self.assertNotIn("logo", a.dados)

    def test_upload_reduz_e_vai_no_email(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        b = io.BytesIO()
        Image.new("RGB", (1200, 1200), (10, 20, 30)).save(b, "JPEG")
        r = self.client.post("/admin/marketing/assinatura/imagem",
                             {"tipo": "foto", "arquivo": SimpleUploadedFile("eu.jpg", b.getvalue(), "image/jpeg")})
        url = r.json()["url"]
        self.assertRegex(url, r"^/uploads/[0-9a-f]{32}\.jpg$")
        from django.conf import settings

        self.assertEqual(Image.open(settings.UPLOAD_DIR / url.rsplit("/", 1)[1]).width, 320)
        self.salvar(foto=url)
        m = rd.montar_pessoal(self.caddi, "Oi", rd.validar_blocos(BLOCOS), rd.Destino(nome="Ana"),
                              assinatura=sv.assinatura_de(self.caddi, self.eu))
        self.assertIn(url, m.html)
        self.assertIn("Ana <b>Admin</b>", m.texto)  # parte só texto, sem HTML interpretado

    def test_upload_recusa_o_que_nao_e_imagem(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        r = self.client.post("/admin/marketing/assinatura/imagem",
                             {"arquivo": SimpleUploadedFile("x.png", b"<svg onload=alert(1)>", "image/png")})
        self.assertEqual(r.status_code, 415)

    def test_previa_ao_vivo_e_modo_texto_continua(self):
        r = self.client.post("/admin/marketing/assinatura/previa", {"modo": "visual", "nome": "Beto", "cor": "#ff0000"})
        self.assertIn("Beto", r.json()["html"])
        self.client.post("/admin/marketing/assinatura", {"modo": "texto", "texto": "Só texto\nCADDI"})
        self.assertEqual(sv.assinatura_de(self.caddi, self.eu), "Só texto\nCADDI")
