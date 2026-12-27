"""Dashboard do Comercial: novos negócios, ganhos, taxa de ganho, pipeline, ciclo, atividade."""

from collections import Counter, defaultdict

from django.db.models import Q

from comercial.models import Funil, Negocio, Status
from nucleo import indicadores as ind
from nucleo.eventos import fornecer
from nucleo.permissoes import pode


@fornecer("indicadores.comercial", modulo="comercial")
def painel(empresa, request, periodo: ind.Periodo):
    if not pode(request.usuario, "negocios", "ver"):
        return None
    from agenda.models import Tarefa
    from nucleo.auth import filtro_escopo

    p, fatias = periodo, ind.baldes(periodo)
    base = Negocio.objects.filter(filtro_escopo(request, "negocios", "responsavel"), empresa=empresa,
                                  excluido_em__isnull=True)
    janela = list(base.filter(Q(criado_em__gte=p.anterior) | Q(fechado_em__gte=p.anterior))
                  .values("criado_em", "fechado_em", "status", "valor_mensal", "valor_unico", "origem",
                          "motivo_perda", "responsavel__nome", "responsavel_id"))

    def no(d, ini, fim=None):
        return d is not None and d >= ini and (fim is None or d < fim)

    novos = [n for n in janela if no(n["criado_em"], p.inicio)]
    novos_ant = [n for n in janela if no(n["criado_em"], p.anterior, p.inicio)]
    ganhos = [n for n in janela if n["status"] == Status.GANHO and no(n["fechado_em"], p.inicio)]
    ganhos_ant = [n for n in janela if n["status"] == Status.GANHO and no(n["fechado_em"], p.anterior, p.inicio)]
    perdidos = [n for n in janela if n["status"] == Status.PERDIDO and no(n["fechado_em"], p.inicio)]
    perdidos_ant = [n for n in janela if n["status"] == Status.PERDIDO and no(n["fechado_em"], p.anterior, p.inicio)]

    def valor(lista, campo="valor_mensal"):
        return ind.soma(n[campo] for n in lista)

    taxa, taxa_ant = ind.pct(len(ganhos), len(ganhos) + len(perdidos)), ind.pct(len(ganhos_ant), len(ganhos_ant) + len(perdidos_ant))
    ciclos = [(n["fechado_em"] - n["criado_em"]).days for n in ganhos]
    ciclos_ant = [(n["fechado_em"] - n["criado_em"]).days for n in ganhos_ant]
    ciclo = round(sum(ciclos) / len(ciclos), 1) if ciclos else 0
    ciclo_ant = round(sum(ciclos_ant) / len(ciclos_ant), 1) if ciclos_ant else 0

    abertos = list(base.filter(status=Status.ABERTO).select_related("etapa", "funil"))
    pipeline = ind.soma(n.valor_total for n in abertos)
    ponderado = ind.soma(n.valor_total * n.etapa.probabilidade / 100 for n in abertos)

    serie_novos = ind.contar_por_balde([n["criado_em"] for n in novos], fatias)
    serie_ganhos = ind.contar_por_balde([n["fechado_em"] for n in ganhos], fatias)
    serie_receita = ind.contar_por_balde([n["fechado_em"] for n in ganhos], fatias, [n["valor_mensal"] or 0 for n in ganhos])

    tarefas = Tarefa.objects.filter(filtro_escopo(request, "agenda", "responsavel"), empresa=empresa)
    feitas = list(tarefas.filter(concluida_em__gte=p.anterior).values_list("concluida_em", flat=True))
    feitas_atual = [d for d in feitas if d >= p.inicio]
    atrasadas = tarefas.filter(concluida_em__isnull=True, prazo__lt=ind.timezone.now()).count()

    lnk = "/admin/comercial/relatorios"
    kpis = [
        ind.kpi("Negócios novos", str(len(novos)), p.rotulo.lower(), len(novos), len(novos_ant), serie_novos,
                link="/admin/comercial/lista"),
        ind.kpi("Receita ganha (mensal)", ind.dinheiro(valor(ganhos)),
                f"{len(ganhos)} ganho(s) + {ind.dinheiro(valor(ganhos, 'valor_unico'))} único",
                valor(ganhos), valor(ganhos_ant), serie_receita, link=lnk),
        ind.kpi("Taxa de ganho", f"{taxa}%", f"{len(ganhos)} ganho(s), {len(perdidos)} perdido(s)", taxa, taxa_ant,
                link=lnk),
        ind.kpi("Pipeline em aberto", ind.dinheiro(pipeline), f"ponderado {ind.dinheiro(ponderado)} · {len(abertos)} negócio(s)",
                link="/admin/comercial"),
        ind.kpi("Ticket médio ganho", ind.dinheiro(valor(ganhos) / len(ganhos)) if ganhos else "—", "mensal",
                valor(ganhos) / len(ganhos) if ganhos else 0, valor(ganhos_ant) / len(ganhos_ant) if ganhos_ant else 0),
        ind.kpi("Ciclo de venda", f"{ciclo:g} dias".replace(".", ","), "da criação ao ganho", ciclo, ciclo_ant,
                maior_e_melhor=False),
        ind.kpi("Tarefas concluídas", str(len(feitas_atual)), "ligações, e-mails, visitas...", len(feitas_atual),
                len(feitas) - len(feitas_atual), ind.contar_por_balde(feitas_atual, fatias), link="/admin/meu-dia"),
        ind.kpi("Tarefas atrasadas", str(atrasadas), "agora", link="/admin/meu-dia"),
    ]

    novos_x_ganhos = ind.colunas("Negócios novos x ganhos", fatias,
                                 [("Novos", serie_novos, ind.COR_1), ("Ganhos", serie_ganhos, ind.COR_2)])
    receita = ind.colunas("Receita mensal ganha", fatias, [("Receita", serie_receita, ind.COR_2)],
                          formato=ind.dinheiro_curto, largura=1)

    funil = Funil.objects.filter(empresa=empresa, ativo=True).order_by("ordem", "nome").first()
    por_etapa = []
    if funil:
        dos = [n for n in abertos if n.funil_id == funil.id]
        valores, qtd = defaultdict(lambda: 0), Counter()
        for n in dos:
            valores[n.etapa_id] += n.valor_total
            qtd[n.etapa_id] += 1
        etapas = [e for e in funil.etapas.all() if e.tipo == "aberta"]
        por_etapa = ind.barras(f"Pipeline por etapa · {funil.nome}",
                               [(e.nome, float(valores[e.id]), e.cor) for e in etapas], formato=ind.dinheiro_curto,
                               sub=[f"{qtd[e.id]} negócio(s)" for e in etapas])

    motivos = Counter((n["motivo_perda"] or "Sem motivo") for n in perdidos).most_common(6)
    perdas = ind.barras("Motivos de perda", [(m, n, ind.COR_RUIM) for m, n in motivos])
    origens = Counter((n["origem"] or "Não informada") for n in novos).most_common(6)
    origem = ind.barras("Origem dos negócios novos", [(o, n, ind.COR_1) for o, n in origens])

    vend = defaultdict(lambda: {"novos": 0, "ganhos": 0, "perdidos": 0, "valor": 0})
    for n in novos:
        vend[n["responsavel__nome"]]["novos"] += 1
    for n in ganhos:
        vend[n["responsavel__nome"]]["ganhos"] += 1
        vend[n["responsavel__nome"]]["valor"] += float(n["valor_mensal"] or 0)
    for n in perdidos:
        vend[n["responsavel__nome"]]["perdidos"] += 1
    linhas = [[nome, v["novos"], v["ganhos"], ind.dinheiro(v["valor"]), f"{ind.pct(v['ganhos'], v['ganhos'] + v['perdidos'])}%"]
              for nome, v in sorted(vend.items(), key=lambda x: (-x[1]["valor"], -x[1]["ganhos"]))]
    vendedores = ind.tabela("Por vendedor", ["Vendedor", "Novos", "Ganhos", "Receita", "Taxa"], linhas, largura=2)

    graficos = [novos_x_ganhos] + ([por_etapa] if por_etapa else []) + [perdas, receita, origem, vendedores]
    return {"chave": "comercial", "titulo": "Comercial", "link": "/admin/comercial/painel",
            "kpis": kpis, "graficos": graficos, "destaque": novos_x_ganhos}
