"""WhatsApp ligado pela Evolution API: configuração, QR code, webhook (mensagens, mídias, status) e envio."""

import base64
import json
from unittest import mock

from contatos.models import Atividade, Contato, Pessoa
from django.test import override_settings

from conversas import whatsapp as wa
from conversas.models import Arquivo, ConfigWhatsapp, Conversa, Mensagem
from conversas.tests.test_anexos_canais import ComPasta
from integracoes import cofre
from painel.tests.test_login import SENHA

TOKEN = "t" * 40


class WhatsappBase(ComPasta):
    def setUp(self):
        super().setUp()
        self.ana.celular = "(19) 99888-7766"
        self.ana.save()
        cofre.guardar(self.caddi, "whatsapp.evolution", {"chave": "K"})
        self.cfg = ConfigWhatsapp.objects.create(empresa=self.caddi, url="https://evo.x.com", instancia="crm-caddi",
                                                 token_webhook=TOKEN, estado="open", numero="551933334444")

    def evento(self, evento, data, token=TOKEN):
        return self.client.post(f"/api/conversas/whatsapp/{token}", json.dumps({"event": evento, "data": data}),
                                content_type="application/json")

    def msg(self, id_, numero="551998887766", texto="Oi, quero orçamento", eu=False, nome="Ana S.", **extra):
        m = {"key": {"remoteJid": f"{numero}@s.whatsapp.net", "fromMe": eu, "id": id_}, "pushName": nome,
             "messageTimestamp": 1767000000, "message": {"conversation": texto}}
        m.update(extra)
        return m


class WebhookTest(WhatsappBase):
    def test_mensagem_do_contato_sem_o_nove(self):
        r = self.evento("messages.upsert", self.msg("A1"))
        self.assertEqual(r.json()["novas"], 1)
        c = Conversa.objects.get(canal="whatsapp")
        self.assertEqual((c.pessoa, c.contato, c.email, c.chave), (self.ana, self.org, "551998887766", "551998887766"))
        self.assertTrue(c.nao_lida)
        self.assertTrue(Atividade.objects.filter(titulo__startswith="WhatsApp de", pessoa=self.ana).exists())
        # repetido e mensagens de grupo não entram; segunda mensagem não repete a linha do tempo
        self.evento("messages.upsert", self.msg("A1"))
        self.evento("messages.upsert", {"key": {"remoteJid": "1203@g.us", "id": "G1"}, "message": {"conversation": "x"}})
        self.evento("messages.upsert", [self.msg("A2", texto="E o prazo?")])
        self.assertEqual(Mensagem.objects.count(), 2)
        self.assertEqual(Atividade.objects.filter(titulo__startswith="WhatsApp de").count(), 1)

    def test_midia_em_base64_vira_anexo(self):
        img = base64.b64encode(b"\x89PNGdados").decode()
        m = self.msg("M1", texto="")
        m["message"] = {"imageMessage": {"caption": "Foto do portão", "mimetype": "image/png"}, "base64": img}
        self.evento("messages.upsert", m)
        msg = Mensagem.objects.get()
        self.assertEqual(msg.texto, "Foto do portão")
        a = Arquivo.objects.get()
        self.assertTrue(a.nome.endswith(".png"))
        self.assertEqual((self.pasta / "conversas" / a.arquivo).read_bytes(), b"\x89PNGdados")

    def test_numero_desconhecido_vira_lead(self):
        self.evento("messages.upsert", self.msg("N1", numero="5511912345678", nome="Bruno Obras"))
        c = Conversa.objects.get()
        self.assertEqual(c.nome, "Bruno Obras")
        self.assertEqual(c.pessoa.celular, "+5511912345678")
        self.assertEqual(c.contato.origem, "WhatsApp")
        self.assertEqual(c.contato.situacao_lead, "novo")
        self.assertIsNone(c.responsavel)  # fica na fila "Sem responsável"
        # mandado pelo celular a quem não está no CRM: não entra
        self.evento("messages.upsert", self.msg("N2", numero="5511900000000", eu=True))
        self.assertEqual(Conversa.objects.count(), 1)

    def test_sem_criar_leads(self):
        self.cfg.criar_leads = False
        self.cfg.save()
        self.evento("messages.upsert", self.msg("N1", numero="5511912345678"))
        c = Conversa.objects.get()
        self.assertIsNone(c.pessoa)
        self.assertFalse(Pessoa.objects.filter(celular="+5511912345678").exists())

    def test_status_e_conexao(self):
        self.evento("messages.upsert", self.msg("S1", eu=True, texto="Enviei pelo celular"))
        m = Mensagem.objects.get()
        self.assertEqual((m.origem, m.direcao, m.situacao), ("celular", "saida", "enviada"))
        self.evento("messages.update", {"keyId": "S1", "status": "READ"})
        self.evento("messages.update", {"keyId": "S1", "status": "DELIVERY_ACK"})  # não volta atrás
        m.refresh_from_db()
        self.assertEqual(m.situacao, "lida")
        self.evento("connection.update", {"state": "close"})
        self.cfg.refresh_from_db()
        self.assertEqual(self.cfg.estado, "close")

    def test_token_errado(self):
        self.assertEqual(self.evento("messages.upsert", self.msg("X"), token="e" * 40).status_code, 404)
        self.assertFalse(Mensagem.objects.exists())


class EnvioWhatsappTest(WhatsappBase):
    def setUp(self):
        super().setUp()
        self.login()

    def test_envia_pela_api_e_eco_nao_duplica(self):
        with mock.patch("conversas.evolution.enviar_texto", return_value="E1") as t, \
                mock.patch("conversas.evolution.enviar_midia", return_value="E2") as md:
            from django.core.files.uploadedfile import SimpleUploadedFile

            r = self.client.post("/admin/conversas/whatsapp", {
                "pessoa": self.ana.id, "numero": "5519998887766", "texto": "Bom dia, Ana!",
                "anexos": [SimpleUploadedFile("orcamento.pdf", b"%PDF", content_type="application/pdf")]})
        c = Conversa.objects.get(canal="whatsapp")
        self.assertRedirects(r, f"/admin/conversas?c={c.id}#fim", fetch_redirect_response=False)
        self.assertEqual(t.call_args.args[1:], ("5519998887766", "Bom dia, Ana!"))
        self.assertEqual(md.call_args.args[2]["nome"], "orcamento.pdf")
        m = Mensagem.objects.get(message_id="E1")
        self.assertEqual((m.situacao, m.autor, m.arquivos.count()), ("enviada", self.eu, 1))
        self.evento("messages.upsert", self.msg("E1", numero="5519998887766", eu=True, texto="Bom dia, Ana!"))
        self.evento("messages.upsert", self.msg("E2", numero="5519998887766", eu=True, texto="", message={
            "documentMessage": {"fileName": "orcamento.pdf"}}))
        self.assertEqual(Mensagem.objects.filter(conversa=c).exclude(texto="").count(), 1)
        self.assertEqual(Mensagem.objects.count(), 2)
        # resposta do cliente cai na mesma conversa (número sem o 9)
        self.evento("messages.upsert", self.msg("R1", texto="Recebi, obrigado"))
        self.assertEqual(Conversa.objects.count(), 1)
        with mock.patch("conversas.evolution.enviar_texto", return_value="E3") as t:
            self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Qualquer dúvida, chame."})
        self.assertEqual(t.call_args.args[1], "551998887766")  # responde no formato que o WhatsApp usou

    def test_desconectado_volta_para_o_link(self):
        self.cfg.estado = "close"
        self.cfg.save()
        r = self.client.post("/admin/conversas/whatsapp", {"pessoa": self.ana.id, "numero": "5519998887766", "texto": "Oi"})
        self.assertTrue(r["Location"].startswith("https://wa.me/5519998887766"))

    def test_erro_da_api_aparece(self):
        from conversas.evolution import ErroWhatsapp

        with mock.patch("conversas.evolution.enviar_texto", side_effect=ErroWhatsapp("Evolution API 500: erro")):
            r = self.client.post("/admin/conversas/whatsapp", {"pessoa": self.ana.id, "numero": "5519998887766",
                                                               "texto": "Oi"})
        self.assertContains(r, "O WhatsApp não enviou")
        self.assertFalse(Mensagem.objects.exists())

    def test_vendedor_ve_fila_sem_responsavel(self):
        self.evento("messages.upsert", self.msg("N1", numero="5511912345678", nome="Bruno Obras"))
        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        r = outro.get("/admin/conversas?ver=fila")
        self.assertContains(r, "Bruno Obras")
        c = Conversa.objects.get()
        outro.post(f"/admin/conversas/{c.id}/acao", {"acao": "assumir"})
        c.refresh_from_db()
        self.assertEqual(c.responsavel, vend)


class ConfigTest(WhatsappBase):
    def setUp(self):
        super().setUp()
        self.login()

    def conectar_qr(self):
        with mock.patch("conversas.evolution.criar_instancia", return_value={}) as cria, \
                mock.patch("conversas.evolution.definir_webhook") as wh, \
                mock.patch("conversas.evolution.conectar", return_value={"base64": "data:image/png;base64,QUJD"}), \
                mock.patch("conversas.evolution.estado", return_value="connecting"):
            r = self.client.post("/admin/conversas/whatsapp/config", {"acao": "conectar_qr"})
        return r, cria, wh

    @override_settings(EVOLUTION_URL="https://evo.plataforma.com", EVOLUTION_APIKEY="CHAVE-PLATAFORMA")
    def test_plataforma_cliente_so_ve_o_qr(self):
        ConfigWhatsapp.objects.all().delete()
        r = self.client.get("/admin/conversas/whatsapp/config")
        self.assertContains(r, "Conectar pelo QR code")
        self.assertNotContains(r, "evo.plataforma.com")
        r, cria, wh = self.conectar_qr()
        self.assertContains(r, 'src="data:image/png;base64,QUJD"')
        self.assertNotContains(r, "CHAVE-PLATAFORMA")
        d = cria.call_args.args[0]
        self.assertEqual((d["url"], d["chave"]), ("https://evo.plataforma.com", "CHAVE-PLATAFORMA"))
        cfg = ConfigWhatsapp.objects.get()
        self.assertTrue(cfg.instancia.startswith("crm-caddi-"))
        self.assertEqual(cfg.url, "")
        self.assertTrue(wh.call_args.args[1].endswith(f"/api/conversas/whatsapp/{cfg.token_webhook}"))
        self.assertEqual(self.client.get("/admin/conversas/whatsapp/estado").json()["estado"], "connecting")

    @override_settings(EVOLUTION_URL="", EVOLUTION_APIKEY="")
    def test_sem_servidor_qr_indisponivel(self):
        ConfigWhatsapp.objects.all().delete()
        r = self.client.get("/admin/conversas/whatsapp/config")
        self.assertContains(r, "Ainda não disponível nesta plataforma")
        self.assertNotContains(r, "Conectar pelo QR code")

    def test_servidor_proprio(self):
        ConfigWhatsapp.objects.all().delete()
        r = self.client.post("/admin/conversas/whatsapp/config", {"acao": "servidor_proprio", "url": "https://evo.x.com/",
                                                                  "chave": "•••••• (manter)"}, follow=True)
        self.assertContains(r, "Servidor salvo")
        self.assertNotContains(r, 'value="K"')
        cfg = ConfigWhatsapp.objects.get()
        self.assertEqual(cfg.url, "https://evo.x.com")
        _, cria, _ = self.conectar_qr()
        self.assertEqual(cria.call_args.args[0]["chave"], "K")

    def test_vendedor_nao_configura(self):
        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        r = outro.get("/admin/conversas/whatsapp/config")
        self.assertEqual(r.status_code, 302)


class ChaveTest(WhatsappBase):
    def test_chave_iguala_com_e_sem_nove(self):
        self.assertEqual(wa.chave("5519998887766"), wa.chave("551998887766"))
        self.assertEqual(wa.contato_do_numero(self.caddi, "551998887766"), (self.org, self.ana))
        self.assertEqual(wa.contato_do_numero(self.caddi, "5521998887766"), (None, None))
        Contato.objects.filter(pk=self.org.pk).update(telefone="(19) 3333-4444")
