"""Marketing: render seguro, público (LGPD), envio, rastreio, descadastro, campanhas, cadências e permissões."""

import json
from datetime import datetime, timedelta
from unittest import mock

from django.core import mail
from django.test import TestCase
from django.utils import timezone

from agenda.models import Tarefa
from contatos.models import Atividade, Contato, Etiqueta, Pessoa
from fila.models import Trabalho
from fila.tests.test_fila import sem_periodicas
from fila.trabalhador import ciclo
from marketing import cadencias as cd
from marketing import envio as sv
from marketing import render as rd
from marketing.models import (Cadencia, Campanha, ConfigEnvio, Envio, EstadoEnvio, EstadoInscricao, Inscricao,
                              ModeloEmail, Passo, StatusCampanha, Supressao)
from nucleo.eventos import publicar
from nucleo.models import Empresa
from painel.tests.test_login import Base

BLOCOS = [{"tipo": "titulo", "texto": "Olá, {{contato.primeiro_nome|cliente}}"},
          {"tipo": "texto", "texto": "Veja **isto** e [o site](https://caddi.com.br/x)"},
          {"tipo": "botao", "texto": "Comprar", "url": "https://caddi.com.br/comprar"}]


def jpost(client, url, corpo):
    return client.post(url, json.dumps(corpo), content_type="application/json")


class RenderTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.core.management import call_command

        call_command("semear", verbosity=0)
        cls.caddi = Empresa.objects.get(slug="caddi")

    def test_escapa_html_e_preenche_variaveis(self):
        blocos = rd.validar_blocos([{"tipo": "texto", "texto": "<script>x</script> {{contato.nome}}"}])
        m = rd.montar(self.caddi, "Oi {{contato.primeiro_nome|você}}", blocos, rd.Destino(nome="<b>Ana</b> Silva"))
        self.assertNotIn("<script>x", m.html)
        self.assertIn("&lt;script&gt;", m.html)
        self.assertNotIn("<b>Ana</b>", m.html)
        self.assertEqual(m.assunto, "Oi <b>Ana</b>")  # assunto é texto puro (o cliente de e-mail não interpreta HTML)

    def test_valor_padrao_quando_vazio(self):
        m = rd.montar(self.caddi, "Oi {{contato.primeiro_nome|você}}", BLOCOS, rd.Destino())
        self.assertEqual(m.assunto, "Oi você")
        self.assertIn("Olá, cliente", m.html)

    def test_negrito_link_e_rastreio(self):
        m = rd.montar(self.caddi, "A", rd.validar_blocos(BLOCOS), rd.Destino(nome="Ana"), token="tok123")
        self.assertIn("<strong>isto</strong>", m.html)
        self.assertIn("/e/c/tok123/0", m.html)
        self.assertIn("/e/c/tok123/1", m.html)
        self.assertIn("/e/a/tok123.gif", m.html)
        self.assertIn("/e/sair/tok123", m.html)
        self.assertNotIn("https://caddi.com.br/comprar\"", m.html)  # link real fica só no redirecionamento
        self.assertIn("https://caddi.com.br/comprar", m.texto)

    def test_validacao_recusa_urls_perigosas(self):
        for ruim in ("javascript:alert(1)", "data:text/html,x", "//sem-esquema.com", "https://a.com/\"onclick=x"):
            with self.assertRaises(rd.BlocoInvalido):
                rd.validar_blocos([{"tipo": "botao", "texto": "x", "url": ruim}])
        with self.assertRaises(rd.BlocoInvalido):
            rd.validar_blocos([{"tipo": "desconhecido"}])
        with self.assertRaises(rd.BlocoInvalido):
            rd.validar_blocos([{"tipo": "divisor"}] * 41)
        texto = rd.montar(self.caddi, "A", rd.validar_blocos([{"tipo": "texto", "texto": "[x](javascript:alert(1))"}]),
                          rd.Destino()).html
        self.assertNotIn('href="javascript', texto)


class Comum(Base):
    def setUp(self):
        super().setUp()
        sem_periodicas()
        self.config = ConfigEnvio.objects.create(empresa=self.caddi, nome_remetente="CADDI",
                                                 email_remetente="contato@caddi.com.br", provedor="teste",
                                                 endereco="Rua A, 1")
        self.org = Contato.objects.create(empresa=self.caddi, organizacao="ACME", email="geral@acme.com",
                                          aceita_marketing=True, cidade="Campinas", uf="SP")
        self.ana = Pessoa.objects.create(empresa=self.caddi, nome="Ana Souza", email="Ana@Acme.com",
                                         organizacao=self.org, aceita_marketing=True)
        self.bia = Pessoa.objects.create(empresa=self.caddi, nome="Bia", email="bia@x.com", aceita_marketing=False)
        self.modelo = ModeloEmail.objects.create(empresa=self.caddi, nome="Boas-vindas", assunto="Oi {{contato.primeiro_nome}}",
                                                 blocos=BLOCOS)

    def rodar_fila(self):
        for _ in range(5):
            Trabalho.objects.filter(estado="pendente").update(executar_em=timezone.now())
            if not ciclo():
                break


class PublicoTest(Comum):
    def test_so_quem_aceitou_marketing_sem_duplicar(self):
        lista = sv.destinatarios(self.caddi, {"quem": "todos"})
        emails = sorted(d["email"] for d in lista)
        self.assertEqual(emails, ["ana@acme.com", "geral@acme.com"])

    def test_filtros(self):
        et = Etiqueta.objects.create(empresa=self.caddi, nome="VIP", cor="#f00")
        self.ana.etiquetas.add(et)
        self.assertEqual([d["email"] for d in sv.destinatarios(self.caddi, {"quem": "pessoas", "etiquetas": [et.id]})],
                         ["ana@acme.com"])
        self.assertEqual(sv.destinatarios(self.caddi, {"quem": "todos", "uf": "RJ"}), [])
        self.assertEqual(len(sv.destinatarios(self.caddi, {"quem": "empresas", "cidade": "campinas"})), 1)

    def test_suprimido_e_lixeira_ficam_fora(self):
        sv.suprimir(self.caddi, "ANA@acme.com", Supressao.Motivo.MANUAL)
        self.ana.refresh_from_db()
        self.assertFalse(self.ana.aceita_marketing)
        self.org.excluido_em = timezone.now()
        self.org.save()
        self.assertEqual(sv.destinatarios(self.caddi, {"quem": "todos"}), [])

    def test_outra_empresa_nao_entra(self):
        kolp = Empresa.objects.get(slug="kolp")
        Pessoa.objects.create(empresa=kolp, nome="K", email="k@k.com", aceita_marketing=True)
        self.assertNotIn("k@k.com", [d["email"] for d in sv.destinatarios(self.caddi, {})])


class CampanhaTest(Comum):
    def setUp(self):
        super().setUp()
        self.login()

    def criar(self, acao="enviar", **extra):
        dados = {"nome": "Janeiro", "modelo": self.modelo.id, "quem": "todos", "acao": acao, **extra}
        return self.client.post("/admin/marketing/campanhas/nova", dados)

    def test_enviar_agora_entrega_e_rastreia(self):
        r = self.criar()
        c = Campanha.objects.get()
        self.assertRedirects(r, f"/admin/marketing/campanhas/{c.id}", fetch_redirect_response=False)
        self.rodar_fila()
        c.refresh_from_db()
        self.assertEqual(c.status, StatusCampanha.ENVIADA)
        self.assertEqual(len(mail.outbox), 2)
        msg = next(m for m in mail.outbox if m.to == ["ana@acme.com"])
        self.assertEqual(msg.subject, "Oi Ana")
        self.assertIn("List-Unsubscribe", msg.extra_headers)
        self.assertEqual(msg.extra_headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")
        e = Envio.objects.get(email="ana@acme.com")
        self.assertEqual(e.estado, EstadoEnvio.ENVIADO)
        self.assertTrue(Atividade.objects.filter(pessoa=self.ana, titulo__contains="E-mail enviado").exists()
                        or Atividade.objects.filter(pessoa=self.ana, modulo="marketing").exists())

        # abertura (pixel) e clique (só links do e-mail)
        self.client.logout()
        r = self.client.get(f"/e/a/{e.token}.gif")
        self.assertEqual(r["Content-Type"], "image/gif")
        r = self.client.get(f"/e/c/{e.token}/1")
        self.assertRedirects(r, "https://caddi.com.br/comprar", fetch_redirect_response=False)
        self.assertEqual(self.client.get(f"/e/c/{e.token}/9").status_code, 404)
        e.refresh_from_db()
        self.assertIsNotNone(e.aberto_em)
        self.assertEqual(e.cliques, 1)

    def test_rascunho_nao_envia_e_mudar_modelo_nao_altera_copia(self):
        self.criar(acao="rascunho")
        c = Campanha.objects.get()
        self.assertEqual(c.status, StatusCampanha.RASCUNHO)
        self.modelo.assunto = "Outro"
        self.modelo.save()
        c.refresh_from_db()
        self.assertEqual(c.assunto, "Oi {{contato.primeiro_nome}}")
        self.rodar_fila()
        self.assertEqual(len(mail.outbox), 0)

    def test_agendar(self):
        quando = (timezone.localtime() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        self.criar(acao="agendar", agendada_para=quando)
        c = Campanha.objects.get()
        self.assertEqual(c.status, StatusCampanha.AGENDADA)
        self.rodar_fila()
        self.assertEqual(len(mail.outbox), 0)
        Campanha.objects.update(agendada_para=timezone.now() - timedelta(minutes=1))
        from fila.models import Periodica

        Periodica.objects.filter(nome="marketing.campanhas_agendadas").delete()
        self.rodar_fila()
        self.assertEqual(len(mail.outbox), 2)

    def test_data_passada_recusada(self):
        r = self.criar(acao="agendar", agendada_para="2020-01-01T10:00")
        self.assertContains(r, "já passou")
        self.assertFalse(Campanha.objects.exists())

    def test_sem_configuracao_nao_envia(self):
        self.config.delete()
        r = self.criar()
        self.assertContains(r, "Configure o envio")

    def test_contar_publico(self):
        r = self.client.get("/admin/marketing/campanhas/publico?quem=pessoas")
        self.assertEqual(r.json(), {"total": 1})

    def test_campanha_de_outra_empresa_404(self):
        kolp = Empresa.objects.get(slug="kolp")
        c = Campanha.objects.create(empresa=kolp, nome="K", assunto="a", blocos=[])
        self.assertEqual(self.client.get(f"/admin/marketing/campanhas/{c.id}").status_code, 404)

    def test_resultados_na_tela(self):
        self.criar()
        self.rodar_fila()
        e = Envio.objects.get(email="ana@acme.com")
        self.client.get(f"/e/a/{e.token}.gif")
        c = Campanha.objects.get()
        r = self.client.get(f"/admin/marketing/campanhas/{c.id}")
        self.assertContains(r, "<b>50%</b>", html=False)

    def test_falha_smtp_marca_e_continua(self):
        with mock.patch("marketing.envio.mensagem", side_effect=ValueError("endereço ruim")):
            self.criar()
            self.rodar_fila()
        self.assertEqual(Envio.objects.filter(estado=EstadoEnvio.FALHOU).count(), 2)
        self.assertEqual(Campanha.objects.get().status, StatusCampanha.ENVIADA)


class DescadastroTest(Comum):
    def setUp(self):
        super().setUp()
        self.e = Envio.objects.create(empresa=self.caddi, pessoa=self.ana, contato=self.org, email="ana@acme.com",
                                      nome="Ana", assunto="x", blocos=BLOCOS, token=sv.novo_token())

    def test_get_confirma_e_post_descadastra(self):
        r = self.client.get(f"/e/sair/{self.e.token}")
        self.assertContains(r, "ana@acme.com")
        self.assertFalse(Supressao.objects.exists())
        self.client.post(f"/e/sair/{self.e.token}")
        self.assertTrue(Supressao.objects.filter(empresa=self.caddi, email="ana@acme.com").exists())
        self.ana.refresh_from_db()
        self.assertFalse(self.ana.aceita_marketing)
        self.assertNotIn("ana@acme.com", [d["email"] for d in sv.destinatarios(self.caddi, {})])

    def test_um_clique_sem_csrf(self):
        from django.test import Client

        c = Client(enforce_csrf_checks=True)
        r = c.post(f"/e/sair/{self.e.token}", {"List-Unsubscribe": "One-Click"})
        self.assertEqual(r.content, b"ok")
        self.assertTrue(Supressao.objects.exists())

    def test_token_invalido(self):
        self.assertEqual(self.client.get("/e/sair/naoexiste").status_code, 404)
        self.assertEqual(self.client.get("/e/a/naoexiste.gif").status_code, 200)  # pixel nunca quebra a imagem

    def test_tira_das_cadencias(self):
        cad = Cadencia.objects.create(empresa=self.caddi, nome="C")
        Passo.objects.create(cadencia=cad, ordem=0, tipo="email", modelo=self.modelo)
        i, _ = cd.inscrever(cad, pessoa=self.ana)
        self.client.post(f"/e/sair/{self.e.token}")
        i.refresh_from_db()
        self.assertEqual(i.estado, EstadoInscricao.SAIU)


class CadenciaTest(Comum):
    def setUp(self):
        super().setUp()
        self.admin_user = self.login()
        self.cad = Cadencia.objects.create(empresa=self.caddi, nome="Prospecção", dias_uteis=False, hora_inicio=0,
                                           hora_fim=24, sair_quando=dict(cd.SAIDAS_PADRAO))
        Passo.objects.create(cadencia=self.cad, ordem=0, tipo="email", modelo=self.modelo, espera_dias=0)
        Passo.objects.create(cadencia=self.cad, ordem=1, tipo="tarefa", espera_dias=2, tarefa_tipo="ligar",
                             tarefa_titulo="Ligar para {nome}")

    def responsavel(self):
        from nucleo.models import Usuario

        return Usuario.objects.get(email="admin@propostas.local")

    def test_fluxo_email_espera_tarefa(self):
        i, problema = cd.inscrever(self.cad, pessoa=self.ana, responsavel=self.responsavel())
        self.assertEqual(problema, "")
        self.assertEqual(i.contato, self.org)
        self.assertEqual(cd.avancar(), 1)
        self.rodar_fila()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].reply_to, ["admin@propostas.local"])
        i.refresh_from_db()
        self.assertEqual(i.passo_atual, 1)
        self.assertGreater(i.proximo_em, timezone.now() + timedelta(days=1))
        self.assertEqual(cd.avancar(), 0)  # ainda esperando
        Inscricao.objects.update(proximo_em=timezone.now())
        cd.avancar()
        t = Tarefa.objects.get(modulo="marketing")
        self.assertEqual(t.titulo, "Ligar para Ana Souza")
        self.assertEqual(t.pessoa, self.ana)
        i.refresh_from_db()
        self.assertEqual(i.estado, EstadoInscricao.CONCLUIDA)

    def test_nao_inscreve_duas_vezes_nem_sem_email(self):
        self.assertIsNotNone(cd.inscrever(self.cad, pessoa=self.ana)[0])
        self.assertIn("já está", cd.inscrever(self.cad, pessoa=self.ana)[1])
        sem = Pessoa.objects.create(empresa=self.caddi, nome="Sem")
        self.assertIn("sem e-mail", cd.inscrever(self.cad, pessoa=sem)[1])
        sv.suprimir(self.caddi, "bia@x.com", Supressao.Motivo.MANUAL)
        self.assertIn("pediu para não", cd.inscrever(self.cad, pessoa=self.bia)[1])

    def test_sai_quando_negocio_ganho_ou_proposta_aceita(self):
        i, _ = cd.inscrever(self.cad, pessoa=self.ana)
        publicar("comercial.ganho", self.caddi, contato_id=self.org.id, pessoa_id=None)
        i.refresh_from_db()
        self.assertEqual(i.estado, EstadoInscricao.SAIU)
        self.assertEqual(i.motivo_saida, "Negócio ganho")
        i2, _ = cd.inscrever(self.cad, pessoa=self.bia)
        publicar("propostas.aceita", self.caddi, contato_id=None, negocio_id=None, codigo="X")
        i2.refresh_from_db()
        self.assertEqual(i2.estado, EstadoInscricao.ATIVA)

    def test_regra_de_saida_desligada(self):
        self.cad.sair_quando = {**cd.SAIDAS_PADRAO, "negocio_perdido": False}
        self.cad.save()
        i, _ = cd.inscrever(self.cad, pessoa=self.ana)
        publicar("comercial.perdido", self.caddi, contato_id=self.org.id)
        i.refresh_from_db()
        self.assertEqual(i.estado, EstadoInscricao.ATIVA)

    def test_horario_comercial(self):
        self.cad.dias_uteis, self.cad.hora_inicio, self.cad.hora_fim = True, 8, 18
        sabado = timezone.make_aware(datetime(2026, 1, 3, 10, 0))
        self.assertEqual(cd.ajustar(sabado, self.cad), timezone.make_aware(datetime(2026, 1, 5, 8, 0)))
        noite = timezone.make_aware(datetime(2026, 1, 6, 20, 0))
        self.assertEqual(cd.ajustar(noite, self.cad), timezone.make_aware(datetime(2026, 1, 7, 8, 0)))
        cedo = timezone.make_aware(datetime(2026, 1, 6, 6, 0))
        self.assertEqual(cd.ajustar(cedo, self.cad), timezone.make_aware(datetime(2026, 1, 6, 8, 0)))

    def test_telas_inscrever_e_respondeu(self):
        url = f"/admin/marketing/cadencias/{self.cad.id}"
        self.assertContains(self.client.get(url + "?q=ana"), "Ana Souza")
        self.client.post(url + "/inscrever", {"tipo": "pessoa", "id": self.ana.id})
        i = Inscricao.objects.get()
        self.client.post(f"{url}/inscricoes/{i.id}", {"acao": "respondeu"})
        i.refresh_from_db()
        self.assertEqual(i.estado, EstadoInscricao.SAIU)
        self.assertIn("Respondeu", i.motivo_saida)

    def test_inscrever_por_etiqueta(self):
        et = Etiqueta.objects.create(empresa=self.caddi, nome="Lead", cor="#0f0")
        self.ana.etiquetas.add(et)
        outra = Contato.objects.create(empresa=self.caddi, organizacao="Beta", email="b@beta.com")
        outra.etiquetas.add(et)
        r = self.client.post(f"/admin/marketing/cadencias/{self.cad.id}/inscrever", {"etiqueta": et.id})
        self.assertEqual(Inscricao.objects.count(), 2)
        self.assertIn("2+inscrito", r["Location"].replace("%20", "+"))

    def test_passos_mover_e_excluir(self):
        url = f"/admin/marketing/cadencias/{self.cad.id}/passos"
        tarefa = self.cad.passos.get(ordem=1)
        self.client.post(f"{url}/{tarefa.id}", {"acao": "cima"})
        self.assertEqual(list(self.cad.passos.values_list("tipo", flat=True)), ["tarefa", "email"])
        self.client.post(f"{url}/{tarefa.id}", {"acao": "excluir"})
        self.assertEqual(list(self.cad.passos.values_list("tipo", "ordem")), [("email", 0)])
        r = self.client.post(url, {"tipo": "email", "espera_dias": "3"})
        self.assertIn("Escolha", r["Location"])
        self.client.post(url, {"tipo": "email", "espera_dias": "3", "modelo": self.modelo.id})
        self.assertEqual(self.cad.passos.count(), 2)

    def test_modulo_desligado_nao_avanca(self):
        cd.inscrever(self.cad, pessoa=self.ana)
        self.caddi.modulos = [m for m in self.caddi.modulos if m != "marketing"]
        self.caddi.save()
        self.assertEqual(cd.avancar(), 0)


class ModeloTest(Comum):
    def setUp(self):
        super().setUp()
        self.login()

    def test_criar_salvar_previa_e_teste(self):
        r = self.client.post("/admin/marketing/modelos/novo")
        m = ModeloEmail.objects.exclude(pk=self.modelo.pk).get()
        self.assertRedirects(r, f"/admin/marketing/modelos/{m.id}", fetch_redirect_response=False)
        self.assertContains(self.client.get(f"/admin/marketing/modelos/{m.id}"), "blocos-iniciais")
        corpo = {"nome": "Novo", "assunto": "Promo", "blocos": BLOCOS}
        self.assertEqual(jpost(self.client, f"/admin/marketing/modelos/{m.id}/salvar", corpo).status_code, 200)
        m.refresh_from_db()
        self.assertEqual(m.nome, "Novo")
        r = jpost(self.client, "/admin/marketing/previa", corpo)
        self.assertIn("Olá, Maria", r.json()["html"])
        r = jpost(self.client, f"/admin/marketing/modelos/{m.id}/testar", corpo)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(mail.outbox[0].subject, "[Teste] Promo")

    def test_salvar_recusa_blocos_invalidos(self):
        r = jpost(self.client, f"/admin/marketing/modelos/{self.modelo.id}/salvar",
                  {"assunto": "x", "blocos": [{"tipo": "botao", "texto": "x", "url": "javascript:x"}]})
        self.assertEqual(r.status_code, 400)

    def test_excluir_usado_so_desativa(self):
        Campanha.objects.create(empresa=self.caddi, nome="c", modelo=self.modelo, assunto="a", blocos=[])
        self.client.post(f"/admin/marketing/modelos/{self.modelo.id}/excluir")
        self.modelo.refresh_from_db()
        self.assertFalse(self.modelo.ativo)


class PermissaoTest(Comum):
    def test_vendedor_ve_cadencias_mas_nao_cria_campanha(self):
        self.vendedor()
        self.login(email="vend@x.com")
        self.assertEqual(self.client.get("/admin/marketing/cadencias").status_code, 200)
        self.assertEqual(self.client.get("/admin/marketing/modelos").status_code, 200)
        r = self.client.get("/admin/marketing/campanhas/nova")
        self.assertNotEqual(r.status_code, 200)
        r = self.client.get("/admin/marketing/envio")
        self.assertNotEqual(r.status_code, 200)

    def test_modulo_desligado_esconde_telas(self):
        self.caddi.modulos = ["propostas", "comercial"]
        self.caddi.save()
        self.login()
        self.assertNotEqual(self.client.get("/admin/marketing/campanhas").status_code, 200)

    def test_painel_marketing(self):
        self.login()
        e = Envio.objects.create(empresa=self.caddi, email="a@a.com", nome="A", assunto="x", token=sv.novo_token(),
                                 estado=EstadoEnvio.ENVIADO, enviado_em=timezone.now(), aberto_em=timezone.now())
        self.assertTrue(e)
        r = self.client.get("/admin/marketing/painel")
        self.assertContains(r, "Painel · Marketing")
        self.assertContains(r, "Taxa de abertura")
        self.assertContains(r, "100%")
        self.assertContains(self.client.get("/admin"), "Marketing")
