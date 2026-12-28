"""Assistente de IA: monta o pedido com o histórico de todos os canais, guarda a sugestão, acha leads parados,
respeita limite e permissões, e leva o texto para a tela de envio (a IA nunca envia sozinha)."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from agenda.models import Tarefa
from assistente import ia, servicos
from assistente.models import ConfigIA, Material, Situacao, Sugestao, TipoMaterial, UsoIA
from assistente.tarefas import varrer
from contatos.models import Contato, Pessoa
from conversas import correio
from conversas.models import Conversa
from fila.models import Trabalho
from fila.trabalhador import executar
from nucleo.models import Usuario
from painel.tests.test_login import Base

RESPOSTA = {
    "leitura": "Lead pediu proposta e sumiu depois do preço.",
    "temperatura": "morno",
    "proximo_passo": "Marcar uma conversa de 15 minutos.",
    "opcoes": [{"titulo": "Direta", "texto": "Oi Ana, conseguiu ver a proposta?", "fontes": []},
               {"titulo": "Consultiva", "texto": "Ana, ficou alguma dúvida sobre [valor]?", "fontes": []}],
    "canal": "whatsapp",
    "enviar_em": "",
    "motivo_horario": "Ela costuma responder no fim da manhã.",
    "sem_material": "",
}


def falsa_resposta(dados=None, stop="end_turn"):
    return SimpleNamespace(
        stop_reason=stop,
        content=[SimpleNamespace(type="thinking", thinking=""),
                 SimpleNamespace(type="text", text=json.dumps(dados or RESPOSTA))],
        usage=SimpleNamespace(input_tokens=1200, output_tokens=300, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0))


def cliente(resposta=None, efeito=None):
    c = mock.MagicMock()
    if efeito is not None:
        c.beta.messages.create.side_effect = efeito
    else:
        c.beta.messages.create.return_value = resposta or falsa_resposta()
    return c


@override_settings(ANTHROPIC_API_KEY="chave-teste", IA_MODELO="modelo-teste", IA_ESFORCO="low")
class AssistenteBase(Base):
    def setUp(self):
        self.admin = Usuario.objects.get(email="admin@propostas.local")
        self.org = Contato.objects.create(empresa=self.caddi, organizacao="Padaria Boa", email="contato@padaria.com")
        self.ana = Pessoa.objects.create(empresa=self.caddi, organizacao=self.org, nome="Ana", cargo="Sócia",
                                         email="ana@padaria.com", celular="11999990000")
        agora = timezone.now()
        self.email = Conversa.objects.create(empresa=self.caddi, canal="email", caixa="vendas@caddi.com",
                                             chave="t1", email="ana@padaria.com", nome="Ana", pessoa=self.ana,
                                             contato=self.org, responsavel=self.admin)
        self.wa = Conversa.objects.create(empresa=self.caddi, canal="whatsapp", caixa="whatsapp",
                                          chave="5511999990000", nome="Ana", pessoa=self.ana, contato=self.org,
                                          responsavel=self.admin)
        self.msg(self.email, "entrada", "Quero uma proposta para 3 lojas.", agora - timedelta(days=6, hours=2))
        self.msg(self.wa, "entrada", "Oi! Vi o e-mail, me manda por aqui", agora - timedelta(days=5, hours=20))
        self.msg(self.wa, "saida", "Claro, segue a proposta: R$ 900/mês.", agora - timedelta(days=5))

    def msg(self, conversa, direcao, texto, data):
        n = Conversa.objects.get(id=conversa.id).ultima_em
        correio._guardar(conversa, direcao=direcao, origem="recebida" if direcao == "entrada" else "crm",
                         de="ana" if direcao == "entrada" else "nós", para="", assunto="Proposta", texto=texto,
                         data=data, chave=f"{conversa.id}-{data.timestamp()}-{n}",
                         autor=self.admin if direcao == "saida" else None)
        conversa.refresh_from_db()


class PedidoTest(AssistenteBase):
    def test_pedido_junta_canais_e_padrao(self):
        pedido, canais, padrao, msgs = servicos.montar_pedido(self.wa, "retomada", self.admin)
        self.assertEqual(len(msgs), 3)  # e-mail e WhatsApp da mesma pessoa
        self.assertIn("Quero uma proposta para 3 lojas.", pedido)
        self.assertIn("R$ 900/mês", pedido)
        self.assertIn("RETOMADA", pedido)
        self.assertIn("Padaria Boa", pedido)
        self.assertIn("<historico>", pedido)
        self.assertEqual(canais[0], "whatsapp")
        self.assertIn("email", canais)
        self.assertEqual(padrao["respostas"], 2)

    def test_melhor_horario_em_dia_util_e_no_comercial(self):
        cfg = servicos.config(self.caddi)
        sabado = timezone.make_aware(timezone.datetime(2026, 12, 26, 9, 0))
        alvo = servicos.melhor_horario(cfg, {"horas": [11]}, sabado)
        self.assertEqual(alvo.weekday(), 0)
        self.assertEqual(alvo.hour, 11)
        # hora fora do comercial é ignorada; sem histórico, 10h
        alvo = servicos.melhor_horario(cfg, {"horas": [22]}, sabado)
        self.assertEqual(alvo.hour, 10)


class GerarTest(AssistenteBase):
    def test_gera_e_guarda(self):
        c = cliente()
        with mock.patch.object(ia, "_cliente", return_value=c):
            s = servicos.gerar(self.wa, "retomada", pedido_por=self.admin)
        kw = c.beta.messages.create.call_args.kwargs
        self.assertEqual(kw["model"], "modelo-teste")
        self.assertEqual(kw["output_config"]["effort"], "low")
        self.assertEqual(kw["output_config"]["format"]["schema"]["properties"]["canal"]["enum"][0], "whatsapp")
        self.assertEqual(kw["thinking"], {"type": "adaptive"})
        self.assertIn("Quero uma proposta", kw["messages"][0]["content"])
        self.assertEqual(s.situacao, Situacao.PENDENTE)
        self.assertEqual(len(s.opcoes), 2)
        self.assertEqual(s.canal, "whatsapp")
        self.assertEqual(s.dias_sem_resposta, 5)
        self.assertEqual(s.responsavel, self.admin)
        self.assertGreater(s.enviar_em, timezone.now())
        self.assertEqual(s.base_em, self.wa.ultima_em)
        uso = UsoIA.objects.get(empresa=self.caddi)
        self.assertEqual((uso.sugestoes, uso.tokens_entrada, uso.tokens_saida), (1, 1200, 300))

    def test_horario_da_ia_valido_e_canal_invalido(self):
        amanha = timezone.localtime() + timedelta(days=1)
        dados = dict(RESPOSTA, canal="sinal-de-fumaca", enviar_em=amanha.strftime("%Y-%m-%d 11:00"))
        with mock.patch.object(ia, "_cliente", return_value=cliente(falsa_resposta(dados))):
            s = servicos.gerar(self.wa, "retomada")
        self.assertEqual(s.canal, "whatsapp")  # canal fora da lista: fica o da conversa
        local = timezone.localtime(s.enviar_em)
        self.assertEqual((local.date(), local.hour), (amanha.date(), 11))

    def test_nova_sugestao_substitui_pendente(self):
        with mock.patch.object(ia, "_cliente", return_value=cliente()):
            a = servicos.gerar(self.wa, "retomada")
            servicos.gerar(self.wa, "retomada")
        a.refresh_from_db()
        self.assertEqual(a.situacao, Situacao.VENCIDA)

    def test_recusa_e_erro_viram_mensagem(self):
        import anthropic
        import httpx2

        with mock.patch.object(ia, "_cliente", return_value=cliente(falsa_resposta(stop="refusal"))):
            with self.assertRaisesMessage(ia.ErroIA, "preferiu não"):
                servicos.gerar(self.wa, "retomada")
        erro = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
        with mock.patch.object(ia, "_cliente", return_value=cliente(efeito=erro)):
            with self.assertRaisesMessage(ia.ErroIA, "Não foi possível falar com a IA"):
                servicos.gerar(self.wa, "retomada")
        self.assertFalse(Sugestao.objects.exists())

    def test_limite_do_mes_e_desligado(self):
        cfg = servicos.config(self.caddi)
        cfg.limite_mes = 0
        cfg.save()
        c = cliente()
        with mock.patch.object(ia, "_cliente", return_value=c):
            with self.assertRaisesMessage(ia.ErroIA, "sugestões do mês"):
                servicos.gerar(self.wa, "retomada")
        cfg.limite_mes, cfg.ativo = 10, False
        cfg.save()
        with mock.patch.object(ia, "_cliente", return_value=c):
            with self.assertRaisesMessage(ia.ErroIA, "desligado"):
                servicos.gerar(self.wa, "retomada")
        c.beta.messages.create.assert_not_called()

    @override_settings(ANTHROPIC_API_KEY="")
    def test_sem_chave(self):
        self.assertIn("ainda não foi ligado", servicos.disponivel(self.caddi))


class VarreduraTest(AssistenteBase):
    def test_acha_lead_parado_e_gera_uma_vez(self):
        Conversa.objects.filter(id=self.email.id).update(arquivada=True)
        with mock.patch.object(ia, "_cliente", return_value=cliente()) as fab:
            varrer()
            trabalhos = list(Trabalho.objects.filter(nome="assistente.sugerir"))
            self.assertEqual(len(trabalhos), 1)
            executar(trabalhos[0])
            self.assertEqual(Sugestao.objects.filter(conversa=self.wa, tipo="retomada").count(), 1)
            varrer()  # mesma situação: não pede de novo
            self.assertEqual(Trabalho.objects.filter(nome="assistente.sugerir").count(), 1)
            self.assertEqual(fab.call_count, 1)

    def test_lead_respondeu_vence_a_retomada(self):
        with mock.patch.object(ia, "_cliente", return_value=cliente()):
            s = servicos.gerar(self.wa, "retomada")
        self.msg(self.wa, "entrada", "Desculpa a demora! Vamos fechar.", timezone.now())
        servicos.vencer_superadas()
        s.refresh_from_db()
        self.assertEqual(s.situacao, Situacao.VENCIDA)

    def test_lead_esperando_resposta(self):
        self.msg(self.wa, "entrada", "E o desconto para 3 lojas?", timezone.now() - timedelta(minutes=30))
        tipos = {(c.id, t) for c, t in servicos.candidatas(self.caddi)}
        self.assertIn((self.wa.id, "resposta"), tipos)
        cfg = servicos.config(self.caddi)
        cfg.sugerir_respostas = False
        cfg.save()
        self.assertNotIn((self.wa.id, "resposta"), {(c.id, t) for c, t in servicos.candidatas(self.caddi)})

    def test_dias_configurados(self):
        ConfigIA.objects.update_or_create(empresa=self.caddi, defaults={"dias_sem_resposta": 10})
        self.assertNotIn(self.wa.id, [c.id for c, t in servicos.candidatas(self.caddi) if t == "retomada"])


class TelasTest(AssistenteBase):
    def sugestao(self):
        with mock.patch.object(ia, "_cliente", return_value=cliente()):
            return servicos.gerar(self.wa, "retomada")

    def test_painel_na_conversa_e_gerar(self):
        self.login()
        r = self.client.get(f"/admin/conversas?c={self.wa.id}")
        self.assertContains(r, "Sugerir retomada")
        with mock.patch.object(ia, "_cliente", return_value=cliente()):
            r = self.client.post("/admin/assistente/gerar", {"conversa": self.wa.id, "tipo": "retomada",
                                                             "voltar": f"/admin/conversas?c={self.wa.id}"})
        self.assertEqual(r.status_code, 302)
        r = self.client.get(f"/admin/conversas?c={self.wa.id}")
        self.assertContains(r, "Oi Ana, conseguiu ver a proposta?")
        self.assertContains(r, "Usar este texto")
        self.assertContains(r, "Lembrar no horário")

    def test_erro_da_ia_aparece_na_conversa(self):
        self.login()
        with mock.patch.object(ia, "_cliente", return_value=cliente(falsa_resposta(stop="max_tokens"))):
            self.client.post("/admin/assistente/gerar", {"conversa": self.wa.id, "tipo": "retomada",
                                                         "voltar": f"/admin/conversas?c={self.wa.id}"})
        r = self.client.get(f"/admin/conversas?c={self.wa.id}")
        self.assertContains(r, "não conseguiu montar a sugestão")

    def test_usar_leva_rascunho(self):
        s = self.sugestao()
        self.login()
        r = self.client.post(f"/admin/assistente/{s.id}", {"acao": "usar", "opcao": "1"})
        self.assertEqual(r.url, f"/admin/conversas?c={self.wa.id}#fim")
        r = self.client.get(f"/admin/conversas?c={self.wa.id}")
        self.assertContains(r, "Ana, ficou alguma dúvida sobre [valor]?</textarea>")
        s.refresh_from_db()
        self.assertEqual(s.situacao, Situacao.USADA)

    def test_usar_em_outro_canal(self):
        s = self.sugestao()
        Sugestao.objects.filter(id=s.id).update(canal="email")
        self.login()
        r = self.client.post(f"/admin/assistente/{s.id}", {"acao": "usar", "opcao": "0"})
        self.assertEqual(r.url, f"/admin/conversas?c={self.email.id}#fim")

    def test_lembrar_cria_tarefa(self):
        s = self.sugestao()
        self.login()
        self.client.post(f"/admin/assistente/{s.id}", {"acao": "lembrar", "opcao": "0", "voltar": "/admin/assistente"})
        s.refresh_from_db()
        t = Tarefa.objects.get(id=s.tarefa_id)
        self.assertEqual(s.situacao, Situacao.AGENDADA)
        self.assertEqual(t.prazo, s.enviar_em)
        self.assertEqual(t.tipo, "whatsapp")
        self.assertIn("conseguiu ver a proposta", t.notas)
        self.assertEqual(t.pessoa, self.ana)

    def test_lista_meu_dia_e_descartar(self):
        s = self.sugestao()
        Sugestao.objects.filter(id=s.id).update(enviar_em=timezone.now() - timedelta(hours=1))
        self.login()
        r = self.client.get("/admin/assistente")
        self.assertContains(r, "Sem responder há 5 dias")
        self.assertContains(r, "Oi Ana, conseguiu ver a proposta?")
        r = self.client.get("/admin/meu-dia")
        self.assertContains(r, "Toques da IA")
        self.client.post(f"/admin/assistente/{s.id}", {"acao": "descartar"})
        s.refresh_from_db()
        self.assertEqual(s.situacao, Situacao.DESCARTADA)
        self.assertNotContains(self.client.get("/admin/meu-dia"), "Toques da IA")

    def test_vendedor_nao_ve_conversa_de_outro_nem_configura(self):
        s = self.sugestao()
        v = self.vendedor()
        self.login(email=v.email)
        self.assertEqual(self.client.post(f"/admin/assistente/{s.id}", {"acao": "usar"}).status_code, 404)
        self.assertEqual(self.client.post("/admin/assistente/gerar", {"conversa": self.wa.id}).status_code, 404)
        self.assertNotEqual(self.client.get("/admin/assistente/config").status_code, 200)
        self.assertEqual(self.client.get("/admin/assistente").status_code, 200)

    def test_config(self):
        self.login()
        r = self.client.post("/admin/assistente/config", {
            "ativo": "1", "dias_sem_resposta": "5", "hora_inicio": "9", "hora_fim": "17", "limite_mes": "50",
            "tom": "Leve", "sobre": "Vendemos sistemas para padarias."})
        self.assertEqual(r.status_code, 302)
        cfg = ConfigIA.objects.get(empresa=self.caddi)
        self.assertEqual((cfg.dias_sem_resposta, cfg.hora_inicio, cfg.hora_fim, cfg.limite_mes), (5, 9, 17, 50))
        self.assertFalse(cfg.sugerir_respostas)
        r = self.client.post("/admin/assistente/config", {"hora_inicio": "18", "hora_fim": "9"})
        self.assertContains(r, "precisa ser depois do início")
        with mock.patch.object(ia, "_cliente", return_value=cliente()) as fab:
            servicos.gerar(self.wa, "retomada")
        self.assertIn("Vendemos sistemas para padarias.",
                      fab.return_value.beta.messages.create.call_args.kwargs["messages"][0]["content"])


class PlaybookTest(AssistenteBase):
    def materiais(self):
        Material.objects.create(empresa=self.caddi, numero=1, tipo="objecao", titulo="Está caro",
                                quando="lead acha caro", conteudo="Mostrar custo por loja: R$ 300.")
        Material.objects.create(empresa=self.caddi, numero=2, tipo="regra", titulo="Desconto",
                                conteudo="Nunca oferecer mais de 10% de desconto.")
        Material.objects.create(empresa=self.caddi, numero=3, tipo="prova", titulo="Inativo", ativo=False,
                                conteudo="Case antigo que não vale mais.")

    def test_playbook_vai_para_a_ia_e_fontes_validadas(self):
        self.materiais()
        dados = dict(RESPOSTA, sem_material="objeção de prazo de implantação",
                     opcoes=[{"titulo": "Preço", "texto": "Ana, por loja fica R$ 300.", "fontes": [1, 3, 99]}])
        c = cliente(falsa_resposta(dados))
        with mock.patch.object(ia, "_cliente", return_value=c):
            s = servicos.gerar(self.wa, "retomada")
        system = c.beta.messages.create.call_args.kwargs["system"]
        self.assertEqual(len(system), 2)
        pb = system[1]["text"]
        self.assertIn("nº 1 · Resposta a objeção · Está caro · quando usar: lead acha caro", pb)
        self.assertLess(pb.index("nº 2"), pb.index("nº 1"))  # regras primeiro
        self.assertNotIn("Case antigo", pb)  # desativado não vai
        self.assertNotIn("MODO ESTRITO", pb)
        self.assertEqual(s.opcoes[0]["fontes"], [1])  # nº 3 (inativo) e 99 (não existe) caem
        self.assertEqual(s.sem_material, "objeção de prazo de implantação")
        self.login()
        r = self.client.get(f"/admin/conversas?c={self.wa.id}")
        self.assertContains(r, "Baseado em:")
        self.assertContains(r, "nº 1 · Está caro")
        self.assertContains(r, "Faltou no playbook: objeção de prazo de implantação")
        r = self.client.get("/admin/assistente/playbook")
        self.assertContains(r, "objeção de prazo de implantação")

    def test_modo_estrito_e_metodo(self):
        ConfigIA.objects.update_or_create(empresa=self.caddi, defaults={"modo_estrito": True, "metodo": "spin"})
        c = cliente()
        with mock.patch.object(ia, "_cliente", return_value=c):
            s = servicos.gerar(self.wa, "retomada")
        pb = c.beta.messages.create.call_args.kwargs["system"][1]["text"]
        self.assertIn("MODO ESTRITO", pb)
        self.assertIn("SPIN Selling", pb)
        self.assertIn("(o playbook ainda está vazio)", pb)
        self.assertTrue(s.estrito)

    def test_cadastro_numera_e_vendedor_so_le(self):
        self.login()
        r = self.client.post("/admin/assistente/playbook/novo", {
            "tipo": "objecao", "titulo": "Vou pensar", "quando": "lead adia", "conteudo": "Perguntar o que falta.",
            "ativo": "1"})
        self.assertEqual(r.status_code, 302)
        self.client.post("/admin/assistente/playbook/novo", {"tipo": "pitch", "titulo": "Pitch", "conteudo": "x",
                                                             "ativo": "1"})
        self.assertEqual(sorted(Material.objects.values_list("numero", flat=True)), [1, 2])
        self.client.post("/admin/assistente/playbook/1", {"tipo": "objecao", "titulo": "Vou pensar (novo)",
                                                          "conteudo": "Perguntar o que falta."})
        m = Material.objects.get(numero=1)
        self.assertEqual(m.titulo, "Vou pensar (novo)")
        self.assertFalse(m.ativo)
        self.assertContains(self.client.post("/admin/assistente/playbook/novo", {"titulo": ""}), "Preencha")
        self.client.post("/admin/assistente/playbook/2", {"acao": "excluir"})
        self.assertFalse(Material.objects.filter(numero=2).exists())
        v = self.vendedor()
        self.client.logout()
        self.login(email=v.email)
        self.assertContains(self.client.get("/admin/assistente/playbook"), "Vou pensar (novo)")
        self.assertNotEqual(self.client.get("/admin/assistente/playbook/novo").status_code, 200)
        self.assertEqual(Material.objects.count(), 1)

    def test_material_de_partida(self):
        from comercial.servicos import FUNIS_PADRAO
        from seed.playbook import PLAYBOOK
        etapas = {e[0] for lista in FUNIS_PADRAO.values() for e in lista}
        for slug, itens in PLAYBOOK.items():
            titulos = [(t, ti) for t, ti, *_ in itens]
            self.assertEqual(len(titulos), len(set(titulos)), slug)
            for tipo, titulo, quando, etapa, conteudo in itens:
                self.assertIn(tipo, dict(TipoMaterial.choices))
                self.assertTrue(titulo and conteudo and len(titulo) <= 120 and len(quando) <= 300)
                self.assertTrue(not etapa or etapa in etapas, etapa)
            self.assertIn("regra", {t for t, *_ in itens}, slug)
        self.materiais()
        Material.objects.filter(numero=1).update(conteudo="Regra editada pelo time.")  # "Está caro" já existe
        self.login()
        self.assertContains(self.client.get("/admin/assistente/playbook"), "Carregar material de partida")
        self.client.post("/admin/assistente/playbook/partida")
        total = len(PLAYBOOK["caddi"])
        self.assertEqual(Material.objects.filter(empresa=self.caddi).count(), 3 + total - 1)  # "Está caro" já existia
        self.assertEqual(Material.objects.get(empresa=self.caddi, numero=1).conteudo, "Regra editada pelo time.")
        self.assertEqual(Material.objects.get(empresa=self.caddi, titulo="Quem é a CADDI").numero, 4)
        self.assertEqual(servicos.carregar_partida(self.caddi), 0)  # não duplica
        r = self.client.get("/admin/assistente/playbook")
        self.assertContains(r, "Servidor em nuvem")
        pb, numeros = servicos.texto_playbook(self.caddi, "Proposta enviada")
        self.assertIn("Depois de enviar a proposta", pb)
        self.assertLess(len(pb), servicos.LIMITE_PLAYBOOK)
        v = self.vendedor()
        self.client.logout()
        self.login(email=v.email)
        self.assertNotContains(self.client.get("/admin/assistente/playbook"), "Carregar material de partida")
        Material.objects.filter(empresa=self.caddi, titulo="Quem é a CADDI").delete()
        self.client.post("/admin/assistente/playbook/partida")
        self.assertFalse(Material.objects.filter(empresa=self.caddi, titulo="Quem é a CADDI").exists())

    def test_mede_envio_e_resposta(self):
        self.materiais()
        dados = dict(RESPOSTA, opcoes=[{"titulo": "Preço", "texto": "Ana, por loja fica R$ 300.", "fontes": [1]}])
        with mock.patch.object(ia, "_cliente", return_value=cliente(falsa_resposta(dados))):
            s = servicos.gerar(self.wa, "retomada")
        self.login()
        self.client.post(f"/admin/assistente/{s.id}", {"acao": "usar", "opcao": "0"})
        s.refresh_from_db()
        self.assertEqual((s.situacao, s.opcao_usada), (Situacao.USADA, 0))
        servicos.medir()
        s.refresh_from_db()
        self.assertIsNone(s.enviada_em)  # só colocou no rascunho
        self.msg(self.wa, "saida", "Ana, por loja fica R$ 300.", timezone.now())
        servicos.medir()
        s.refresh_from_db()
        self.assertIsNotNone(s.enviada_em)
        self.assertIsNone(s.respondeu_em)
        res = servicos.resultados(self.caddi)
        self.assertEqual(res["geral"], {"enviadas": 1, "respostas": 0, "taxa": 0})
        self.msg(self.email, "entrada", "Fechado, pode mandar o contrato.", timezone.now() + timedelta(minutes=5))
        servicos.medir()
        s.refresh_from_db()
        self.assertIsNotNone(s.respondeu_em)  # respondeu por outro canal: conta igual
        res = servicos.resultados(self.caddi)
        self.assertEqual(res["materiais"][1], {"enviadas": 1, "respostas": 1, "taxa": 100})
        self.assertEqual(res["tipos"]["retomada"]["taxa"], 100)
        self.assertContains(self.client.get("/admin/assistente/playbook"), "100%")


class RegrasTest(AssistenteBase):
    def test_parametros_viram_regras(self):
        cfg = servicos.config(self.caddi)
        self.assertEqual(servicos.toques(cfg), [3, 5, 7])
        self.assertEqual(servicos.ler_intervalos(["4", "", "9", ""]), "4")
        regras = " ".join(servicos.regras_time(cfg))
        self.assertIn("3 toques", regras)
        self.assertIn("até 15%", regras)
        self.assertIn("nunca comece pelo desconto", regras)
        self.assertIn("daqui a 30 dias", regras)
        cfg.desconto_max = 0
        self.assertIn("não ofereça nem mencione desconto", " ".join(servicos.regras_time(cfg)))
        c = cliente()
        with mock.patch.object(ia, "_cliente", return_value=c):
            s = servicos.gerar(self.wa, "retomada")
        kw = c.beta.messages.create.call_args.kwargs
        self.assertIn("Regras do time", kw["system"][1]["text"])
        self.assertIn("até 15%", kw["system"][1]["text"])
        self.assertIn("toque 1 de 3", kw["messages"][0]["content"])
        self.assertEqual(s.toque, 1)

    def test_sequencia_de_toques_e_fim(self):
        from comercial.models import Negocio
        from comercial.servicos import criar_funil
        from assistente.models import FimSequencia
        from nucleo.eventos import consultar

        cfg = servicos.config(self.caddi)
        agora = timezone.now()
        self.msg(self.wa, "saida", "Oi Ana, ficou alguma dúvida?", agora - timedelta(days=4))  # toque 1 já enviado
        retomadas = lambda: [c.id for c, t in servicos.candidatas(self.caddi) if t == "retomada"]  # noqa: E731
        self.assertNotIn(self.wa.id, retomadas())  # toque 2 só 5 dias depois do anterior
        cfg.intervalos = "3"
        cfg.save()
        self.assertIn(self.wa.id, retomadas())
        pedido = servicos.montar_pedido(self.wa, "retomada", self.admin)[0]
        self.assertIn("toque 2 de 2 da sequência de retomada (o último: mensagem de encerramento)", pedido)
        # Sequência de um toque só: acabou; com Follow-up, o negócio muda de funil (uma vez)
        nid = consultar("comercial.criar_negocio", self.caddi, padrao=None, contato=self.org, responsavel=self.admin)
        criar_funil(self.caddi, "Follow-up", "Follow-up")
        cfg.intervalos, cfg.apos_sequencia = "", "followup"
        cfg.save()
        self.assertNotIn(self.wa.id, retomadas())
        fim = FimSequencia.objects.get(conversa=self.wa)
        self.assertTrue(fim.movido)
        self.assertEqual(Negocio.objects.get(id=nid).funil.nome, "Follow-up")
        servicos.candidatas(self.caddi)
        self.assertEqual(FimSequencia.objects.filter(conversa=self.wa).count(), 1)
        # O lead respondeu: a sequência recomeça
        self.msg(self.wa, "entrada", "Oi, voltei!", agora - timedelta(days=3, hours=1))
        self.msg(self.wa, "saida", "Que bom! Segue o resumo.", agora - timedelta(days=3))
        self.assertIn(self.wa.id, retomadas())

    def test_configuracao_salva_e_manual(self):
        self.login()
        r = self.client.post("/admin/assistente/config", {
            "ativo": "on", "dias_sem_resposta": "2", "toque2": "4", "toque3": "", "toque4": "9",
            "encerramento": "on", "apos_sequencia": "followup", "desconto_max": "10",
            "desconto_aprovacao": "a diretoria", "depois_dias": "45", "hora_inicio": "8", "hora_fim": "18",
            "limite_mes": "300", "tom": "direto"})
        self.assertEqual(r.status_code, 302)
        cfg = servicos.config(self.caddi)
        self.assertEqual((cfg.intervalos, cfg.desconto_max, cfg.depois_dias), ("4", 10, 45))
        self.assertFalse(cfg.desconto_por_ultimo)
        self.assertFalse(cfg.uma_pergunta)
        r = self.client.get("/admin/assistente/config")
        self.assertContains(r, "Manual do assistente")
        self.assertContains(r, "Retomada em 2 toques: toque 1, 2 dia(s) sem resposta; toque 2, 4 dia(s) depois do anterior")
        self.assertContains(r, "quem aprova é a diretoria")
        self.assertContains(r, "daqui a 45 dias")
        self.assertContains(r, 'name="toque2" min="1" max="60" value="4"')
        self.assertContains(r, 'name="toque3" min="1" max="60" value=""')


@override_settings(IA_MODELO_INTERMEDIARIO="modelo-medio", IA_MODELO_LEVE="claude-haiku-5-5", IA_AVISO_EMAIL="dono@plataforma.com",
                   IA_COTACAO_DOLAR="5.00")
class PlanosTest(AssistenteBase):
    def plano(self, **kw):
        from assistente.models import PlanoIA

        dados = {"nome": "Teste", "sugestoes_mes": 5, "modelo": "intermediario", "preco_mensal": "300",
                 "pacote_sugestoes": 10, "pacote_preco": "50"}
        dados.update(kw)
        p = PlanoIA.objects.create(**dados)
        ConfigIA.objects.update_or_create(empresa=self.caddi, defaults={"plano": p})
        return p

    def admin_cliente(self):
        from nucleo.models import Membro
        from nucleo.permissoes import PERFIS

        u = Usuario.objects.create_user("gestor@cliente.com", "senha-forte-123", nome="Gestor",
                                        permissoes=PERFIS["administrador"]["permissoes"])
        u.trocar_senha = False
        u.save()
        Membro.objects.create(usuario=u, empresa=self.caddi)
        return u

    def test_cota_do_plano_modelo_e_custo(self):
        self.plano(sugestoes_mes=2)
        c = cliente()
        with mock.patch.object(ia, "_cliente", return_value=c):
            servicos.gerar(self.wa, "retomada")
            servicos.gerar(self.wa, "retomada")
        kw = c.beta.messages.create.call_args.kwargs
        self.assertEqual(kw["model"], "modelo-medio")
        self.assertEqual(kw["fallbacks"], "default")
        self.assertIn("As 2 sugestões do mês acabaram", servicos.disponivel(self.caddi))
        u = servicos.uso(self.caddi)
        self.assertEqual(u.sugestoes, 2)
        self.assertGreater(u.custo_usd, 0)
        # Modelo leve: sem troca automática no servidor
        self.plano(modelo="leve")
        with mock.patch.object(ia, "_cliente", return_value=cliente()) as fab:
            servicos.gerar(self.wa, "retomada")
        kw = fab.return_value.beta.messages.create.call_args.kwargs
        self.assertEqual(kw["model"], "claude-haiku-5-5")
        self.assertNotIn("fallbacks", kw)
        self.assertNotIn("betas", kw)

    def test_custo_pela_tabela(self):
        uso = {"modelo": "claude-opus-5-6", "entrada": 1_000_000, "saida": 100_000, "cache_leitura": 1_000_000,
               "cache_escrita": 0}
        self.assertEqual(str(ia.custo_usd(uso)), "6.2000")  # 4 + 2 + 0,20
        self.assertEqual(str(ia.custo_usd(dict(uso, modelo="desconhecido"))), "8.0000")  # o mais caro

    def test_falha_cobrada_nao_gasta_cota(self):
        with mock.patch.object(ia, "_cliente", return_value=cliente(falsa_resposta(stop="refusal"))):
            with self.assertRaises(ia.ErroIA):
                servicos.gerar(self.wa, "retomada")
        u = servicos.uso(self.caddi)
        self.assertEqual((u.sugestoes, u.falhas), (0, 1))
        self.assertGreater(u.custo_usd, 0)

    def test_avisos_80_e_100(self):
        from django.core import mail

        self.caddi.email_notificacao = "comercial@caddi.com"
        self.caddi.save()
        self.plano(sugestoes_mes=5)
        with mock.patch.object(ia, "_cliente", return_value=cliente()):
            for _ in range(4):
                servicos.gerar(self.wa, "retomada")
        self.assertEqual([m.subject for m in mail.outbox], ["Assistente de IA: 80% da cota do mês"])
        with mock.patch.object(ia, "_cliente", return_value=cliente()):
            servicos.gerar(self.wa, "retomada")
        assuntos = [m.subject for m in mail.outbox]
        self.assertIn("Assistente de IA: a cota do mês acabou", assuntos)
        self.assertIn("[CADDI] cota de IA esgotada", assuntos)
        self.assertEqual(len(assuntos), 3)  # cada aviso uma vez só

    def test_pacote_pedido_e_liberado(self):
        from django.core import mail

        from assistente.models import PacoteIA

        self.plano(sugestoes_mes=1)
        UsoIA.objects.create(empresa=self.caddi, mes=servicos.mes_atual(), sugestoes=1)
        g = self.admin_cliente()
        self.login(email=g.email, senha="senha-forte-123")
        r = self.client.get("/admin/assistente/config")
        self.assertContains(r, "Plano <b>Teste</b>")
        self.assertContains(r, "Solicitar mais sugestões (+10)")
        self.assertNotContains(r, 'name="limite_mes"')  # o cliente não muda a própria cota
        self.client.post("/admin/assistente/pacote")
        self.client.post("/admin/assistente/pacote")  # não duplica o pedido
        self.assertEqual(PacoteIA.objects.filter(empresa=self.caddi).count(), 1)
        self.assertIn("[CADDI] pedido de pacote extra de IA", [m.subject for m in mail.outbox])
        self.assertContains(self.client.get("/admin/assistente/config"), "Nossa equipe vai entrar em contato")
        self.assertRedirects(self.client.get("/admin/assistente/planos"), "/admin/sem-permissao",
                             fetch_redirect_response=False)
        self.assertTrue(servicos.disponivel(self.caddi))
        # O superadministrador libera
        self.client.logout()
        self.login()
        r = self.client.get("/admin/assistente/planos")
        self.assertContains(r, "Pedidos de pacote extra")
        pac = PacoteIA.objects.get(empresa=self.caddi)
        self.client.post("/admin/assistente/planos", {"acao": "liberar", "pacote": pac.id})
        self.assertEqual(servicos.cota(self.caddi)["total"], 11)
        self.assertEqual(servicos.disponivel(self.caddi), "")

    def test_tela_de_planos(self):
        from assistente.models import PlanoIA

        self.login()
        self.assertEqual(PlanoIA.objects.count(), 3)  # planos de partida
        self.client.post("/admin/assistente/planos", {
            "acao": "plano", "nome": "Turbo", "sugestoes_mes": "800", "modelo": "padrao", "preco_mensal": "1.297,50",
            "pacote_sugestoes": "200", "pacote_preco": "199", "ativo": "on", "ordem": "4"})
        turbo = PlanoIA.objects.get(nome="Turbo")
        self.assertEqual(str(turbo.preco_mensal), "1297.50")
        self.client.post("/admin/assistente/planos", {"acao": "empresa", "empresa": self.caddi.id, "plano": turbo.id})
        self.assertEqual(servicos.config(self.caddi).plano, turbo)
        self.client.post("/admin/assistente/planos", {"acao": "lancar", "empresa": self.caddi.id, "sugestoes": "50",
                                                      "preco": "80"})
        UsoIA.objects.update_or_create(empresa=self.caddi, mes=servicos.mes_atual(),
                                       defaults={"sugestoes": 10, "custo_usd": "1.0000"})
        linha = next(li for li in servicos.painel_plataforma() if li["empresa"] == self.caddi)
        self.assertEqual(linha["cota"]["total"], 850)
        self.assertEqual(str(linha["receita"]), "1377.50")
        self.assertEqual(str(linha["custo"]), "5.00")
        self.assertEqual(str(linha["por_sugestao"]), "0.50")
        r = self.client.get("/admin/assistente/planos")
        self.assertContains(r, "R$ 1372,50")
        # Sem plano: volta ao limite interno
        self.client.post("/admin/assistente/planos", {"acao": "empresa", "empresa": self.caddi.id, "plano": "",
                                                      "limite_mes": "40"})
        self.assertEqual(servicos.cota(self.caddi)["base"], 40)


class ComandoTesteTest(AssistenteBase):
    def test_testar_ia_nao_grava(self):
        from io import StringIO

        from django.core.management import call_command

        saida = StringIO()
        with mock.patch.object(ia, "_cliente", return_value=cliente()) as fab:
            call_command("testar_ia", stdout=saida)
            call_command("testar_ia", "--conversa", self.wa.id, "--modelo", "leve", stdout=saida)
        texto = saida.getvalue()
        self.assertIn("Opção 1: Direta", texto)
        self.assertIn("Custo desta chamada: US$", texto)
        self.assertIn("Marina (exemplo)", fab.return_value.beta.messages.create.call_args_list[0].kwargs["messages"][0]["content"])
        self.assertIn("R$ 900/mês", fab.return_value.beta.messages.create.call_args_list[1].kwargs["messages"][0]["content"])
        self.assertFalse(Sugestao.objects.exists())
        self.assertFalse(UsoIA.objects.exists())
