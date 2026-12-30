"""Calendários (link iCal do CRM, leitura do calendário do usuário, Outlook) e caixa de e-mail própria."""

from datetime import timedelta
from datetime import timezone as dt_timezone
from unittest import mock

from cryptography.fernet import Fernet
from django.core import mail
from django.core.mail import get_connection
from django.test import override_settings
from django.utils import timezone

from agenda import calendario as cal_mod
from agenda.models import Calendario, Compromisso, EventoExterno, Tarefa
from conversas import correio
from fila.models import Trabalho
from integracoes import cofre, contas
from integracoes.models import ContaEmail
from marketing.tests.test_marketing import Comum
from nucleo.models import Usuario
from nucleo.rede import Bloqueado, baixar

CHAVE = Fernet.generate_key().decode()

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Teste//PT
BEGIN:VEVENT
UID:reuniao-semanal@google.com
SUMMARY:Reuni\xc3\xa3o de equipe
DTSTART:%(ini)s
DTEND:%(fim)s
RRULE:FREQ=WEEKLY;COUNT=4
END:VEVENT
BEGIN:VEVENT
UID:livre@google.com
SUMMARY:Lembrete livre
TRANSP:TRANSPARENT
DTSTART:%(ini)s
DTEND:%(fim)s
END:VEVENT
BEGIN:VEVENT
UID:compromisso-abc@crm
SUMMARY:Volta do proprio CRM
DTSTART:%(ini)s
DTEND:%(fim)s
END:VEVENT
END:VCALENDAR
"""


@override_settings(CHAVE_COFRE=CHAVE)
class CalendarioTest(Comum):
    def setUp(self):
        super().setUp()
        self.eu = Usuario.objects.get(email="admin@propostas.local")

    def test_pagina_cria_link_e_feed_publico(self):
        self.login()
        r = self.client.get("/admin/minha-agenda")
        self.assertContains(r, "Levar o CRM para o seu calendário")
        self.assertContains(r, "Gmail / Google Workspace")
        cal = Calendario.objects.get(empresa=self.caddi, usuario=self.eu)
        self.assertContains(r, f"/cal/{cal.token}.ics")
        inicio = timezone.now() + timedelta(days=1)
        Compromisso.objects.create(empresa=self.caddi, titulo="Visita ACME", inicio=inicio, responsavel=self.eu,
                                   local="Campinas")
        Compromisso.objects.create(empresa=self.caddi, titulo="Cancelada", inicio=inicio, responsavel=self.eu,
                                   cancelado=True)
        Tarefa.objects.create(empresa=self.caddi, titulo="Ligar para Ana", prazo=inicio, responsavel=self.eu)
        self.client = self.client_class()
        r = self.client.get(f"/cal/{cal.token}.ics")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "text/calendar; charset=utf-8")
        corpo = r.content.decode()
        self.assertIn("SUMMARY:Visita ACME", corpo)
        self.assertIn("LOCATION:Campinas", corpo)
        self.assertIn("Ligar para Ana", corpo)
        self.assertNotIn("Cancelada", corpo)
        self.assertEqual(self.client.get("/cal/token-errado.ics").status_code, 404)

    def test_novo_link_invalida_o_antigo(self):
        self.login()
        self.client.get("/admin/minha-agenda")
        antigo = Calendario.objects.get(usuario=self.eu).token
        self.client.post("/admin/minha-agenda", {"acao": "novo_link"})
        novo = Calendario.objects.get(usuario=self.eu).token
        self.assertNotEqual(antigo, novo)
        self.assertEqual(self.client.get(f"/cal/{antigo}.ics").status_code, 404)
        self.assertEqual(self.client.get(f"/cal/{novo}.ics").status_code, 200)

    def test_feed_some_com_cliente_suspenso(self):
        from nucleo.models import ClientePlataforma

        cal = cal_mod.do_usuario(self.caddi, self.eu, criar=True)
        self.caddi.cliente = ClientePlataforma.objects.create(nome="X", situacao="suspenso")
        self.caddi.save()
        self.assertEqual(self.client.get(f"/cal/{cal.token}.ics").status_code, 404)

    def test_importa_calendario_com_recorrencia(self):
        cal = cal_mod.do_usuario(self.caddi, self.eu, criar=True)
        ini = (timezone.now() + timedelta(days=1)).astimezone(dt_timezone.utc).replace(hour=13, minute=0, second=0)
        dados = ICS % {b"ini": ini.strftime("%Y%m%dT%H%M%SZ").encode(),
                       b"fim": (ini + timedelta(hours=1)).strftime("%Y%m%dT%H%M%SZ").encode()}
        with mock.patch("nucleo.rede.baixar", return_value=dados) as b:
            n = cal_mod.importar(cal, "webcal://calendar.google.com/x/basic.ics")
        self.assertEqual(b.call_args[0][0], "https://calendar.google.com/x/basic.ics")
        self.assertEqual(n, 4)  # 4 semanas; o livre e o do próprio CRM ficam de fora
        self.assertEqual(EventoExterno.objects.filter(usuario=self.eu).count(), 4)
        self.assertEqual(EventoExterno.objects.first().titulo, "Reunião de equipe")
        # lendo de novo não duplica
        with mock.patch("nucleo.rede.baixar", return_value=dados):
            cal_mod.importar(cal, "https://calendar.google.com/x/basic.ics")
        self.assertEqual(EventoExterno.objects.filter(usuario=self.eu).count(), 4)

    def test_salvar_endereco_guarda_no_cofre_e_agenda_leitura(self):
        self.login()
        r = self.client.post("/admin/minha-agenda", {"acao": "calendario", "provedor": "apple",
                                                     "url": "http://inseguro.com/a.ics"})
        self.assertFalse(Calendario.objects.get(usuario=self.eu).importar)
        self.client.post("/admin/minha-agenda", {"acao": "calendario", "provedor": "apple",
                                                 "url": "webcal://p01-caldav.icloud.com/published/2/abc"})
        cal = Calendario.objects.get(usuario=self.eu)
        self.assertTrue(cal.importar)
        self.assertEqual(cal.provedor, "apple")
        self.assertEqual(cofre.ler(self.caddi, cal.chave_cofre)["url"], "https://p01-caldav.icloud.com/published/2/abc")
        self.assertTrue(Trabalho.objects.filter(nome="agenda.ler_calendario").exists())
        r = self.client.get("/admin/minha-agenda")
        self.assertNotContains(r, "p01-caldav")  # o endereço secreto não volta para a tela
        self.client.post("/admin/minha-agenda", {"acao": "calendario", "provedor": "apple", "parar_importar": "1"})
        self.assertFalse(Calendario.objects.get(usuario=self.eu).importar)
        self.assertIsNone(cofre.ler(self.caddi, cal.chave_cofre))

    def test_busca_so_na_internet_publica(self):
        for url in ("http://127.0.0.1/x.ics", "https://localhost/x.ics", "http://169.254.169.254/latest/",
                    "https://10.0.0.5/a.ics", "ftp://exemplo.com/a.ics", "https://exemplo.com:8443/a.ics"):
            with self.assertRaises(Bloqueado, msg=url):
                baixar(url)

    def test_meu_dia_mostra_horarios_ocupados(self):
        cal = cal_mod.do_usuario(self.caddi, self.eu, criar=True)
        agora = timezone.localtime()
        ini = agora.replace(hour=15, minute=0, second=0, microsecond=0)
        EventoExterno.objects.create(empresa=self.caddi, usuario=self.eu, calendario=cal, uid="a", titulo="Dentista",
                                     inicio=ini, fim=ini + timedelta(hours=1))
        self.login()
        self.assertContains(self.client.get("/admin/meu-dia"), "Dentista")

    def test_outlook_recebe_compromisso_quando_ligado(self):
        cal = cal_mod.do_usuario(self.caddi, self.eu, criar=True)
        cal.enviar_m365 = True
        cal.save()
        self.login()
        with mock.patch("integracoes.microsoft.configurado", return_value=True):
            self.client.post("/admin/agenda/compromissos", {"titulo": "Demo", "data": "2030-01-10", "hora": "10:00",
                                                            "voltar": "/admin/meu-dia"})
        c = Compromisso.objects.get(titulo="Demo")
        t = Trabalho.objects.get(nome="agenda.outlook")
        with mock.patch("integracoes.microsoft.chamar", return_value={"id": "AAMk1"}) as ch:
            from agenda.tarefas import enviar_outlook

            enviar_outlook(t, compromisso_id=c.pk)
        _, metodo, caminho, corpo = ch.call_args[0]
        self.assertEqual(metodo, "POST")
        self.assertIn("/users/admin%40propostas.local/events", caminho)
        self.assertEqual(corpo["subject"], "Demo")
        c.refresh_from_db()
        self.assertEqual(c.externo_id, "AAMk1")
        c.cancelado = True
        c.save()
        with mock.patch("integracoes.microsoft.chamar") as ch:
            enviar_outlook(t, compromisso_id=c.pk)
        self.assertEqual(ch.call_args[0][1], "DELETE")


@override_settings(CHAVE_COFRE=CHAVE)
class ContaEmailTest(Comum):
    def setUp(self):
        super().setUp()
        self.eu = Usuario.objects.get(email="admin@propostas.local")

    def test_servidores_prontos(self):
        self.assertEqual(contas.servidores("gmail", "a@b.com")["smtp_host"], "smtp.gmail.com")
        self.assertEqual(contas.servidores("hostgator", "ana@caddi.com.br")["imap_host"], "mail.caddi.com.br")
        self.assertEqual(contas.servidores("locaweb", "x@y.com")["smtp_porta"], 465)
        self.assertEqual(contas.servidores("inexistente", "x@y.com")["nome"], "Outro servidor (IMAP/SMTP)")

    def test_ligar_caixa_testa_antes_de_salvar(self):
        self.login()
        with mock.patch("integracoes.contas.testar", return_value="Envio (SMTP): usuário ou senha recusados.") as t:
            self.client.post("/admin/minha-agenda", {"acao": "email", "provedor": "gmail", "email": "eu@gmail.com",
                                                     "senha": "errada"})
        self.assertEqual(t.call_args.kwargs["senha_digitada"], "errada")
        self.assertFalse(ContaEmail.objects.exists())
        with mock.patch("integracoes.contas.testar", return_value=""):
            self.client.post("/admin/minha-agenda", {"acao": "email", "provedor": "gmail", "email": "Eu@Gmail.com",
                                                     "senha": "abcd efgh ijkl mnop", "ler_respostas": "1"})
        conta = ContaEmail.objects.get(usuario=self.eu)
        self.assertEqual((conta.email, conta.smtp_host, conta.imap_host), ("eu@gmail.com", "smtp.gmail.com", "imap.gmail.com"))
        self.assertEqual(contas.senha(conta), "abcd efgh ijkl mnop")
        r = self.client.get("/admin/minha-agenda")
        self.assertNotContains(r, "abcd efgh")
        # portas e servidores fora do esperado são recusados
        with mock.patch("integracoes.contas.testar", return_value=""):
            self.client.post("/admin/minha-agenda", {"acao": "email", "provedor": "outro", "email": "eu@gmail.com",
                                                     "smtp_host": "smtp.x.com", "smtp_porta": "25"})
        self.assertEqual(ContaEmail.objects.get(usuario=self.eu).smtp_porta, 587)
        self.client.post("/admin/minha-agenda", {"acao": "remover_email"})
        self.assertFalse(ContaEmail.objects.exists())
        self.assertIsNone(cofre.ler(self.caddi, conta.chave_cofre))

    def _ligar(self):
        conta = ContaEmail.objects.create(empresa=self.caddi, usuario=self.eu, provedor="hostgator",
                                          email="ana@caddi.com.br", login="ana@caddi.com.br",
                                          smtp_host="mail.caddi.com.br", smtp_porta=465, imap_host="mail.caddi.com.br")
        cofre.guardar(self.caddi, conta.chave_cofre, {"senha": "s"})
        self.config.provedor = "smtp"
        self.config.save()
        return conta

    def test_conversas_sai_pela_caixa_do_usuario(self):
        self._ligar()
        loc = get_connection("django.core.mail.backends.locmem.EmailBackend")
        with mock.patch("integracoes.contas.conexao", return_value=loc) as cx:
            m = correio.enviar(self.caddi, self.eu, para="ana@acme.com", nome="Ana", assunto="Oi", texto="Tudo bem?",
                               pessoa=self.ana, contato=self.org)
        self.assertEqual(cx.call_args[0][0].email, "ana@caddi.com.br")
        self.assertIn("<ana@caddi.com.br>", mail.outbox[-1].from_email)
        self.assertEqual(m.conversa.caixa, "ana@caddi.com.br")
        # e a resposta que chega nessa caixa entra em Conversas
        self.assertTrue(correio.caixa_aceita(self.caddi, "ana@caddi.com.br"))

    def test_leitura_agendada_para_caixa_propria(self):
        conta = self._ligar()
        from marketing.tarefas import ler_caixas

        ler_caixas(None)
        t = Trabalho.objects.get(nome="marketing.ler_conta")
        self.assertEqual(t.args, {"conta_id": conta.id})
