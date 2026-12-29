"""Automações: gatilhos de evento e de tempo, condições, ações, uma vez por caso, sem laço, telas e proteção."""

from datetime import timedelta

from django.utils import timezone

from agenda.models import Tarefa
from automacoes.models import Ajustes, Execucao, Regra
from automacoes.motor import varrer_empresa
from comercial import servicos as sv
from comercial.models import Negocio, Status
from contatos.models import Atividade, Contato, Etiqueta, Pessoa
from marketing import cadencias as cd
from marketing.models import Cadencia, ModeloEmail, Passo
from nucleo.models import Empresa
from painel.tests.test_login import Base


class Comum(Base):
    def setUp(self):
        super().setUp()
        self.vend = self.vendedor()
        self.funil = sv.criar_funil(self.caddi, "Vendas", "Vendas e Negociações")
        self.etapas = {e.nome: e for e in self.funil.etapas.all()}
        self.org = Contato.objects.create(empresa=self.caddi, organizacao="ACME", email="geral@acme.com")
        self.n = Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=self.etapas["Novo lead"],
                                        titulo="Servidor ACME", responsavel=self.vend, contato=self.org,
                                        valor_mensal=1000)

    def regra(self, gatilho, acoes, **params):
        return Regra.objects.create(empresa=self.caddi, nome=f"R {gatilho}", gatilho=gatilho, params=params,
                                    acoes=acoes, criado_por=self.admin)


class EventosTest(Comum):
    def test_ganho_cria_tarefa_e_etiqueta(self):
        self.regra("negocio_ganho", [{"tipo": "tarefa", "titulo": "Onboarding {titulo}", "tarefa": "ligar", "em_dias": 1},
                                     {"tipo": "etiqueta", "etiqueta": "Cliente"}])
        sv.mover(self.n, self.etapas["Ganho"])
        t = Tarefa.objects.get(titulo="Onboarding Servidor ACME")
        self.assertEqual(t.responsavel, self.vend)
        self.assertEqual(t.registro_id, self.n.id)
        self.assertGreater(t.prazo, timezone.now())
        self.assertTrue(self.org.etiquetas.filter(nome="Cliente").exists())
        ex = Execucao.objects.get()
        self.assertTrue(ex.ok)

    def test_condicao_de_etapa_e_valor(self):
        self.regra("negocio_etapa", [{"tipo": "nota", "texto": "Entrou em {etapa}"}],
                   etapa_id=self.etapas["Proposta enviada"].id, valor_min=5000)
        sv.mover(self.n, self.etapas["Proposta enviada"])
        self.assertFalse(Execucao.objects.exists())  # valor 1000 < 5000
        Regra.objects.update(params={"etapa_id": self.etapas["Proposta enviada"].id})
        sv.mover(self.n, self.etapas["Novo lead"])
        self.assertFalse(Execucao.objects.exists())  # outra etapa
        sv.mover(self.n, self.etapas["Proposta enviada"])
        self.assertTrue(Atividade.objects.filter(texto="Entrou em Proposta enviada").exists())

    def test_mover_por_gatilho_sem_laco(self):
        a, b = self.etapas["Novo lead"], self.etapas["Proposta enviada"]
        # A → B e B → A: a cadeia para sem repetir a própria regra
        self.regra("negocio_etapa", [{"tipo": "mover", "etapa_id": a.id}], etapa_id=b.id)
        self.regra("negocio_etapa", [{"tipo": "mover", "etapa_id": b.id}], etapa_id=a.id)
        sv.mover(self.n, b)
        self.assertLessEqual(Execucao.objects.count(), 3)

    def test_pausada_e_outra_empresa_nao_rodam(self):
        r = self.regra("negocio_ganho", [{"tipo": "nota", "texto": "x"}])
        r.ativa = False
        r.save()
        kolp = Empresa.objects.get(slug="kolp")
        Regra.objects.create(empresa=kolp, nome="K", gatilho="negocio_ganho", acoes=[{"tipo": "nota", "texto": "k"}])
        sv.mover(self.n, self.etapas["Ganho"])
        self.assertFalse(Execucao.objects.exists())

    def test_acao_que_falha_fica_no_historico(self):
        self.regra("negocio_ganho", [{"tipo": "cadencia", "cadencia_id": "naoexiste"}, {"tipo": "nota", "texto": "ok"}])
        sv.mover(self.n, self.etapas["Ganho"])
        ex = Execucao.objects.get()
        self.assertFalse(ex.ok)
        self.assertIn("não feito", ex.resumo)
        self.assertTrue(Atividade.objects.filter(texto="ok").exists())


class TempoTest(Comum):
    def test_negocio_parado_uma_vez_por_parada(self):
        self.regra("negocio_parado", [{"tipo": "tarefa", "titulo": "Retomar {titulo}", "tarefa": "ligar"}], dias=5)
        Negocio.objects.filter(pk=self.n.pk).update(ultima_atividade_em=timezone.now() - timedelta(days=6))
        self.assertEqual(varrer_empresa(self.caddi), 1)
        self.assertEqual(varrer_empresa(self.caddi), 0)  # mesma parada não repete
        self.assertEqual(Tarefa.objects.filter(titulo="Retomar Servidor ACME").count(), 1)
        Negocio.objects.filter(pk=self.n.pk).update(ultima_atividade_em=timezone.now() - timedelta(days=8))
        Tarefa.objects.update(concluida_em=timezone.now())
        self.assertEqual(varrer_empresa(self.caddi), 1)  # nova parada, novo aviso

    def test_fechamento_proximo(self):
        self.regra("fechamento_proximo", [{"tipo": "tarefa", "titulo": "Fechar até {prazo}"}], dias=3)
        Negocio.objects.filter(pk=self.n.pk).update(previsao_fechamento=timezone.localdate() + timedelta(days=2))
        varrer_empresa(self.caddi)
        prazo = (timezone.localdate() + timedelta(days=2)).strftime("%d/%m/%Y")
        self.assertTrue(Tarefa.objects.filter(titulo=f"Fechar até {prazo}").exists())

    def test_ganho_nao_conta_como_parado(self):
        self.regra("negocio_parado", [{"tipo": "nota", "texto": "x"}], dias=1)
        Negocio.objects.filter(pk=self.n.pk).update(status=Status.GANHO,
                                                    ultima_atividade_em=timezone.now() - timedelta(days=9))
        self.assertEqual(varrer_empresa(self.caddi), 0)


class ProtecaoTest(Comum):
    def setUp(self):
        super().setUp()
        modelo = ModeloEmail.objects.create(empresa=self.caddi, nome="M", assunto="Oi", blocos=[])
        self.pros = Cadencia.objects.create(empresa=self.caddi, nome="Prospecção")
        self.pos = Cadencia.objects.create(empresa=self.caddi, nome="Pós-venda", publico="clientes")
        for c in (self.pros, self.pos):
            Passo.objects.create(cadencia=c, ordem=0, tipo="tarefa", tarefa_tipo="ligar", tarefa_titulo="Ligar")
        self.ana = Pessoa.objects.create(empresa=self.caddi, nome="Ana", organizacao=self.org)
        self.assertTrue(modelo)

    def test_cliente_nao_entra_em_prospeccao(self):
        self.assertIsNotNone(cd.inscrever(self.pros, pessoa=self.ana)[0])  # ainda não é cliente
        sv.mover(self.n, self.etapas["Ganho"])
        outra = Pessoa.objects.create(empresa=self.caddi, nome="Caio", organizacao=self.org)
        i, problema = cd.inscrever(self.pros, pessoa=outra)
        self.assertIsNone(i)
        self.assertIn("já é cliente", problema)
        self.assertIsNotNone(cd.inscrever(self.pos, pessoa=outra)[0])

    def test_so_cliente_entra_na_de_clientes_e_etiqueta_conta(self):
        i, problema = cd.inscrever(self.pos, pessoa=self.ana)
        self.assertIn("ainda não é cliente", problema)
        Ajustes.objects.create(empresa=self.caddi, etiquetas_cliente=["Carteira"])
        self.org.etiquetas.add(Etiqueta.objects.create(empresa=self.caddi, nome="carteira"))
        self.assertIsNotNone(cd.inscrever(self.pos, pessoa=self.ana)[0])

    def test_desligar_protecao(self):
        sv.mover(self.n, self.etapas["Ganho"])
        Ajustes.objects.create(empresa=self.caddi, proteger_clientes=False)
        self.assertIsNotNone(cd.inscrever(self.pros, pessoa=self.ana)[0])


class TelasTest(Comum):
    def test_criar_pelo_modelo_e_listar(self):
        self.login()
        r = self.client.get("/admin/automacoes/nova?modelo=followup")
        self.assertContains(r, "Follow-up de proposta")
        r = self.client.post("/admin/automacoes/nova", {
            "nome": "Parado", "ativa": "1", "gatilho": "negocio_parado", "dias": "4",
            "etapa_id": self.etapas["Proposta enviada"].id, "a0_tipo": "tarefa", "a0_titulo": "Ligar {titulo}",
            "a0_tarefa": "ligar", "a0_em_dias": "0", "a1_tipo": "mover", "a1_etapa_id": "outra-empresa"})
        self.assertContains(r, "Escolha a etapa")  # etapa que não é da empresa
        r = self.client.post("/admin/automacoes/nova", {
            "nome": "Parado", "ativa": "1", "gatilho": "negocio_parado", "dias": "4",
            "etapa_id": self.etapas["Proposta enviada"].id, "a0_tipo": "tarefa", "a0_titulo": "Ligar {titulo}",
            "a0_tarefa": "ligar", "a0_em_dias": "0"})
        self.assertRedirects(r, "/admin/automacoes", fetch_redirect_response=False)
        regra = Regra.objects.get(nome="Parado")
        self.assertEqual(regra.params, {"dias": 4, "etapa_id": self.etapas["Proposta enviada"].id, "funil_id": self.funil.id})
        for url in ("/admin/automacoes", "/admin/automacoes/painel", "/admin/automacoes/historico",
                    "/admin/automacoes/protecao", f"/admin/automacoes/{regra.id}"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get("/admin/automacoes"), "Quando</b> negócio parado há 4 dias")

    def test_vendedor_nao_ve_e_outra_empresa_404(self):
        kolp = Empresa.objects.get(slug="kolp")
        r = Regra.objects.create(empresa=kolp, nome="K", gatilho="negocio_ganho", acoes=[])
        self.login()
        self.assertEqual(self.client.get(f"/admin/automacoes/{r.id}").status_code, 404)
        self.client.post("/logout")
        self.login(email="vend@x.com")
        self.assertNotEqual(self.client.get("/admin/automacoes").status_code, 200)
