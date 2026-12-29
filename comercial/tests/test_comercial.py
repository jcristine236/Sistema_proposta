"""Comercial: funis, kanban, mover (regras), negócio, itens, visibilidade, lista, relatórios; Agenda e Meu dia."""

import json
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from agenda.models import Compromisso, Tarefa
from comercial import servicos as sv
from comercial.models import Etapa, Funil, MotivoPerda, MudancaEtapa, Negocio, Status
from contatos.models import Atividade, CampoPersonalizado, Contato, Pessoa
from nucleo.models import Empresa, Equipe, Membro, Usuario
from nucleo.permissoes import PERFIS
from painel.tests.test_login import SENHA, Base
from propostas.models import Produto


def jpost(client, url, corpo):
    return client.post(url, json.dumps(corpo), content_type="application/json")


class Comum(Base):
    def setUp(self):
        super().setUp()
        self.vend = self.vendedor()
        self.login(email="vend@x.com")
        self.funil = sv.criar_funil(self.caddi, "Vendas", "Vendas e Negociações")
        self.etapas = {e.nome: e for e in self.funil.etapas.all()}

    def negocio(self, **extra):
        dados = {"empresa": self.caddi, "funil": self.funil, "etapa": self.etapas["Novo lead"], "titulo": "Servidor ACME",
                 "responsavel": self.vend, **extra}
        return Negocio.objects.create(**dados)


class FunilTest(Comum):
    def test_primeiro_acesso_cria_funil_e_motivos(self):
        Funil.objects.all().delete()
        r = self.client.get("/admin/comercial")
        f = Funil.objects.get(empresa=self.caddi)
        self.assertRedirects(r, f"/admin/comercial/funis/{f.id}", fetch_redirect_response=False)
        self.assertEqual(f.etapas.count(), 7)
        self.assertTrue(MotivoPerda.objects.filter(empresa=self.caddi, nome="Preço").exists())

    def test_kanban_mostra_colunas_cores_e_totais(self):
        self.negocio(valor_mensal=Decimal("1500"))
        self.negocio(titulo="Outro", etapa=self.etapas["Qualificação"], valor_unico=Decimal("300"))
        r = self.client.get(f"/admin/comercial/funis/{self.funil.id}")
        self.assertContains(r, "--cor:#2563eb")
        self.assertContains(r, "Servidor ACME")
        self.assertContains(r, "1.500,00")
        self.assertContains(r, "2 negócio(s) em andamento")

    def test_funil_de_outra_empresa_404(self):
        kolp = sv.criar_funil(Empresa.objects.get(slug="kolp"), "K")
        self.assertEqual(self.client.get(f"/admin/comercial/funis/{kolp.id}").status_code, 404)

    def test_criar_pelo_kanban_com_cliente_novo(self):
        self.client.post("/admin/comercial/negocios/novo", {"etapa": self.etapas["Novo lead"].id, "novo_contato": "Padaria Sol",
                                                            "nova_pessoa": "Seu Zé", "valor_mensal": "1.200,50"})
        n = Negocio.objects.get()
        self.assertEqual((n.titulo, n.contato.organizacao, n.pessoa.nome, n.valor_mensal, n.responsavel),
                         ("Padaria Sol", "Padaria Sol", "Seu Zé", Decimal("1200.50"), self.vend))
        self.assertEqual(n.pessoa.organizacao, n.contato)
        self.assertTrue(Atividade.objects.filter(contato=n.contato, registro_id=n.id).exists())


class MoverTest(Comum):
    def test_arrastar_registra_historico_e_ordem(self):
        a, b = self.negocio(), self.negocio(titulo="B", etapa=self.etapas["Qualificação"])
        r = jpost(self.client, f"/admin/comercial/negocios/{a.id}/mover",
                  {"etapa": self.etapas["Qualificação"].id, "ordem": [a.id, b.id]})
        self.assertEqual(r.json(), {"ok": True, "status": "aberto"})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.etapa.nome, a.posicao, b.posicao), ("Qualificação", 0, 1))
        m = MudancaEtapa.objects.get(negocio=a)
        self.assertEqual((m.de_nome, m.para_nome, m.usuario), ("Novo lead", "Qualificação", self.vend))

    def test_perdido_exige_motivo(self):
        n = self.negocio()
        perdido = self.etapas["Perdido"]
        r = jpost(self.client, f"/admin/comercial/negocios/{n.id}/mover", {"etapa": perdido.id})
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["precisaMotivo"])
        r = jpost(self.client, f"/admin/comercial/negocios/{n.id}/mover", {"etapa": perdido.id, "motivo": "Preço"})
        n.refresh_from_db()
        self.assertEqual((n.status, n.motivo_perda), (Status.PERDIDO, "Preço"))
        self.assertIsNotNone(n.fechado_em)

    def test_campos_exigidos_pela_etapa(self):
        etapa = self.etapas["Proposta enviada"]
        CampoPersonalizado.objects.create(empresa=self.caddi, entidade="negocio", funil_id=self.funil.id, chave="usuarios",
                                          rotulo="Nº de usuários", tipo="numero")
        etapa.exige = ["valor", "usuarios"]
        etapa.save()
        n = self.negocio()
        r = jpost(self.client, f"/admin/comercial/negocios/{n.id}/mover", {"etapa": etapa.id})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["faltam"], ["Valor (mensal ou único)", "Nº de usuários"])
        n.valor_mensal, n.campos = Decimal("10"), {"usuarios": 5}
        n.save()
        self.assertEqual(jpost(self.client, f"/admin/comercial/negocios/{n.id}/mover", {"etapa": etapa.id}).status_code, 200)

    def test_ganho_e_reabrir(self):
        n = self.negocio()
        self.client.post(f"/admin/comercial/negocios/{n.id}/etapa", {"etapa": self.etapas["Ganho"].id})
        n.refresh_from_db()
        self.assertEqual(n.status, Status.GANHO)
        self.client.post(f"/admin/comercial/negocios/{n.id}/reabrir")
        n.refresh_from_db()
        self.assertEqual((n.status, n.etapa.nome), (Status.ABERTO, "Negociação"))

    def test_mover_para_outro_funil(self):
        outro = sv.criar_funil(self.caddi, "Follow", "Follow-up")
        n = self.negocio()
        jpost(self.client, f"/admin/comercial/negocios/{n.id}/mover", {"etapa": outro.etapas.first().id})
        n.refresh_from_db()
        self.assertEqual(n.funil, outro)
        self.assertEqual(n.mudancas.count(), 1)

    def test_leitura_nao_move(self):
        n = self.negocio()
        self.client.logout()
        u = Usuario.objects.create_user("l@x.com", SENHA, nome="L", permissoes=PERFIS["leitura"]["permissoes"])
        Membro.objects.create(usuario=u, empresa=self.caddi)
        self.login(email="l@x.com")
        r = jpost(self.client, f"/admin/comercial/negocios/{n.id}/mover", {"etapa": self.etapas["Qualificação"].id})
        self.assertEqual(r.status_code, 403)


class VisibilidadeTest(Comum):
    def test_vendedor_ve_so_os_seus_e_equipe(self):
        colega = Usuario.objects.create_user("col@x.com", SENHA, nome="Col", permissoes=PERFIS["vendedor"]["permissoes"])
        Membro.objects.create(usuario=colega, empresa=self.caddi)
        do_colega = self.negocio(titulo="Do colega", responsavel=colega)
        self.negocio(titulo="Meu")
        html = self.client.get(f"/admin/comercial/funis/{self.funil.id}").content.decode()
        self.assertIn("Meu", html)
        self.assertNotIn("Do colega", html)
        self.assertEqual(self.client.get(f"/admin/comercial/negocios/{do_colega.id}").status_code, 404)
        time = Equipe.objects.create(empresa=self.caddi, nome="T")
        time.membros.add(self.vend, colega)
        self.vend.permissoes = {**self.vend.permissoes, "escopo": {"negocios": "equipe"}}
        self.vend.save()
        self.assertContains(self.client.get(f"/admin/comercial/funis/{self.funil.id}"), "Do colega")


class NegocioTest(Comum):
    def test_editar_com_campos_do_funil(self):
        CampoPersonalizado.objects.create(empresa=self.caddi, entidade="negocio", funil_id=self.funil.id, chave="usuarios",
                                          rotulo="Nº de usuários", tipo="numero", obrigatorio=True)
        n = self.negocio()
        url = f"/admin/comercial/negocios/{n.id}"
        self.assertContains(self.client.get(url), "Nº de usuários")
        self.assertContains(self.client.post(url, {"titulo": "X"}), "Preencha o campo Nº de usuários.")
        c = Contato.objects.create(empresa=self.caddi, organizacao="ACME")
        r = self.client.post(url, {"titulo": "Servidor ACME 2", "campo_usuarios": "12", "valor_mensal": "2.500",
                                   "contato_id": c.id, "previsao_fechamento": "2027-01-15"})
        self.assertContains(r, "Negócio salvo.")
        n.refresh_from_db()
        self.assertEqual((n.titulo, n.campos, n.valor_mensal, n.contato), ("Servidor ACME 2", {"usuarios": 12.0},
                                                                           Decimal("2500.00"), c))

    def test_itens_do_catalogo_somam_valor(self):
        p = Produto.objects.create(empresa=self.caddi, categoria="planos", nome="Plano Pro", preco=Decimal("100"))
        n = self.negocio()
        url = f"/admin/comercial/negocios/{n.id}"
        self.client.post(f"{url}/item", {"produto_id": p.id, "quantidade": "3", "desconto": "10"})
        self.client.post(f"{url}/item", {"nome": "Instalação", "preco": "500", "recorrencia": "UNICO"})
        n.refresh_from_db()
        self.assertEqual((n.valor_mensal, n.valor_unico), (Decimal("270.00"), Decimal("500.00")))
        self.assertContains(self.client.get(url), "Plano Pro")

    def test_buscar_e_cadastrar_produto_na_oportunidade(self):
        Produto.objects.create(empresa=self.caddi, categoria="planos", nome="Plano Pro", preco=Decimal("100"))
        n = self.negocio()
        url = f"/admin/comercial/negocios/{n.id}"
        r = self.client.get(url)
        self.assertContains(r, 'list="lista-produtos"')
        self.assertContains(r, "Cadastrar como novo produto/serviço")
        self.client.post(f"{url}/item", {"nome": "plano pro", "quantidade": "2"})  # achou pelo nome digitado
        self.client.post(f"{url}/item", {"nome": "Consultoria", "preco": "800", "recorrencia": "UNICO",
                                         "salvar_catalogo": "1", "categoria": "serviços"})
        novo = Produto.objects.get(empresa=self.caddi, nome="Consultoria")
        self.assertEqual((novo.preco, novo.recorrencia, novo.categoria), (Decimal("800.00"), "UNICO", "serviços"))
        self.assertEqual(list(n.itens.order_by("ordem").values_list("produto_id", flat=True)),
                         [Produto.objects.get(nome="Plano Pro").id, novo.id])
        n.refresh_from_db()
        self.assertEqual((n.valor_mensal, n.valor_unico), (Decimal("200.00"), Decimal("800.00")))
        self.assertContains(self.client.get("/admin/comercial/produtos"), "Consultoria")

    def test_catalogo_some_sem_o_modulo_propostas(self):
        Produto.objects.create(empresa=self.caddi, categoria="planos", nome="Plano Oculto", preco=Decimal("1"))
        self.caddi.modulos = ["comercial"]
        self.caddi.save()
        n = self.negocio()
        r = self.client.get(f"/admin/comercial/negocios/{n.id}")
        self.assertNotContains(r, "Plano Oculto")
        self.assertNotContains(r, "Gerar proposta")

    def test_nota_e_tarefa_tiram_o_esfriando(self):
        n = self.negocio()
        Negocio.objects.filter(id=n.id).update(ultima_atividade_em=timezone.now() - timedelta(days=10))
        n.refresh_from_db()
        self.assertTrue(sv.esfriando(n))
        self.assertIn(n, Negocio.objects.filter(sv.q_esfriando()))
        url = f"/admin/comercial/negocios/{n.id}"
        self.client.post("/admin/agenda/tarefas", {"titulo": "Ligar", "data": timezone.localdate().isoformat(),
                                                   "modulo": "comercial", "registro_id": n.id, "voltar": url})
        n.refresh_from_db()
        self.assertFalse(sv.esfriando(n))
        t = Tarefa.objects.get()
        self.assertEqual((t.responsavel, t.registro_id, t.dia_todo), (self.vend, n.id, True))

    def test_filtros_rapidos(self):
        sem = self.negocio(titulo="Sem ação")
        com = self.negocio(titulo="Com ação")
        Tarefa.objects.create(empresa=self.caddi, titulo="t", prazo=timezone.now() + timedelta(days=1),
                              responsavel=self.vend, modulo="comercial", registro_id=com.id)
        html = self.client.get(f"/admin/comercial/funis/{self.funil.id}?filtro=sem_acao").content.decode()
        self.assertIn(sem.titulo, html)
        self.assertNotIn(com.titulo, html)

    def test_lista_e_csv(self):
        self.negocio(titulo="=HYPERLINK(1)", valor_mensal=Decimal("10"))
        self.assertContains(self.client.get("/admin/comercial/lista"), "HYPERLINK")
        r = self.client.get("/admin/comercial/lista?formato=csv")
        corpo = r.content.decode("utf-8")
        self.assertIn("'=HYPERLINK(1)", corpo)
        self.assertIn("Vendas;Novo lead", corpo)

    def test_relatorios(self):
        n = self.negocio(valor_mensal=Decimal("100"))
        sv.mover(n, self.etapas["Qualificação"], self.vend)
        sv.mover(n, self.etapas["Perdido"], self.vend, motivo="Preço")
        r = self.client.get("/admin/comercial/relatorios")
        self.assertContains(r, "Preço")
        self.assertContains(r, "Conversão por etapa")


class ConfigurarTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_criar_funil_etapa_e_cor(self):
        self.client.post("/admin/comercial/configurar/funil", {"nome": "Nuvem", "modelo": "Prospecção"})
        f = Funil.objects.get(nome="Nuvem")
        self.assertEqual(f.etapas.count(), 5)
        self.client.post(f"/admin/comercial/configurar/funis/{f.id}/etapa",
                         {"nome": "Demo", "cor": "#db2777", "probabilidade": "150", "tipo": "aberta", "dias_esfriar": "4",
                          "exige": ["valor", "inventado"]})
        e = Etapa.objects.get(nome="Demo")
        self.assertEqual((e.cor, e.probabilidade, e.dias_esfriar, e.exige), ("#db2777", 100, 4, ["valor"]))
        # nova etapa aberta entra antes das de ganho/perda
        self.assertEqual([x.tipo for x in f.etapas.all()][-2:], ["ganho", "perdido"])
        self.client.post(f"/admin/comercial/configurar/funis/{f.id}/etapa", {"id": e.id, "nome": "Demo", "cor": "javascript:"})
        e.refresh_from_db()
        self.assertEqual(e.cor, "#db2777")

    def test_etapas_na_ordem_mesmo_com_negocios(self):
        f = sv.criar_funil(self.caddi, "Ordem", "Vendas e Negociações")
        for e in f.etapas.all()[2:]:
            Negocio.objects.create(empresa=self.caddi, funil=f, etapa=e, titulo="x", responsavel=self.admin)
        r = self.client.get(f"/admin/comercial/configurar?funil={f.id}")
        self.assertEqual([e.id for e in r.context["etapas"]], list(f.etapas.values_list("id", flat=True)))

    def test_nao_exclui_etapa_com_negocios(self):
        f = sv.criar_funil(self.caddi, "F", "Follow-up")
        e = f.etapas.first()
        Negocio.objects.create(empresa=self.caddi, funil=f, etapa=e, titulo="x", responsavel=self.admin)
        r = self.client.post(f"/admin/comercial/configurar/funis/{f.id}/etapas/{e.id}/excluir")
        self.assertContains(r, "tem negócios")
        self.assertTrue(Etapa.objects.filter(id=e.id).exists())

    def test_vendedor_nao_configura(self):
        self.client.logout()
        self.vendedor()
        self.login(email="vend@x.com")
        self.assertRedirects(self.client.get("/admin/comercial/configurar"), "/admin/sem-permissao",
                             fetch_redirect_response=False)


class AgendaMeuDiaTest(Comum):
    def test_concluir_com_proxima_acao(self):
        n = self.negocio()
        t = Tarefa.objects.create(empresa=self.caddi, titulo="Ligar", prazo=timezone.now(), responsavel=self.vend,
                                  modulo="comercial", registro_id=n.id)
        amanha = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.client.post(f"/admin/agenda/tarefas/{t.id}/concluir", {
            "resultado": "Pediu proposta", "titulo_prox": "Enviar proposta", "data_prox": amanha, "hora_prox": "10:00",
            "modulo": "comercial", "registro_id": n.id, "voltar": "/admin/meu-dia"})
        t.refresh_from_db()
        self.assertIsNotNone(t.concluida_em)
        prox = Tarefa.objects.get(concluida_em__isnull=True)
        self.assertEqual((prox.titulo, prox.registro_id, timezone.localtime(prox.prazo).hour), ("Enviar proposta", n.id, 10))
        self.assertTrue(Atividade.objects.filter(registro_id=n.id, titulo="Tarefa concluída: Ligar").exists())

    def test_nao_mexe_em_tarefa_de_outro(self):
        outro = Usuario.objects.create_user("o@x.com", SENHA, nome="O", permissoes=PERFIS["vendedor"]["permissoes"])
        t = Tarefa.objects.create(empresa=self.caddi, titulo="Dele", prazo=timezone.now(), responsavel=outro)
        self.assertEqual(self.client.post(f"/admin/agenda/tarefas/{t.id}/concluir").status_code, 404)

    def test_registro_de_outra_empresa_recusado(self):
        kolp = Empresa.objects.get(slug="kolp")
        f = sv.criar_funil(kolp, "K")
        n = Negocio.objects.create(empresa=kolp, funil=f, etapa=f.etapas.first(), titulo="K", responsavel=self.vend)
        self.client.post("/admin/agenda/tarefas", {"titulo": "x", "data": "2027-01-01", "modulo": "comercial",
                                                   "registro_id": n.id})
        self.assertFalse(Tarefa.objects.exists())

    def test_meu_dia(self):
        hoje = timezone.now()
        p = Pessoa.objects.create(empresa=self.caddi, nome="Lia")
        Tarefa.objects.create(empresa=self.caddi, titulo="Atrasada", prazo=hoje - timedelta(days=2), responsavel=self.vend)
        Tarefa.objects.create(empresa=self.caddi, titulo="De hoje", prazo=hoje, responsavel=self.vend, pessoa=p)
        Compromisso.objects.create(empresa=self.caddi, titulo="Reunião ACME", inicio=hoje, responsavel=self.vend)
        frio = self.negocio(titulo="Negócio frio")
        Negocio.objects.filter(id=frio.id).update(ultima_atividade_em=hoje - timedelta(days=30))
        r = self.client.get("/admin/meu-dia")
        for texto in ("Atrasada", "De hoje", "Lia", "Reunião ACME", "Esfriando", "Negócio frio", "Sem próxima ação"):
            self.assertContains(r, texto)

    def test_meu_dia_sem_comercial(self):
        self.caddi.modulos = ["propostas"]
        self.caddi.save()
        self.negocio(titulo="Invisível")
        r = self.client.get("/admin/meu-dia")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Invisível")


class PainelComercialTest(Comum):
    def kpi(self, html, rotulo):
        import re
        m = re.search(r"<small>" + re.escape(rotulo) + r'</small>\s*<div class="kpi2-linha"><b>([^<]*)</b>', html)
        return m and m.group(1)

    def test_indicadores(self):
        agora = timezone.now()
        g = self.negocio(valor_mensal=Decimal("1000"), etapa=self.etapas["Negociação"])
        Negocio.objects.filter(pk=g.pk).update(status=Status.GANHO, fechado_em=agora,
                                                criado_em=agora - timedelta(days=10))
        p = self.negocio(titulo="Perdido")
        Negocio.objects.filter(pk=p.pk).update(status=Status.PERDIDO, fechado_em=agora, motivo_perda="Preço")
        self.negocio(titulo="Aberto", valor_mensal=Decimal("500"))
        html = self.client.get("/admin/comercial/painel").content.decode()
        self.assertEqual(self.kpi(html, "Negócios novos"), "3")
        self.assertEqual(self.kpi(html, "Taxa de ganho"), "50%")
        self.assertIn("1.000,00", self.kpi(html, "Receita ganha (mensal)"))
        self.assertIn("500,00", self.kpi(html, "Pipeline em aberto"))
        self.assertEqual(self.kpi(html, "Ciclo de venda"), "10 dias")
        self.assertIn("Pipeline por etapa · Vendas<", html)
        self.assertIn("Preço", html)  # motivos de perda

    def test_so_ve_os_proprios_negocios(self):
        outro = Usuario.objects.create_user("o@x.com", SENHA, nome="Outro", permissoes=PERFIS["vendedor"]["permissoes"])
        Membro.objects.create(usuario=outro, empresa=self.caddi)
        self.negocio(responsavel=outro)
        self.negocio()
        html = self.client.get("/admin/comercial/painel").content.decode()
        self.assertEqual(self.kpi(html, "Negócios novos"), "1")

    def test_modulo_desligado_some_do_inicio(self):
        self.caddi.modulos = ["contatos", "agenda", "propostas"]
        self.caddi.save()
        self.assertEqual(self.client.get("/admin/comercial/painel").status_code, 302)
