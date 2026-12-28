"""Anexos (enviar e receber, Microsoft 365 e IMAP), histórico de todos os canais no negócio e Chamar."""

import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core import mail
from django.test import override_settings

from conversas import correio
from conversas.models import Arquivo, Conversa, Mensagem
from conversas.tests.test_conversas import Base
from fila.models import Trabalho
from integracoes import cofre
from integracoes import microsoft
from marketing import caixa_entrada as cx
from marketing.models import CaixaEnvio
from painel.tests.test_login import SENHA


class ComPasta(Base):
    def setUp(self):
        super().setUp()
        self.pasta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.pasta, True)
        ajuste = override_settings(UPLOAD_DIR=self.pasta)
        ajuste.enable()
        self.addCleanup(ajuste.disable)

    def m365(self):
        cofre.guardar(self.caddi, "microsoft365", {"tenant": "T", "client_id": "C", "client_secret": "S"})
        self.config.provedor, self.config.canal_cadencias = "smtp", "microsoft365"
        self.config.save()


class AnexosEnvioTest(ComPasta):
    def test_envia_com_anexo_pelo_smtp_e_baixa(self):
        self.login()
        pdf = SimpleUploadedFile("Proposta ACME.pdf", b"%PDF-1.4 conteudo", content_type="application/pdf")
        r = self.client.post("/admin/conversas/novo", {"pessoa": self.ana.id, "para": "ana@acme.com", "assunto": "Proposta",
                                                       "texto": "Segue.", "anexos": [pdf]})
        self.assertEqual(r.status_code, 302)
        e = mail.outbox[0]
        self.assertEqual(e.attachments[0][0], "Proposta ACME.pdf")
        self.assertEqual(e.attachments[0][1], b"%PDF-1.4 conteudo")
        a = Arquivo.objects.get()
        self.assertTrue((self.pasta / "conversas" / a.arquivo).is_file())
        r = self.client.get(f"/admin/conversas/anexos/{a.id}")
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 conteudo")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual(r["Content-Type"], "application/octet-stream")
        r = self.client.get(f"/admin/conversas?c={a.mensagem.conversa_id}")
        self.assertContains(r, "Proposta ACME.pdf")
        # vendedor sem acesso à conversa não baixa
        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        self.assertEqual(outro.get(f"/admin/conversas/anexos/{a.id}").status_code, 404)

    def test_limites_e_tipos_bloqueados(self):
        with self.assertRaisesMessage(correio.ErroEnvio, "bloqueado"):
            correio.ler_uploads([SimpleUploadedFile("setup.exe", b"MZ")])
        grande = SimpleUploadedFile("video.mp4", b"0")
        grande.size = 16 * 1024 * 1024
        with self.assertRaisesMessage(correio.ErroEnvio, "15 MB"):
            correio.ler_uploads([grande])
        self.login()
        r = self.client.post("/admin/conversas/novo", {"pessoa": self.ana.id, "para": "ana@acme.com", "assunto": "a",
                                                       "texto": "b", "anexos": [SimpleUploadedFile("x.bat", b"x")]})
        self.assertContains(r, "bloqueado")
        self.assertEqual(len(mail.outbox), 0)

    def test_microsoft365_anexo_pequeno_e_grande(self):
        self.m365()
        chamadas, puts = [], []

        def chamar(empresa, metodo, caminho, corpo=None, params=None):
            chamadas.append((metodo, caminho.rsplit("/", 1)[-1], corpo))
            if caminho.endswith("/messages") and metodo == "POST":
                return {"id": "D1", "internetMessageId": "<d1@caddi>", "conversationId": "CV"}
            if caminho.endswith("createUploadSession"):
                return {"uploadUrl": "https://outlook.office.com/api/v2.0/upload/abc"}
            return {}

        grande = b"x" * (microsoft.LIMITE_SIMPLES + microsoft.PEDACO_UPLOAD + 10)
        with mock.patch("integracoes.microsoft.chamar", side_effect=chamar), \
                mock.patch("integracoes.microsoft._put_bytes", side_effect=lambda u, p, i, t: puts.append((i, len(p), t))):
            self.enviar(anexos=[{"nome": "a.pdf", "mime": "application/pdf", "conteudo": b"abc"},
                                {"nome": "b.zip", "mime": "application/zip", "conteudo": grande}])
        simples = [c for c in chamadas if c[1] == "attachments"]
        self.assertEqual(simples[0][2]["contentBytes"], "YWJj")
        self.assertTrue(any(c[1] == "createUploadSession" for c in chamadas))
        self.assertEqual([p[0] for p in puts], [0, microsoft.PEDACO_UPLOAD])
        self.assertEqual(sum(p[1] for p in puts), len(grande))
        self.assertEqual(chamadas[-1][1], "send")  # anexa antes de enviar
        self.assertEqual(Arquivo.objects.count(), 2)


class AnexosRecebidosTest(ComPasta):
    def test_imap_traz_o_arquivo(self):
        m = self.enviar()
        bruto = (f"From: Ana <ana@acme.com>\r\nTo: contato@caddi.com.br\r\nSubject: RE: {m.assunto}\r\n"
                 f"Message-ID: <r9@acme.com>\r\nIn-Reply-To: {m.message_id}\r\nMIME-Version: 1.0\r\n"
                 "Content-Type: multipart/mixed; boundary=\"B\"\r\n\r\n--B\r\nContent-Type: text/plain\r\n\r\nSegue o pedido.\r\n"
                 "--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"pedido.pdf\"\r\n"
                 "Content-Transfer-Encoding: base64\r\n\r\nJVBERi0xLjQ=\r\n--B--\r\n").encode()
        r = cx._de_email(m.conversa.caixa, "1", bruto)
        self.assertEqual(cx.processar(self.caddi, r), "resposta")
        a = Arquivo.objects.get()
        self.assertEqual((a.nome, a.mensagem.direcao), ("pedido.pdf", "entrada"))
        self.assertEqual((self.pasta / "conversas" / a.arquivo).read_bytes(), b"%PDF-1.4")

    def test_microsoft365_baixa_pela_fila(self):
        CaixaEnvio.objects.create(empresa=self.caddi, email="admin@propostas.local", sincronizar=True)
        d = {"chave": "ms:<x@acme>", "caixa": "admin@propostas.local", "de": "ana@acme.com", "assunto": "Contrato",
             "texto": "Segue assinado", "message_id": "<x@acme>", "graph_id": "G9", "ids_citados": [], "anexos": True}
        m = correio.registrar_recebida(self.caddi, d)
        m.refresh_from_db()
        self.assertEqual(m.anexos_obs, "baixando")
        self.assertTrue(Trabalho.objects.filter(nome="conversas.baixar_anexos").exists())
        lista = [{"id": "A1", "name": "contrato.pdf", "contentType": "application/pdf", "size": 10, "isInline": False,
                  "@odata.type": "#microsoft.graph.fileAttachment"},
                 {"id": "A2", "name": "logo.png", "size": 5, "isInline": True, "@odata.type": "#microsoft.graph.fileAttachment"},
                 {"id": "A3", "name": "enorme.iso", "size": 90 * 1024 * 1024, "isInline": False,
                  "@odata.type": "#microsoft.graph.fileAttachment"}]
        from conversas.tarefas import baixar_anexos

        with mock.patch("integracoes.microsoft.anexos_da_mensagem", return_value=lista), \
                mock.patch("integracoes.microsoft.baixar_anexo", return_value=b"PDF") as b:
            self.assertEqual(baixar_anexos(None, m.id), {"trazidos": 1})
        b.assert_called_once()
        m.refresh_from_db()
        self.assertEqual(list(m.arquivos.values_list("nome", flat=True)), ["contrato.pdf"])
        self.assertIn("acima de 25 MB", m.anexos_obs)


class NegocioCanaisTest(ComPasta):
    def setUp(self):
        super().setUp()
        from comercial.models import Negocio
        from comercial.servicos import garantir_inicio

        f = garantir_inicio(self.caddi)[0]
        self.ana.celular = "(19) 99888-7766"
        self.ana.save()
        self.n = Negocio.objects.create(empresa=self.caddi, funil=f, etapa=f.etapas.first(), titulo="Câmeras ACME",
                                        contato=self.org, pessoa=self.ana, responsavel=self.eu)
        self.url = f"/admin/comercial/negocios/{self.n.id}"
        self.login()

    def test_chamar_mostra_os_canais(self):
        r = self.client.get(self.url)
        self.assertContains(r, "Chamar ▾")
        self.assertContains(r, f"/admin/conversas/novo?pessoa={self.ana.id}&amp;para=ana@acme.com")
        self.assertContains(r, f"/admin/conversas/whatsapp?pessoa={self.ana.id}&amp;numero=5519998887766")
        self.assertContains(r, "Nenhuma mensagem trocada ainda")

    def test_whatsapp_registra_e_abre_e_historico_junta_canais(self):
        self.enviar(assunto="Orçamento", texto="Segue o orçamento por e-mail.")
        r = self.client.get(f"/admin/conversas/whatsapp?pessoa={self.ana.id}&numero=5519998887766&voltar={self.url}")
        self.assertContains(r, "+5519998887766")
        r = self.client.post("/admin/conversas/whatsapp", {"pessoa": self.ana.id, "numero": "5519998887766",
                                                           "texto": "Oi Ana, viu o e-mail?"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "https://wa.me/5519998887766?text=Oi%20Ana%2C%20viu%20o%20e-mail%3F")
        c = Conversa.objects.get(canal="whatsapp")
        self.assertEqual((c.pessoa, c.responsavel), (self.ana, self.eu))
        r = self.client.get(self.url)
        self.assertContains(r, "Segue o orçamento por e-mail.")
        self.assertContains(r, "Oi Ana, viu o e-mail?")
        self.assertContains(r, "canal-whatsapp")
        html = r.content.decode()
        self.assertLess(html.index("Segue o orçamento"), html.index("Oi Ana, viu"))  # em ordem
        r = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertContains(r, "Abrir no WhatsApp")
        self.assertNotContains(r, 'name="anexos"')
        self.assertEqual(Mensagem.objects.filter(conversa=c).count(), 1)

    def test_numero_que_nao_e_do_contato_recusado(self):
        r = self.client.post("/admin/conversas/whatsapp", {"pessoa": self.ana.id, "numero": "5511911112222", "texto": "x"})
        self.assertContains(r, "Escolha um número do contato")
