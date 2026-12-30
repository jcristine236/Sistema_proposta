"""Marketing: teste A/B do assunto, calendário editorial, retorno das campanhas, pontuação e landing pages."""

from datetime import timedelta

from django.core import mail
from django.utils import timezone

from contatos.models import Pessoa
from fila.models import Trabalho
from fila.trabalhador import ciclo
from marketing import ab
from marketing.models import Campanha, Envio, EstadoEnvio, StatusCampanha
from marketing.tests.test_marketing import Comum


def rodar_agora(nomes):
    """Roda só os trabalhos pendentes com esses nomes (os demais continuam esperando a hora deles)."""
    for _ in range(6):
        pend = Trabalho.objects.filter(estado="pendente", nome__in=nomes)
        if not pend.exists():
            break
        pend.update(executar_em=timezone.now())
        ciclo()


class TesteABTest(Comum):
    def setUp(self):
        super().setUp()
        for i in range(38):
            Pessoa.objects.create(empresa=self.caddi, nome=f"P{i}", email=f"p{i}@x.com", aceita_marketing=True)
        self.login()

    def criar(self, **extra):
        dados = {"nome": "Teste", "modelo": self.modelo.id, "quem": "todos", "acao": "enviar", "ab": "1",
                 "assunto_b": "Uma pergunta rápida", "ab_amostra": "20", "ab_horas": "4", "ab_criterio": "aberturas"}
        dados.update(extra)
        return self.client.post("/admin/marketing/campanhas/nova", dados)

    def test_amostra_meio_a_meio_e_vencedor_para_o_resto(self):
        self.criar()
        c = Campanha.objects.get()
        self.assertTrue(c.tem_ab)
        rodar_agora(["marketing.disparar_campanha", "marketing.enviar_lote"])
        total = Envio.objects.filter(campanha=c).count()
        self.assertEqual(total, 40)
        a = Envio.objects.filter(campanha=c, variante="a")
        b = Envio.objects.filter(campanha=c, variante="b")
        self.assertEqual((a.count(), b.count()), (4, 4))  # 20% de 40, metade para cada
        self.assertEqual(len(mail.outbox), 8)
        self.assertEqual({m.subject for m in mail.outbox if m.to[0] in {e.email for e in b}}, {"Uma pergunta rápida"})
        c.refresh_from_db()
        self.assertEqual(c.status, StatusCampanha.ENVIANDO)  # o resto espera a decisão
        self.assertEqual(Envio.objects.filter(campanha=c, estado=EstadoEnvio.FILA).count(), 32)
        # B abriu mais
        Envio.objects.filter(id__in=list(b.values_list("id", flat=True)[:3])).update(aberto_em=timezone.now())
        Envio.objects.filter(id__in=list(a.values_list("id", flat=True)[:1])).update(aberto_em=timezone.now())
        t = Trabalho.objects.get(nome="marketing.decidir_ab")
        self.assertGreater(t.executar_em, timezone.now() + timedelta(hours=3))
        r = self.client.get(f"/admin/marketing/campanhas/{c.id}")
        self.assertContains(r, "Teste A/B do assunto")
        self.assertContains(r, "Decidir agora")
        rodar_agora(["marketing.decidir_ab", "marketing.enviar_lote"])
        c.refresh_from_db()
        self.assertEqual(c.ab_vencedor, "b")
        self.assertEqual(c.status, StatusCampanha.ENVIADA)
        self.assertEqual(len(mail.outbox), 40)
        resto = [m for m in mail.outbox[8:]]
        self.assertEqual({m.subject for m in resto}, {"Uma pergunta rápida"})

    def test_empate_fica_com_a_e_decidir_agora(self):
        self.criar(ab_criterio="cliques")
        c = Campanha.objects.get()
        rodar_agora(["marketing.disparar_campanha", "marketing.enviar_lote"])
        self.client.post(f"/admin/marketing/campanhas/{c.id}/ab/decidir")
        c.refresh_from_db()
        self.assertEqual(c.ab_vencedor, "a")
        rodar_agora(["marketing.enviar_lote"])
        self.assertIn("Oi", mail.outbox[-1].subject)  # assunto A, do modelo
        # decidir de novo não faz nada
        self.assertEqual(ab.decidir(c), "")

    def test_validacoes(self):
        r = self.criar(assunto_b="")
        self.assertContains(r, "Escreva o assunto B")
        r = self.criar(assunto_b="Oi {{contato.primeiro_nome}}")
        self.assertContains(r, "precisa ser diferente")
        Pessoa.objects.filter(email__startswith="p").delete()
        r = self.criar()
        self.assertContains(r, "pelo menos 20 pessoas")
        self.assertFalse(Campanha.objects.exists())

    def test_sem_ab_continua_igual(self):
        self.client.post("/admin/marketing/campanhas/nova", {"nome": "X", "modelo": self.modelo.id, "quem": "todos",
                                                             "acao": "enviar", "assunto_b": "ignorado"})
        c = Campanha.objects.get()
        self.assertFalse(c.tem_ab)
        rodar_agora(["marketing.disparar_campanha", "marketing.enviar_lote"])
        self.assertEqual(len(mail.outbox), 40)
        self.assertFalse(Trabalho.objects.filter(nome="marketing.decidir_ab").exists())


class CalendarioEditorialTest(Comum):
    def setUp(self):
        super().setUp()
        self.login()

    def test_posts_campanhas_e_pautas_no_mesmo_mes(self):
        from marketing.models import Pauta, Post

        quando = timezone.now().replace(day=15, hour=10, minute=0)
        mes = f"{quando.year}-{quando.month}"
        Post.objects.create(empresa=self.caddi, texto="Post de dica", agendado_para=quando, situacao="agendado")
        Campanha.objects.create(empresa=self.caddi, nome="News do mês", assunto="Novidades", agendada_para=quando,
                                status=StatusCampanha.AGENDADA)
        Campanha.objects.create(empresa=self.caddi, nome="Cancelada", agendada_para=quando,
                                status=StatusCampanha.CANCELADA)
        self.client.post("/admin/marketing/pautas", {"titulo": "Vídeo de bastidores", "dia": quando.date().isoformat(),
                                                     "canal": "video"})
        pa = Pauta.objects.get()
        self.assertEqual((pa.canal, pa.situacao, pa.criado_por_id), ("video", "ideia", self.admin.pk))
        r = self.client.get(f"/admin/marketing/redes?mes={mes}")
        for texto in ("Calendário editorial", "Post de dica", "News do mês", "Vídeo de bastidores"):
            self.assertContains(r, texto)
        self.assertNotContains(r, "Cancelada")
        r = self.client.get(f"/admin/marketing/redes?mes={mes}&ver=email")
        self.assertContains(r, "News do mês")
        self.assertNotContains(r, "Post de dica")
        self.assertNotContains(r, "Vídeo de bastidores")
        # editar e excluir a pauta
        self.client.post(f"/admin/marketing/pautas/{pa.id}/salvar", {"titulo": "Vídeo pronto", "dia": pa.dia.isoformat(),
                                                                     "canal": "video", "situacao": "pronta"})
        pa.refresh_from_db()
        self.assertEqual((pa.titulo, pa.situacao), ("Vídeo pronto", "pronta"))
        self.assertContains(self.client.get(f"/admin/marketing/pautas/{pa.id}"), "Vídeo pronto")
        self.client.post(f"/admin/marketing/pautas/{pa.id}/excluir")
        self.assertFalse(Pauta.objects.exists())

    def test_pauta_de_outra_empresa_404(self):
        from marketing.models import Pauta
        from nucleo.models import Empresa

        outra = Empresa.objects.exclude(pk=self.caddi.pk).first()
        pa = Pauta.objects.create(empresa=outra, dia=timezone.localdate(), titulo="Secreta")
        self.assertEqual(self.client.get(f"/admin/marketing/pautas/{pa.id}").status_code, 404)
        self.client.post(f"/admin/marketing/pautas/{pa.id}/excluir")
        self.assertTrue(Pauta.objects.filter(pk=pa.pk).exists())


class PontuacaoTest(Comum):
    def setUp(self):
        super().setUp()
        self.c = Campanha.objects.create(empresa=self.caddi, nome="C1", assunto="A", status=StatusCampanha.ENVIADA,
                                         iniciada_em=timezone.now())

    def envio(self, pessoa, **kw):
        n = Envio.objects.count()
        return Envio.objects.create(empresa=self.caddi, campanha=self.c if not kw.pop("sem_campanha", False) else None,
                                    pessoa=pessoa, contato=pessoa.organizacao, email=f"{n}{pessoa.email}",
                                    token=f"t{n}", estado=EstadoEnvio.ENVIADO, enviado_em=timezone.now(), **kw)

    def test_pontos_limites_e_quente(self):
        from marketing import pontuacao as pt
        from nucleo.eventos import escutar

        avisos = []
        escutar("marketing.lead_quente", modulo="marketing")(lambda empresa, **d: avisos.append(d))
        agora = timezone.now()
        self.envio(self.ana, aberto_em=agora, clicado_em=agora)
        self.envio(self.ana, aberto_em=agora, respondido_em=agora, sem_campanha=True)
        for _ in range(8):  # aberturas demais contam só 4 vezes
            self.envio(self.bia, aberto_em=agora)
        pt.recalcular(self.caddi)
        self.ana.refresh_from_db()
        self.bia.refresh_from_db()
        self.org.refresh_from_db()
        self.assertEqual(self.ana.pontuacao, 2 * 5 + 10 + 25)  # 45: morna
        self.assertEqual(self.bia.pontuacao, 20)
        self.assertEqual(self.org.pontuacao, 45)  # a empresa herda os sinais da Ana
        self.assertEqual(avisos, [])
        # mais um clique → passa de 50 e avisa uma vez
        self.envio(self.ana, clicado_em=agora)
        pt.recalcular(self.caddi)
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.pontuacao, 55)
        self.assertTrue(any(d.get("pessoa_id") == self.ana.id for d in avisos))
        n = len(avisos)
        pt.recalcular(self.caddi)
        self.assertEqual(len(avisos), n)  # não repete
        # sinais antigos saem da conta; descadastro zera
        Envio.objects.filter(pessoa=self.bia).update(aberto_em=agora - timedelta(days=60))
        from marketing.models import Supressao

        Supressao.objects.create(empresa=self.caddi, email=self.ana.email.lower(), motivo=Supressao.Motivo.DESCADASTRO)
        pt.recalcular(self.caddi)
        self.ana.refresh_from_db()
        self.bia.refresh_from_db()
        self.assertEqual((self.ana.pontuacao, self.bia.pontuacao), (0, 0))

    def test_formulario_e_visita_a_proposta_contam(self):
        from contatos.servicos import registrar_atividade
        from marketing import pontuacao as pt

        registrar_atividade(self.caddi, titulo="Novo lead", tipo="contato", modulo="leads", pessoa_id=self.bia.id)
        pt.recalcular(self.caddi)
        self.bia.refresh_from_db()
        self.assertEqual(self.bia.pontuacao, 20)
        from unittest import mock

        with mock.patch("marketing.pontuacao.consultar", return_value={self.org.id: 2}):
            pt.recalcular(self.caddi)
        self.org.refresh_from_db()
        self.assertEqual(self.org.pontuacao, 30)

    def test_tela_pesos_e_meu_dia(self):
        from marketing.models import AjustesPontuacao

        self.envio(self.ana, clicado_em=timezone.now(), respondido_em=timezone.now())
        Pessoa.objects.filter(pk=self.ana.pk).update(dono=self.admin)
        self.login()
        self.client.post("/admin/marketing/leads-quentes/ajustar", {"peso_clique": "30", "peso_resposta": "25",
                                                                     "quente": "50", "morno": "20", "janela_dias": "30"})
        a = AjustesPontuacao.objects.get(empresa=self.caddi)
        self.assertEqual(a.pesos["clique"], 30)
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.pontuacao, 55)
        r = self.client.get("/admin/marketing/leads-quentes")
        self.assertContains(r, "Ana Souza")
        self.assertContains(r, "Respondeu um e-mail")
        self.assertContains(self.client.get("/admin/meu-dia"), "Seus leads quentes")
        self.assertContains(self.client.get(f"/admin/contatos/pessoas/{self.ana.id}"), "55 pts")

    def test_automacao_lead_quente_cria_tarefa_para_o_dono(self):
        from agenda.models import Tarefa
        from automacoes.models import Regra
        from marketing import pontuacao as pt

        Pessoa.objects.filter(pk=self.ana.pk).update(dono=self.admin)
        Regra.objects.create(empresa=self.caddi, nome="Quente", gatilho="lead_quente",
                             acoes=[{"tipo": "tarefa", "titulo": "Ligar: {titulo}", "tarefa": "ligar", "em_dias": 0}])
        agora = timezone.now()
        self.envio(self.ana, clicado_em=agora, respondido_em=agora, aberto_em=agora)
        self.envio(self.ana, clicado_em=agora)
        pt.recalcular(self.caddi)
        t = Tarefa.objects.get(titulo="Ligar: Ana Souza")
        self.assertEqual(t.responsavel_id, self.admin.pk)


class RetornoTest(Comum):
    def setUp(self):
        super().setUp()
        from comercial import servicos

        self.funil = servicos.criar_funil(self.caddi, "Vendas", "Vendas e Negociações")
        self.etapa = self.funil.etapas.first()
        self.login()

    def negocio(self, **kw):
        from comercial.models import Negocio

        return Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=self.etapa, responsavel=self.admin,
                                      **kw)

    def test_ultimo_toque_e_origem(self):
        from marketing import retorno as rt

        agora = timezone.now()
        c1 = Campanha.objects.create(empresa=self.caddi, nome="Janeiro", status=StatusCampanha.ENVIADA)
        c2 = Campanha.objects.create(empresa=self.caddi, nome="Fevereiro", status=StatusCampanha.ENVIADA)
        Envio.objects.create(empresa=self.caddi, campanha=c1, pessoa=self.ana, contato=self.org, email="a1@x.com",
                             token="r1", estado="enviado", enviado_em=agora - timedelta(days=20),
                             aberto_em=agora - timedelta(days=20))
        Envio.objects.create(empresa=self.caddi, campanha=c2, pessoa=self.ana, contato=self.org, email="a2@x.com",
                             token="r2", estado="enviado", enviado_em=agora - timedelta(days=5),
                             clicado_em=agora - timedelta(days=5))
        # Bia recebeu mas não abriu: não conta
        Envio.objects.create(empresa=self.caddi, campanha=c1, pessoa=self.bia, email="b@x.com", token="r3",
                             estado="enviado", enviado_em=agora - timedelta(days=20))
        self.org.origem = "Landing page: Câmeras"
        self.org.save()
        self.negocio(titulo="Câmeras ACME", contato=self.org, status="ganho", valor_unico=5000, fechado_em=agora)
        self.negocio(titulo="Da Bia", pessoa=self.bia, valor_mensal=300)
        r = rt.por_campanha(self.caddi, agora - timedelta(days=30))
        self.assertEqual([x["campanha"].nome for x in r], ["Fevereiro"])  # o último toque leva
        self.assertEqual((r[0]["ganhos"], r[0]["valor_ganho"]), (1, 5000.0))
        o = {x["origem"]: x for x in rt.por_origem(self.caddi, agora - timedelta(days=30))}
        self.assertEqual(o["Landing page: Câmeras"]["valor_ganho"], 5000.0)
        self.assertIn("Sem origem informada", o)
        pg = self.client.get("/admin/marketing/retorno")
        self.assertContains(pg, "Fevereiro")
        self.assertContains(pg, "Landing page: Câmeras")
        self.assertContains(pg, "Câmeras ACME")


class LandingTest(Comum):
    def setUp(self):
        super().setUp()
        from leads.models import FormularioCaptura

        self.fm = FormularioCaptura.objects.create(empresa=self.caddi, nome="Site", campos=["nome", "email", "celular"],
                                                   obrigatorios=["email"], responsavel=self.admin)
        self.login()

    def salvar(self, pid="nova", **kw):
        dados = {"nome": "Câmeras jan", "titulo": "Câmeras para condomínio em 48 horas", "subtitulo": "Sem obra.",
                 "destaques": "Monitoramento 24h\nSem custo de instalação\n\n", "formulario": self.fm.id,
                 "estilo": "escuro", "publicada": "1"}
        dados.update(kw)
        return self.client.post(f"/admin/leads/landing/{pid}", dados)

    def test_criar_publicar_visitar_e_converter(self):
        from contatos.models import Pessoa as P
        from leads.models import PaginaCaptura

        self.salvar()
        p = PaginaCaptura.objects.get()
        self.assertEqual(p.slug, "cameras-para-condominio-em-48-horas")
        self.assertEqual(p.destaques, ["Monitoramento 24h", "Sem custo de instalação"])
        self.client = self.client_class()
        r = self.client.get(f"/lp/{p.slug}?utm_source=instagram&utm_campaign=jan")
        self.assertContains(r, "Câmeras para condomínio em 48 horas")
        self.assertContains(r, "Monitoramento 24h")
        self.assertContains(r, 'name="utm_source" value="instagram"')
        self.client.get(f"/lp/{p.slug}")  # mesma pessoa: conta uma visita só
        r = self.client.post(f"/lp/{p.slug}", {"nome": "Carla", "email": "carla@cond.com", "utm_source": "instagram",
                                               "consentimento": "1"})
        self.assertContains(r, "Obrigado!")
        p.refresh_from_db()
        self.assertEqual((p.visitas, p.conversoes), (1, 1))
        carla = P.objects.get(email="carla@cond.com")
        self.assertEqual(carla.origem, "Landing page: Câmeras jan")
        self.assertTrue(carla.aceita_marketing)
        from contatos.models import Atividade

        self.assertIn("instagram", Atividade.objects.filter(pessoa=carla).first().texto)
        # isca para robôs: não cria lead
        self.client.post(f"/lp/{p.slug}", {"email": "robo@x.com", "site_url": "http://spam"})
        self.assertFalse(P.objects.filter(email="robo@x.com").exists())

    def test_rascunho_so_na_previa_da_equipe(self):
        from leads.models import PaginaCaptura

        self.salvar(publicada="")
        p = PaginaCaptura.objects.get()
        self.assertContains(self.client.get(f"/lp/{p.slug}?previa=1"), "Prévia")
        self.client = self.client_class()
        self.assertEqual(self.client.get(f"/lp/{p.slug}?previa=1").status_code, 404)
        self.assertEqual(self.client.get(f"/lp/{p.slug}").status_code, 404)

    def test_validacoes_e_endereco(self):
        from leads.models import PaginaCaptura

        r = self.salvar(formulario="")
        self.assertContains(r, "Escolha o formulário antes de publicar")
        self.salvar(slug="Minha Página!")
        p = PaginaCaptura.objects.get()
        self.assertEqual(p.slug, "minha-pagina")
        r = self.salvar(slug="minha-pagina", nome="Outra")
        self.assertContains(r, "Esse endereço já está em uso")
        self.assertContains(self.client.get("/admin/leads/landing"), "Câmeras jan")

    def test_imagem_so_de_verdade(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from leads.models import PaginaCaptura

        r = self.salvar(imagem=SimpleUploadedFile("x.png", b"<script>alert(1)</script>", content_type="image/png"))
        self.assertContains(r, "Use uma imagem PNG")
        png = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4"
               b"\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
        self.salvar(imagem=SimpleUploadedFile("x.png", png, content_type="image/png"))
        self.assertTrue(PaginaCaptura.objects.get().imagem.startswith("/uploads/"))
