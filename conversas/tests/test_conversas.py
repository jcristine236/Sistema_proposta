"""Conversas: e-mail avulso pelo CRM, respostas na mesma conversa, caixa sincronizada do Outlook e telas."""

from datetime import timedelta
from unittest import mock

from cryptography.fernet import Fernet
from django.core import mail
from django.test import override_settings
from django.utils import timezone

from agenda.models import Tarefa
from contatos.models import Atividade
from conversas import correio
from conversas.models import Conversa, Mensagem
from fila.models import Trabalho
from marketing import caixa_entrada as cx
from marketing.models import Assinatura, CaixaEnvio, Envio, EstadoEnvio, Supressao
from marketing.tests.test_marketing import Comum
from nucleo.models import Usuario
from painel.tests.test_login import SENHA

CHAVE = Fernet.generate_key().decode()


@override_settings(CHAVE_COFRE=CHAVE)
class Base(Comum):
    def setUp(self):
        super().setUp()
        self.eu = Usuario.objects.get(email="admin@propostas.local")
        Assinatura.objects.create(empresa=self.caddi, usuario=self.eu, texto="Ana Admin\n**CADDI**")

    def enviar(self, **kw):
        dados = {"para": "ana@acme.com", "nome": "Ana Souza", "assunto": "Proposta de câmeras",
                 "texto": "Oi {{contato.primeiro_nome}}, segue a ideia.", "pessoa": self.ana, "contato": self.org}
        dados.update(kw)
        return correio.enviar(self.caddi, self.eu, **dados)

    def resposta(self, m, texto="Pode ligar amanhã.\n\nEm 10/12 Ana Admin escreveu:\n> segue a ideia", **kw):
        dados = {"chave": f"imap:<r{Mensagem.objects.count()}@acme.com>", "caixa": m.conversa.caixa,
                 "de": "ana@acme.com", "nome_de": "Ana Souza", "assunto": f"RE: {m.assunto}", "texto": texto,
                 "cabecalhos": {"in-reply-to": m.message_id, "message-id": f"<r{Mensagem.objects.count()}@acme.com>"},
                 "para": [m.conversa.caixa]}
        dados.update(kw)
        return cx.Recebida(**dados)


class EnvioTest(Base):
    def test_envia_registra_conversa_e_linha_do_tempo(self):
        m = self.enviar()
        self.assertEqual(len(mail.outbox), 1)
        e = mail.outbox[0]
        self.assertEqual(e.to, ["Ana Souza <ana@acme.com>"])
        self.assertIn("Oi Ana, segue a ideia.", e.body)
        self.assertIn("Ana Admin", e.body)  # assinatura
        self.assertNotIn("List-Unsubscribe", e.extra_headers)  # e-mail pessoal, não marketing
        envio = Envio.objects.get()
        self.assertTrue(envio.avulso)
        self.assertEqual(envio.estado, EstadoEnvio.ENVIADO)
        self.assertEqual(envio.message_id, e.extra_headers["Message-ID"])
        c = m.conversa
        self.assertEqual((c.email, c.assunto, c.responsavel, c.pessoa), ("ana@acme.com", "Proposta de câmeras", self.eu, self.ana))
        self.assertFalse(c.nao_lida)
        a = Atividade.objects.get(titulo="E-mail enviado: Proposta de câmeras")
        self.assertEqual((a.pessoa, a.contato, a.link), (self.ana, self.org, f"/admin/conversas?c={c.id}"))
        self.assertTrue(CaixaEnvio.objects.filter(email=c.caixa).exists())

    def test_resposta_do_cliente_entra_na_conversa_sem_tarefa(self):
        m = self.enviar()
        self.assertEqual(cx.processar(self.caddi, self.resposta(m)), "resposta")
        c = Conversa.objects.get()
        self.assertTrue(c.nao_lida)
        self.assertEqual(c.ultima_direcao, "entrada")
        self.assertEqual(c.previa, "Pode ligar amanhã.")
        entrada = c.mensagens.get(direcao="entrada")
        self.assertIn("escreveu:", entrada.texto)  # guarda inteira; a tela mostra só o novo
        self.assertFalse(Tarefa.objects.filter(titulo__startswith="Responder").exists())
        self.assertTrue(Atividade.objects.filter(titulo__startswith="Respondeu o e-mail").exists())
        # processar de novo não duplica
        self.assertIsNone(cx.processar(self.caddi, self.resposta(m, chave=entrada.chave)))
        self.assertEqual(c.mensagens.count(), 2)

    def test_responder_pelo_crm_sai_na_mesma_conversa(self):
        m = self.enviar()
        r = self.resposta(m)
        cx.processar(self.caddi, r)
        c = Conversa.objects.get()
        correio.enviar(self.caddi, self.eu, para=c.email, texto="Combinado, ligo às 10h.", conversa=c)
        e = mail.outbox[-1]
        self.assertEqual(e.subject, "RE: Proposta de câmeras")
        self.assertEqual(e.extra_headers["In-Reply-To"], r.message_id)
        self.assertIn(m.message_id, e.extra_headers["References"])
        self.assertEqual(Conversa.objects.count(), 1)
        self.assertEqual(c.mensagens.count(), 3)

    def test_email_devolvido_bloqueia_e_descadastro_nao(self):
        Supressao.objects.create(empresa=self.caddi, email="ana@acme.com", motivo="devolucao")
        with self.assertRaisesMessage(correio.ErroEnvio, "inexistente"):
            self.enviar()
        Supressao.objects.filter(email="ana@acme.com").update(motivo="descadastro")
        self.enviar()
        self.assertEqual(len(mail.outbox), 1)

    def test_sem_configuracao_avisa(self):
        self.config.delete()
        with self.assertRaisesMessage(correio.ErroEnvio, "não está configurado"):
            self.enviar()

    def test_microsoft365_responde_pela_mensagem_recebida(self):
        from integracoes import cofre

        cofre.guardar(self.caddi, "microsoft365", {"tenant": "T", "client_id": "C", "client_secret": "S"})
        self.config.provedor, self.config.canal_cadencias = "smtp", "microsoft365"
        self.config.save()
        chamadas = []

        def enviar(empresa, caixa, assunto, html, para, nome="", responder_a=None, anexos=None):
            chamadas.append((caixa, responder_a))
            n = len(chamadas)
            return {"id": f"G{n}", "internetMessageId": f"<m{n}@caddi>", "conversationId": "CONV1"}

        with mock.patch("integracoes.microsoft.enviar", side_effect=enviar):
            m = self.enviar()
            self.assertEqual(m.conversa.chave, "CONV1")
            d = {"chave": "ms:<r1@acme>", "caixa": m.conversa.caixa, "de": "ana@acme.com", "assunto": "RE: x",
                 "texto": "Ok", "conversa_id": "CONV1", "graph_id": "GR1", "message_id": "<r1@acme>", "ids_citados": []}
            self.assertIsNotNone(correio.registrar_recebida(self.caddi, d, envio_id=m.envio_id))
            correio.enviar(self.caddi, self.eu, para="ana@acme.com", texto="Fechado", conversa=m.conversa)
        self.assertEqual(chamadas, [("admin@propostas.local", None), ("admin@propostas.local", "GR1")])

    def test_falha_do_servidor_vira_mensagem(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("timeout")):
            with self.assertRaisesMessage(correio.ErroEnvio, "recusou"):
                self.enviar()
        self.assertEqual(Envio.objects.get().estado, EstadoEnvio.FALHOU)
        self.assertFalse(Conversa.objects.exists())


class CaixaSincronizadaTest(Base):
    def msg(self, **kw):
        d = {"chave": "imap:<x1@acme>", "caixa": "admin@propostas.local", "de": "ana@acme.com", "nome_de": "Ana",
             "assunto": "Dúvida", "texto": "Vocês atendem Campinas?", "message_id": "<x1@acme>", "ids_citados": []}
        d.update(kw)
        return d

    def test_contato_escrevendo_para_caixa_sincronizada(self):
        self.assertIsNone(correio.registrar_recebida(self.caddi, self.msg()))  # caixa não sincronizada
        CaixaEnvio.objects.create(empresa=self.caddi, email="admin@propostas.local", sincronizar=True)
        m = correio.registrar_recebida(self.caddi, self.msg())
        self.assertEqual((m.conversa.pessoa, m.conversa.responsavel), (self.ana, self.eu))
        self.assertTrue(Atividade.objects.filter(titulo="E-mail recebido: Dúvida", pessoa=self.ana).exists())
        # quem não é contato não entra
        self.assertIsNone(correio.registrar_recebida(self.caddi, self.msg(chave="k2", de="fornecedor@y.com",
                                                                         message_id="<x2@y>")))

    def test_resposta_a_cadencia_mostra_o_email_original(self):
        envio = Envio.objects.create(empresa=self.caddi, pessoa=self.ana, contato=self.org, email="ana@acme.com",
                                     assunto="Oi Ana", blocos=[{"tipo": "texto", "texto": "Conhece a CADDI?"}],
                                     remetente=self.eu, token="t1", estado=EstadoEnvio.ENVIADO,
                                     enviado_em=timezone.now() - timedelta(days=1), message_id="<c1@caddi>",
                                     caixa="admin@propostas.local")
        correio.registrar_recebida(self.caddi, self.msg(ids_citados=["<c1@caddi>"]), envio_id=envio.id)
        c = Conversa.objects.get()
        origens = list(c.mensagens.values_list("origem", "direcao"))
        self.assertEqual(origens, [("cadencia", "saida"), ("recebida", "entrada")])
        self.assertIn("Conhece a CADDI?", c.mensagens.first().texto)

    def test_enviado_pelo_outlook_para_contato(self):
        c = CaixaEnvio.objects.create(empresa=self.caddi, email="admin@propostas.local", sincronizar=True)
        enviadas = [
            {"id": "S1", "internetMessageId": "<s1@caddi>", "conversationId": "CV9", "subject": "Orçamento",
             "from": {"emailAddress": {"address": "admin@propostas.local"}},
             "toRecipients": [{"emailAddress": {"address": "Ana@Acme.com"}}], "sentDateTime": "2026-12-20T10:00:00Z",
             "body": {"contentType": "html", "content": "<p>Segue o orçamento.</p>"}, "hasAttachments": True},
            {"id": "S2", "internetMessageId": "<s2@caddi>", "conversationId": "CV8", "subject": "Pessoal",
             "toRecipients": [{"emailAddress": {"address": "amigo@gmail.com"}}], "sentDateTime": "2026-12-20T11:00:00Z",
             "body": {"contentType": "text", "content": "oi"}},
        ]
        with mock.patch("integracoes.microsoft.enviadas", return_value=enviadas):
            self.assertEqual(correio.ler_enviados(self.caddi, c), 1)
            self.assertEqual(correio.ler_enviados(self.caddi, c), 0)  # não duplica
        m = Mensagem.objects.get()
        self.assertEqual((m.origem, m.direcao, m.texto, m.anexos, m.autor), ("outlook", "saida", "Segue o orçamento.", True, self.eu))
        self.assertTrue(Atividade.objects.filter(titulo="E-mail enviado pelo Outlook: Orçamento").exists())
        c.refresh_from_db()
        self.assertIsNotNone(c.ultima_leitura_enviados_em)

    def test_enviado_pelo_crm_nao_duplica_ao_ler_itens_enviados(self):
        m = self.enviar()
        r = cx.Recebida(chave=f"ms:{m.message_id}", caixa=m.conversa.caixa, de=m.conversa.caixa, assunto=m.assunto,
                        cabecalhos={"message-id": m.message_id}, para=["ana@acme.com"], texto="x")
        self.assertIsNone(correio.registrar_enviada(self.caddi, r))
        self.assertEqual(Mensagem.objects.count(), 1)


class TelasTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_escrever_pelo_perfil_e_ver_na_caixa(self):
        r = self.client.get(f"/admin/contatos/empresas/{self.org.id}")
        self.assertContains(r, f"/admin/conversas/novo?contato={self.org.id}")
        r = self.client.get(f"/admin/conversas/novo?contato={self.org.id}")
        self.assertContains(r, "ana@acme.com")
        self.assertContains(r, "geral@acme.com")
        r = self.client.post("/admin/conversas/novo", {"contato": self.org.id, "para": "ana@acme.com",
                                                       "assunto": "Visita", "texto": "Posso passar aí?", "rastrear": "1"})
        c = Conversa.objects.get()
        self.assertRedirects(r, f"/admin/conversas?c={c.id}&ok=1#fim", fetch_redirect_response=False)
        self.assertEqual(c.pessoa, self.ana)
        r = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertContains(r, "Posso passar aí?")
        self.assertContains(r, "Enviado pelo CRM")
        r = self.client.get(f"/admin/contatos/pessoas/{self.ana.id}")
        self.assertContains(r, 'id="conversas"')
        self.assertContains(r, "Visita")

    def test_destinatario_fora_dos_contatos_recusado(self):
        r = self.client.post("/admin/conversas/novo", {"para": "estranho@z.com", "assunto": "a", "texto": "b"})
        self.assertContains(r, "Só dá para escrever para quem está nos contatos")
        self.assertEqual(len(mail.outbox), 0)

    def test_abrir_marca_lida_e_responder(self):
        m = self.enviar()
        cx.processar(self.caddi, self.resposta(m))
        c = Conversa.objects.get()
        r = self.client.get("/admin/conversas?ver=nao_lidas")
        self.assertContains(r, "1 não lida")
        r = self.client.get(f"/admin/conversas?c={c.id}")
        self.assertContains(r, "Pode ligar amanhã.")
        self.assertContains(r, "Ver mensagem completa")
        c.refresh_from_db()
        self.assertFalse(c.nao_lida)
        r = self.client.post(f"/admin/conversas/{c.id}/responder", {"texto": "Ligo sim!"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(mail.outbox[-1].subject, "RE: Proposta de câmeras")
        self.client.post(f"/admin/conversas/{c.id}/acao", {"acao": "arquivar"})
        c.refresh_from_db()
        self.assertTrue(c.arquivada)
        r = self.client.get("/admin/conversas?ver=todas")
        self.assertNotContains(r, "Proposta de câmeras")

    def test_erro_ao_responder_mantem_o_texto(self):
        m = self.enviar()
        Supressao.objects.create(empresa=self.caddi, email="ana@acme.com", motivo="reclamacao")
        r = self.client.post(f"/admin/conversas/{m.conversa_id}/responder", {"texto": "Rascunho importante"}, follow=True)
        self.assertContains(r, "marcou nossas mensagens como spam")
        self.assertContains(r, "Rascunho importante")

    def test_vendedor_so_ve_as_suas(self):
        m = self.enviar()
        vend = self.vendedor()
        outro = self.client_class()
        self.login(outro, email=vend.email, senha=SENHA)
        self.assertEqual(outro.get(f"/admin/conversas?c={m.conversa_id}").status_code, 404)
        r = outro.get("/admin/conversas?ver=todas")
        self.assertNotContains(r, "Proposta de câmeras")
        Conversa.objects.update(responsavel=vend)
        self.assertContains(outro.get(f"/admin/conversas?c={m.conversa_id}"), "Proposta de câmeras")

    def test_ligar_sincronizacao_importa_historico(self):
        r = self.client.get("/admin/conversas/caixa")
        self.assertContains(r, "funciona com o <b>Microsoft 365</b>")
        from integracoes import cofre

        cofre.guardar(self.caddi, "microsoft365", {"tenant": "T", "client_id": "C", "client_secret": "S"})
        self.config.provedor, self.config.canal_cadencias = "smtp", "microsoft365"
        self.config.save()
        r = self.client.post("/admin/conversas/caixa", {"acao": "ligar"})
        self.assertContains(r, "Sincronização ligada")
        c = CaixaEnvio.objects.get(email="admin@propostas.local")
        self.assertTrue(c.sincronizar)
        self.assertTrue(Trabalho.objects.filter(nome="conversas.importar_historico").exists())
        recebida = {"id": "I1", "internetMessageId": "<i1@acme>", "conversationId": "CV1", "subject": "Dúvida",
                    "from": {"emailAddress": {"address": "ana@acme.com", "name": "Ana"}},
                    "receivedDateTime": "2026-12-20T10:00:00Z", "body": {"contentType": "text", "content": "Oi!"}}
        with mock.patch("integracoes.microsoft.recebidas", return_value=[recebida]), \
                mock.patch("integracoes.microsoft.enviadas", return_value=[]):
            self.assertEqual(correio.importar_historico(self.caddi, c), 1)
        self.client.post("/admin/conversas/caixa", {"acao": "desligar"})
        c.refresh_from_db()
        self.assertFalse(c.sincronizar)

    def test_botao_no_negocio(self):
        from comercial.models import Negocio
        from comercial.servicos import garantir_inicio

        f = garantir_inicio(self.caddi)[0]
        n = Negocio.objects.create(empresa=self.caddi, funil=f, etapa=f.etapas.first(), titulo="Câmeras ACME",
                                   contato=self.org, pessoa=self.ana, responsavel=self.eu)
        r = self.client.get(f"/admin/comercial/negocios/{n.id}")
        self.assertContains(r, f"/admin/conversas/novo?pessoa={self.ana.id}")


class CanaisTest(Base):
    def setUp(self):
        super().setUp()
        self.login()
        from conversas.models import Conversa

        agora = timezone.now()
        Conversa.objects.create(empresa=self.caddi, canal="whatsapp", caixa="wa", chave="wa:1", nome="Zé do Zap",
                                email="5511999990000", ultima_em=agora, nao_lida=True, ultima_direcao="entrada")
        Conversa.objects.create(empresa=self.caddi, canal="email", caixa="x", chave="e:1", nome="Maria Mail",
                                email="m@x.com", ultima_em=agora)

    def test_abas_filtram_por_canal(self):
        r = self.client.get("/admin/conversas?ver=todas&canal=whatsapp")
        self.assertContains(r, "Zé do Zap")
        self.assertNotContains(r, "Maria Mail")
        self.assertContains(r, 'aria-selected="true"')
        r = self.client.get("/admin/conversas?ver=todas")
        self.assertContains(r, "Zé do Zap")
        self.assertContains(r, "Maria Mail")
        r = self.client.get("/admin/conversas?ver=todas&canal=xyz")
        self.assertContains(r, "Maria Mail")

    def test_pagina_de_canais(self):
        r = self.client.get("/admin/conversas/canais")
        self.assertEqual(r.status_code, 200)
        for nome in ("WhatsApp", "Instagram Direct", "Facebook Messenger", "Telegram", "E-mail", "@BotFather"):
            self.assertContains(r, nome)
        self.assertContains(r, "/admin/conversas/whatsapp/config")
