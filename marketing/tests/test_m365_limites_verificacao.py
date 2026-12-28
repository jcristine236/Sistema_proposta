"""Passo a passo do Microsoft 365 com validação, limites pelo provedor e verificação prévia dos e-mails."""

import base64
import json
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from integracoes import cofre
from integracoes.microsoft import ErroMicrosoft
from marketing import dominio, ritmo, verificacao
from marketing import envio as sv
from marketing.models import (CaixaEnvio, Envio, EstadoEnvio, EstadoInscricao, Inscricao, Supressao,
                              VerificacaoEmail)
from marketing.tests.test_entregabilidade import CHAVE, Base


def jwt(roles):
    corpo = base64.urlsafe_b64encode(json.dumps({"roles": roles}).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


@override_settings(CHAVE_COFRE=CHAVE)
class AssistenteM365Test(Base):
    URL = "/admin/marketing/envio/microsoft365"

    def setUp(self):
        super().setUp()
        self.login()
        cache.clear()
        self.dns = mock.patch.object(dominio, "verificar", return_value=[dominio.Item("DKIM (Microsoft 365)", "ok", "ok")])
        self.dns.start()
        self.addCleanup(self.dns.stop)

    def salvar(self):
        return self.client.post(self.URL, {"acao": "salvar", "tenant": "TEN", "client_id": "APP", "client_secret": "SEG",
                                           "segredo_expira": (timezone.localdate() + timedelta(days=300)).isoformat()})

    def test_pagina_mostra_passos_e_comandos_com_os_vendedores(self):
        self.salvar()
        r = self.client.get(self.URL)
        self.assertContains(r, "Registrar o aplicativo")
        self.assertContains(r, "Conceder consentimento do administrador")
        self.assertContains(r, "New-ApplicationAccessPolicy -AppId APP")
        self.assertNotContains(r, "SEG")
        self.assertEqual(cofre.ler(self.caddi, "microsoft365"), {"tenant": "TEN", "client_id": "APP", "client_secret": "SEG"})

    def test_validacao_completa_teste_de_envio_e_ativacao(self):
        self.salvar()
        enviados = []

        def testar(empresa, caixa):
            if caixa.startswith("financeiro@"):
                raise ErroMicrosoft("Microsoft 403: Access is denied", 403)
            return "Caixa de Entrada"

        with mock.patch("integracoes.microsoft.token", return_value=jwt(["Mail.ReadWrite", "Mail.Send"])), \
                mock.patch("integracoes.microsoft.testar", side_effect=testar), \
                mock.patch("integracoes.microsoft.enviar", side_effect=lambda *a, **k: enviados.append(a) or {}):
            self.client.post(self.URL, {"acao": "validar", "fora_do_grupo": "financeiro@caddi.com.br"})
            self.config.refresh_from_db()
            sit = {i["chave"]: i["situacao"] for i in self.config.ms_validacao["itens"]}
            self.assertEqual(sit, {"credenciais": "ok", "caixas": "ok", "permissoes": "ok", "restricao": "ok",
                                   "segredo": "ok", "dns": "ok"})
            # ainda não dá para ativar: falta o e-mail de teste chegar
            r = self.client.post(self.URL, {"acao": "ativar"})
            self.assertContains(r, "Conclua a validação")
            self.client.post(self.URL, {"acao": "teste"})
        self.assertEqual(enviados[0][1], self.eu.email)  # da própria caixa
        self.config.refresh_from_db()
        codigo = self.config.ms_validacao["teste"]["codigo"]
        msg = {"subject": f"Teste do CRM {codigo}", "internetMessageHeaders": [
            {"name": "Authentication-Results", "value": "spf=pass; dkim=pass; dmarc=pass"}]}
        with mock.patch("integracoes.microsoft.recebidas", return_value=[]):
            self.assertFalse(self.client.post(self.URL + "/chegada").json()["chegou"])
        with mock.patch("integracoes.microsoft.recebidas", return_value=[msg]):
            j = self.client.post(self.URL + "/chegada").json()
        self.assertTrue(j["chegou"])
        self.assertIn("dkim=pass", j["autenticacao"])
        self.client.post(self.URL, {"acao": "ativar"})
        self.config.refresh_from_db()
        self.assertEqual(self.config.canal_cadencias, "microsoft365")
        self.assertContains(self.client.get("/admin/marketing/envio"), "Microsoft 365 validado")

    def test_erros_explicados(self):
        self.salvar()
        with mock.patch("integracoes.microsoft.token",
                        side_effect=ErroMicrosoft("Microsoft 401: AADSTS7000215: Invalid client secret provided.", 401)):
            self.client.post(self.URL, {"acao": "validar"})
        self.config.refresh_from_db()
        item = self.config.ms_validacao["itens"][0]
        self.assertEqual(item["situacao"], "erro")
        self.assertIn("Valor", item["detalhe"])
        # sem consentimento: token sem papéis e caixas negadas
        with mock.patch("integracoes.microsoft.token", return_value=jwt([])), \
                mock.patch("integracoes.microsoft.testar", side_effect=ErroMicrosoft("Microsoft 403: ErrorAccessDenied", 403)):
            self.client.post(self.URL, {"acao": "validar"})
        self.config.refresh_from_db()
        sit = {i["chave"]: i for i in self.config.ms_validacao["itens"]}
        self.assertEqual(sit["permissoes"]["situacao"], "erro")
        self.assertIn("Conceder consentimento", sit["permissoes"]["corrigir"])
        self.assertEqual(sit["caixas"]["situacao"], "erro")
        self.assertEqual(sit["restricao"]["situacao"], "aviso")  # não testada

    def test_permissao_alem_do_necessario_e_segredo_vencendo(self):
        self.client.post(self.URL, {"acao": "salvar", "tenant": "T", "client_id": "A", "client_secret": "S",
                                    "segredo_expira": (timezone.localdate() + timedelta(days=10)).isoformat()})
        with mock.patch("integracoes.microsoft.token", return_value=jwt(["Mail.Send", "Mail.ReadWrite", "User.Read.All"])), \
                mock.patch("integracoes.microsoft.testar", return_value="ok"):
            self.client.post(self.URL, {"acao": "validar"})
        self.config.refresh_from_db()
        sit = {i["chave"]: i for i in self.config.ms_validacao["itens"]}
        self.assertEqual(sit["permissoes"]["situacao"], "aviso")
        self.assertIn("User.Read.All", sit["permissoes"]["detalhe"])
        self.assertEqual(sit["segredo"]["situacao"], "aviso")

    def test_testar_caixa_le_a_caixa_de_entrada(self):
        from integracoes import microsoft

        with mock.patch("integracoes.microsoft.chamar", return_value={"displayName": "Caixa de Entrada"}) as c:
            microsoft.testar(self.caddi, "a@b.com")
        self.assertEqual(c.call_args.args[2], "/users/a%40b.com/mailFolders/inbox")


class LimitesTest(Base):
    caixa = "vend@caddi.com.br"

    def enviados(self, n, dias_atras=0, estado=EstadoEnvio.ENVIADO):
        quando = timezone.now() - timedelta(days=dias_atras)
        for _ in range(n):
            Envio.objects.create(empresa=self.caddi, email=f"{sv.novo_token()[:8]}@x.com", token=sv.novo_token(),
                                 caixa=self.caixa, estado=estado, enviado_em=quando)

    def test_aquecimento_sobe_por_semana_ate_o_teto(self):
        self.config.limite_diario_caixa = 50
        self.assertEqual(ritmo.limite_do_dia(self.caddi, self.caixa, self.config)["valor"], 20)
        self.enviados(1, dias_atras=15)  # 3ª semana
        lim = ritmo.limite_do_dia(self.caddi, self.caixa, self.config)
        self.assertEqual((lim["valor"], lim["semana"]), (40, 3))
        Envio.objects.update(enviado_em=timezone.now() - timedelta(days=60))
        self.assertEqual(ritmo.limite_do_dia(self.caddi, self.caixa, self.config)["valor"], 50)

    def test_teto_do_provedor_com_margem(self):
        self.config.canal_cadencias, self.config.limite_automatico, self.config.limite_diario_caixa = "microsoft365", False, 50000
        lim = ritmo.limite_do_dia(self.caddi, self.caixa, self.config)
        self.assertEqual(lim["valor"], 8000)  # 80% de 10.000
        self.assertIn("provedor", lim["motivo"])

    def test_devolucao_reduz_pela_metade(self):
        self.config.limite_diario_caixa = 40
        self.enviados(20, dias_atras=29)
        self.enviados(1, dias_atras=29, estado=EstadoEnvio.DEVOLVIDO)
        lim = ritmo.limite_do_dia(self.caddi, self.caixa, self.config)
        self.assertEqual(lim["valor"], 20)  # aquecimento 60 → teto 40 → metade
        self.assertIn("devolução", lim["motivo"])

    def test_reserva_usa_limite_do_dia(self):
        self.config.intervalo_min_seg = self.config.intervalo_max_seg = 30
        # começa amanhã às 10h: perto da meia-noite os 20 envios cruzariam o dia e zerariam a conta
        from datetime import datetime, time

        inicio = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time(10)))
        CaixaEnvio.objects.update_or_create(empresa=self.caddi, email=self.caixa, defaults={"proximo_livre_em": inicio})
        a = [ritmo.reservar(self.caddi, self.caixa, self.cad, self.config) for _ in range(21)]
        self.assertGreater(timezone.localtime(a[20]).date(), timezone.localtime(a[19]).date())

    def test_campanha_respeita_cota_diaria_do_plano(self):
        from fila.models import Trabalho

        self.config.cota_diaria, self.config.cota_por_segundo, self.config.limite_por_hora = 100, 14, 5000
        self.config.save()
        self.assertEqual(ritmo.campanhas_por_dia(self.config), 80)
        self.assertEqual(ritmo.campanhas_por_hora(self.config), 80)
        self.enviados(30)  # já saíram 30 nas últimas 24 h pelo servidor
        lista = [Envio.objects.create(empresa=self.caddi, email=f"c{n}@x.com", token=sv.novo_token()) for n in range(120)]
        sv.agendar_lotes(self.caddi, lista)
        agora = timezone.now()
        hoje = Envio.objects.filter(id__in=[e.id for e in lista], enviar_em__lt=agora + timedelta(hours=20)).count()
        self.assertLessEqual(hoje + 30, 80)
        self.assertTrue(Envio.objects.filter(id__in=[e.id for e in lista], enviar_em__gte=agora + timedelta(hours=23)).exists())
        self.assertTrue(Trabalho.objects.filter(nome="marketing.enviar_lote").exists())

    def test_tela_mostra_limite_do_provedor(self):
        self.login()
        r = self.client.get("/admin/marketing/envio")
        self.assertContains(r, "10.000 destinatários por dia")
        self.assertContains(r, "8000")
        self.client.post("/admin/marketing/envio", {"acao": "cadencias", "canal_cadencias": "smtp",
                                                    "limite_diario_caixa": "99999"})
        self.config.refresh_from_db()
        self.assertEqual(self.config.limite_diario_caixa, 2000)  # sem cota informada: teto padrão
        self.assertFalse(self.config.limite_automatico)


@override_settings(VERIFICAR_DNS_EMAIL=True)
class VerificacaoTest(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        p = mock.patch("marketing.dns_email.mx", side_effect=self.mx)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def mx(dominio):
        return {"semmx.com.br": ("sem_email", []), "nulo.com.br": ("nulo", []), "naoexiste.com.br": ("nao_existe", [])} \
            .get(dominio, ("ok", ["mx." + dominio]))

    def sit(self, email, **kw):
        return verificacao.verificar(self.caddi, email, usar_guardado=False, **kw)

    def test_basica(self):
        self.assertEqual(self.sit("ana@gmial.com").sugestao, "ana@gmail.com")
        self.assertEqual(self.sit("ana@gmail.com.br").situacao, "invalido")
        self.assertEqual(self.sit("ana@hotmial.com").situacao, "invalido")
        self.assertEqual(self.sit("ana@gmail.com").situacao, "valido")
        self.assertEqual(self.sit("x@mailinator.com").situacao, "invalido")
        self.assertEqual(self.sit("noreply@acme.com").situacao, "invalido")
        self.assertEqual(self.sit("ana@semmx.com.br").situacao, "invalido")
        self.assertEqual(self.sit("ana@nulo.com.br").situacao, "invalido")
        self.assertIn("não existe", self.sit("ana@naoexiste.com.br").motivo)
        self.assertEqual(self.sit("financeiro@acme.com").situacao, "arriscado")
        self.assertEqual(self.sit("ana.souza@acme.com").situacao, "valido")
        Supressao.objects.create(empresa=self.caddi, email="velho@acme.com", motivo="devolucao")
        self.assertIn("já voltou", self.sit("velho@acme.com").motivo)

    def test_guardado_e_isolado_por_empresa(self):
        verificacao.verificar(self.caddi, "ana@gmial.com")
        self.assertEqual(VerificacaoEmail.objects.get().situacao, "invalido")
        from nucleo.models import Empresa

        outra = Empresa.objects.exclude(pk=self.caddi.pk).first()
        verificacao.verificar(outra, "ana@gmial.com")
        self.assertEqual(VerificacaoEmail.objects.count(), 2)

    def test_inscricao_recusa_e_sugere(self):
        self.ana.email = "ana@gmial.com"
        self.ana.save()
        _, problema = self.cad_inscrever()
        self.assertIn("Quis dizer ana@gmail.com?", problema)

    def cad_inscrever(self):
        from marketing import cadencias as cd

        return cd.inscrever(self.cad, pessoa=self.ana, responsavel=self.eu)

    def test_arriscado_bloqueado_quando_configurado(self):
        self.ana.email = "contato@acme.com"
        self.ana.save()
        self.config.bloquear_arriscados = True
        self.config.save()
        _, problema = self.cad_inscrever()
        self.assertIn("setor", problema)

    def smtp(self, respostas):
        servidor = mock.MagicMock()
        servidor.__enter__.return_value = servidor
        servidor.has_extn.return_value = False
        servidor.mail.return_value = (250, b"ok")
        servidor.rcpt.side_effect = respostas
        return mock.patch("smtplib.SMTP", return_value=servidor)

    def test_consulta_smtp(self):
        self.config.verificar_smtp = True
        self.config.save()
        with self.smtp([(550, b"5.1.1 User unknown")]):
            self.assertEqual(self.sit("ana@acme.com", profunda=True).situacao, "invalido")
        with self.smtp([(250, b"ok"), (550, b"5.1.1 no such user")]):
            r = self.sit("ana@acme.com", profunda=True)
        self.assertEqual((r.situacao, r.fonte), ("valido", "smtp"))
        with self.smtp([(250, b"ok"), (250, b"ok")]):
            self.assertEqual(self.sit("ana@acme.com", profunda=True).situacao, "arriscado")  # aceita tudo
        with mock.patch("smtplib.SMTP", side_effect=OSError("porta fechada")):
            r = self.sit("bia@acme.com", profunda=True)
        self.assertEqual(r.situacao, "valido")  # sem confirmação, fica a básica
        self.assertTrue(cache.get(verificacao.PORTA25_FECHADA))

    @override_settings(CHAVE_COFRE=CHAVE)
    def test_servicos_externos(self):
        cofre.guardar(self.caddi, verificacao.COFRE, {"servico": "zerobounce", "chave": "K"})
        with mock.patch.object(verificacao, "_get_json", return_value={"status": "invalid", "sub_status": "mailbox_not_found"}) as g:
            r = self.sit("ana@acme.com", profunda=True)
        self.assertEqual((r.situacao, r.fonte), ("invalido", "zerobounce"))
        self.assertIn("api.zerobounce.net/v2/validate", g.call_args.args[0])
        cofre.guardar(self.caddi, verificacao.COFRE, {"servico": "neverbounce", "chave": "K"})
        with mock.patch.object(verificacao, "_get_json", return_value={"status": "success", "result": "catchall"}):
            self.assertEqual(self.sit("ana@acme.com", profunda=True).situacao, "arriscado")
        with mock.patch.object(verificacao, "_get_json", side_effect=OSError("fora do ar")):
            self.assertEqual(self.sit("ana@acme.com", profunda=True).situacao, "valido")  # não trava o envio

    def test_envio_barrado_antes_de_sair_e_contato_sai_da_cadencia(self):
        self.config.verificar_smtp = True
        self.config.save()
        i, _ = self.cad_inscrever()
        Inscricao.objects.update(proximo_em=timezone.now())
        from marketing import cadencias as cd

        with self.smtp([(550, b"5.1.1 User unknown")] * 3):
            cd.avancar()
            Envio.objects.update(enviar_em=timezone.now())
            self.rodar_fila()
        e = Envio.objects.get()
        self.assertEqual(e.estado, EstadoEnvio.INVALIDO)
        self.assertIn("Verificação prévia", e.erro)
        i.refresh_from_db()
        self.assertEqual(i.estado, EstadoInscricao.SAIU)
        self.assertFalse(CaixaEnvio.objects.filter(pausada_motivo__gt="").exists())

    def test_tela_verificar_um_email(self):
        self.login()
        r = self.client.get("/admin/marketing/saude?email=ana@gmial.com")
        self.assertContains(r, "ana@gmail.com")
        self.assertContains(r, "inválido")

    @override_settings(CHAVE_COFRE=CHAVE)
    def test_configurar_verificacao(self):
        self.login()
        self.client.post("/admin/marketing/envio", {"acao": "verificacao", "verificar_smtp": "1", "servico": "zerobounce",
                                                    "chave_servico": "ABC"})
        self.config.refresh_from_db()
        self.assertTrue(self.config.verificar_smtp)
        self.assertEqual(cofre.ler(self.caddi, verificacao.COFRE), {"servico": "zerobounce", "chave": "ABC"})
        self.assertNotContains(self.client.get("/admin/marketing/envio"), "ABC")
        self.client.post("/admin/marketing/envio", {"acao": "verificacao", "servico": ""})
        self.assertIsNone(cofre.ler(self.caddi, verificacao.COFRE))



class AquecimentoOpcionalTest(Base):
    def test_sem_aquecimento_usa_o_teto_desde_o_primeiro_dia(self):
        self.config.limite_diario_caixa, self.config.aquecimento = 70, False
        lim = ritmo.limite_do_dia(self.caddi, "vend@caddi.com.br", self.config)
        self.assertEqual(lim["valor"], 70)
        self.assertIn("sem aquecimento", lim["motivo"])
        self.config.aquecimento = True
        self.assertEqual(ritmo.limite_do_dia(self.caddi, "vend@caddi.com.br", self.config)["valor"], 20)

    def test_tela_salva_a_opcao(self):
        self.login()
        self.client.post("/admin/marketing/envio", {"acao": "cadencias", "canal_cadencias": "smtp",
                                                    "limite_automatico": "1", "limite_diario_caixa": "60"})
        self.config.refresh_from_db()
        self.assertFalse(self.config.aquecimento)
        self.assertTrue(self.config.limite_automatico)


class TarjaLaranjaTest(Base):
    def etiquetados(self):
        from marketing.alertas import ETIQUETA

        return sorted([c.organizacao for c in self.org.__class__.objects.filter(etiquetas__nome=ETIQUETA)] +
                      [p.nome for p in self.ana.__class__.objects.filter(etiquetas__nome=ETIQUETA)])

    def test_descadastro_sem_substituto_marca_empresa_e_pessoa(self):
        from contatos.models import Atividade

        self.org.email = ""
        self.org.save()
        self.client.post(f"/e/sair/{self.envio_para(self.ana).token}")
        self.assertEqual(self.etiquetados(), ["ACME", "Ana Souza"])
        from marketing.alertas import COR, ETIQUETA
        from contatos.models import Etiqueta

        self.assertEqual(Etiqueta.objects.get(nome=ETIQUETA).cor, COR)
        self.assertTrue(Atividade.objects.filter(contato=self.org, titulo=ETIQUETA).exists())
        # alguém cadastra outro e-mail da empresa: a tarja sai na revisão
        from contatos.models import Pessoa

        Pessoa.objects.create(empresa=self.caddi, nome="Carlos", email="carlos@acme.com", organizacao=self.org)
        from marketing import alertas

        self.assertEqual(alertas.reavaliar(self.caddi), 1)
        self.assertEqual(self.etiquetados(), [])

    def test_com_outro_email_na_empresa_nao_marca(self):
        sv.suprimir(self.caddi, "ana@acme.com", Supressao.Motivo.DEVOLUCAO)
        self.assertEqual(self.etiquetados(), [])  # geral@acme.com ainda serve

    @override_settings(VERIFICAR_DNS_EMAIL=False)
    def test_email_invalido_na_verificacao_marca(self):
        from contatos.models import Pessoa

        p = Pessoa.objects.create(empresa=self.caddi, nome="Zé", email="ze@gmial.com")
        verificacao.verificar(self.caddi, "ze@gmial.com")
        p.refresh_from_db()
        self.assertTrue(p.etiquetas.filter(nome="Sem e-mail para marketing").exists())

    def envio_para(self, pessoa):
        return Envio.objects.create(empresa=self.caddi, pessoa=pessoa, contato=pessoa.organizacao, email=pessoa.email.lower(),
                                    token=sv.novo_token(), estado=EstadoEnvio.ENVIADO, enviado_em=timezone.now())
