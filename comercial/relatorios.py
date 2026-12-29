"""Relatórios do Comercial: vendas, perdas, funil, vendedores, origens, produtos e previsão."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from comercial.models import Funil, ItemNegocio, MudancaEtapa, Negocio, Status
from nucleo import relatorios as rel
from nucleo.auth import filtro_escopo
from nucleo.formato import brl
from nucleo.relatorios import Coluna, Filtro, Resultado, relatorio

PERM = ("negocios", "ver")


def _funis(empresa):
    return [(f.id, f.nome) for f in Funil.objects.filter(empresa=empresa, ativo=True).order_by("ordem", "nome")]


def _status(_empresa):
    return [(s.value, s.label) for s in Status]


FUNIL = Filtro("funil", "Funil", _funis)


def base(ctx):
    qs = Negocio.objects.filter(filtro_escopo(ctx.request, "negocios", "responsavel"), empresa=ctx.empresa,
                                excluido_em__isnull=True)
    if ctx.responsavel:
        qs = qs.filter(responsavel_id=ctx.responsavel)
    if ctx.valores.get("funil"):
        qs = qs.filter(funil_id=ctx.valores["funil"])
    return qs.select_related("contato", "pessoa", "responsavel", "funil", "etapa")


def _cliente(n):
    return n.contato.organizacao if n.contato else (n.pessoa.nome if n.pessoa else "")


def _link(n):
    return (n.titulo, f"/admin/comercial/negocios/{n.id}")


def _dias(a, b):
    return round((b - a).total_seconds() / 86400, 1) if a and b else None


def _soma(itens, campo):
    return sum((getattr(i, campo) or Decimal("0") for i in itens), Decimal("0"))


@relatorio("comercial", "vendas", "Vendas ganhas", "Cada negócio ganho no período, com cliente, vendedor, valores e ciclo.",
           PERM, "comercial", [FUNIL], ordem=1)
def vendas(ctx):
    ganhos = list(base(ctx).filter(status=Status.GANHO, **ctx.no_periodo("fechado_em")).order_by("-fechado_em"))
    linhas = [{"negocio": _link(n), "cliente": _cliente(n), "vendedor": n.responsavel.nome, "funil": n.funil.nome,
               "origem": n.origem or "", "mensal": n.valor_mensal, "unico": n.valor_unico, "total": n.valor_total,
               "anual": n.valor_mensal * 12 + n.valor_unico, "ganho_em": n.fechado_em,
               "ciclo": _dias(n.criado_em, n.fechado_em)} for n in ganhos]
    total = _soma(ganhos, "valor_total")
    ciclo = rel.media([li["ciclo"] for li in linhas])
    return Resultado(
        [Coluna("negocio", "Negócio", "link"), Coluna("cliente", "Cliente"), Coluna("vendedor", "Vendedor"),
         Coluna("funil", "Funil"), Coluna("origem", "Origem"), Coluna("mensal", "Mensal", "dinheiro", True),
         Coluna("unico", "Único", "dinheiro", True), Coluna("total", "Total", "dinheiro", True),
         Coluna("anual", "Valor em 12 meses", "dinheiro", True), Coluna("ganho_em", "Ganho em", "data"),
         Coluna("ciclo", "Ciclo", "dias")],
        linhas,
        [("Vendas", str(len(ganhos))), ("Total vendido", brl(total)),
         ("Recorrente (mensal)", brl(_soma(ganhos, "valor_mensal"))),
         ("Ticket médio", brl(total / len(ganhos)) if ganhos else "—"),
         ("Ciclo médio", rel.formatar(ciclo, "dias") if ciclo is not None else "—")])


@relatorio("comercial", "perdas", "Perdas", "Negócios perdidos no período: onde pararam, por quê e quanto valiam.",
           PERM, "comercial", [FUNIL], ordem=2)
def perdas(ctx):
    perdidos = list(base(ctx).filter(status=Status.PERDIDO, **ctx.no_periodo("fechado_em")).order_by("-fechado_em"))
    ultima = {}
    for nid, de in (MudancaEtapa.objects.filter(negocio__in=[n.id for n in perdidos]).order_by("em")
                    .values_list("negocio_id", "de_nome")):
        ultima[nid] = de
    linhas = [{"negocio": _link(n), "cliente": _cliente(n), "vendedor": n.responsavel.nome,
               "etapa": ultima.get(n.id) or "", "motivo": n.motivo_perda or "Sem motivo", "detalhe": n.detalhe_perda or "",
               "mensal": n.valor_mensal, "unico": n.valor_unico, "total": n.valor_total, "perdido_em": n.fechado_em,
               "dias": _dias(n.criado_em, n.fechado_em)} for n in perdidos]
    motivos = rel.contar(linhas, "motivo")
    total = _soma(perdidos, "valor_total")
    fechados = base(ctx).filter(status__in=[Status.GANHO, Status.PERDIDO], **ctx.no_periodo("fechado_em")).count()
    return Resultado(
        [Coluna("negocio", "Negócio", "link"), Coluna("cliente", "Cliente"), Coluna("vendedor", "Vendedor"),
         Coluna("etapa", "Perdido na etapa"), Coluna("motivo", "Motivo"), Coluna("detalhe", "Detalhe"),
         Coluna("mensal", "Mensal", "dinheiro", True), Coluna("unico", "Único", "dinheiro", True),
         Coluna("total", "Total perdido", "dinheiro", True), Coluna("perdido_em", "Perdido em", "data"),
         Coluna("dias", "Dias até perder", "dias")],
        linhas,
        [("Perdas", str(len(perdidos))), ("Valor perdido", brl(total)),
         ("Taxa de perda", f"{rel.pct(len(perdidos), fechados)}%".replace(".", ",")),
         ("Motivo principal", f"{motivos[0][0]} ({motivos[0][1]})" if motivos else "—")])


@relatorio("comercial", "motivos", "Motivos de perda", "Quantas perdas e quanto dinheiro em cada motivo.",
           PERM, "comercial", [FUNIL], ordem=3)
def motivos(ctx):
    perdidos = list(base(ctx).filter(status=Status.PERDIDO, **ctx.no_periodo("fechado_em")))
    por = defaultdict(lambda: {"n": 0, "valor": Decimal("0")})
    for n in perdidos:
        m = n.motivo_perda or "Sem motivo"
        por[m]["n"] += 1
        por[m]["valor"] += n.valor_total
    linhas = [{"motivo": m, "n": v["n"], "pct": rel.pct(v["n"], len(perdidos)), "valor": v["valor"],
               "medio": v["valor"] / v["n"]} for m, v in sorted(por.items(), key=lambda x: -x[1]["n"])]
    return Resultado(
        [Coluna("motivo", "Motivo"), Coluna("n", "Perdas", "inteiro", True), Coluna("pct", "% das perdas", "pct"),
         Coluna("valor", "Valor perdido", "dinheiro", True), Coluna("medio", "Valor médio", "dinheiro")],
        linhas, [("Motivos diferentes", str(len(linhas))), ("Perdas", str(len(perdidos)))])


@relatorio("comercial", "abertos", "Negócios em aberto (pipeline)",
           "Tudo que está em negociação agora: etapa, valor, chance, previsão e há quanto tempo está parado.",
           PERM, "comercial", [FUNIL], ordem=4)
def abertos(ctx):
    agora = timezone.now()
    lista = list(base(ctx).filter(status=Status.ABERTO).order_by("funil__nome", "etapa__ordem", "-valor_mensal"))
    linhas = [{"negocio": _link(n), "cliente": _cliente(n), "vendedor": n.responsavel.nome, "funil": n.funil.nome,
               "etapa": n.etapa.nome, "chance": n.etapa.probabilidade, "total": n.valor_total,
               "ponderado": n.valor_total * n.etapa.probabilidade / 100, "previsao": n.previsao_fechamento,
               "na_etapa": _dias(n.etapa_desde, agora), "sem_atividade": _dias(n.ultima_atividade_em, agora),
               "criado": n.criado_em} for n in lista]
    total = _soma(lista, "valor_total")
    ponderado = sum((li["ponderado"] for li in linhas), Decimal("0"))
    parados = sum(1 for li in linhas if (li["sem_atividade"] or 0) >= 7)
    return Resultado(
        [Coluna("negocio", "Negócio", "link"), Coluna("cliente", "Cliente"), Coluna("vendedor", "Vendedor"),
         Coluna("funil", "Funil"), Coluna("etapa", "Etapa"), Coluna("chance", "Chance", "pct"),
         Coluna("total", "Valor", "dinheiro", True), Coluna("ponderado", "Valor x chance", "dinheiro", True),
         Coluna("previsao", "Previsão", "data"), Coluna("na_etapa", "Na etapa há", "dias"),
         Coluna("sem_atividade", "Sem atividade há", "dias"), Coluna("criado", "Criado em", "data")],
        linhas,
        [("Em aberto", str(len(lista))), ("Valor em negociação", brl(total)), ("Previsão (x chance)", brl(ponderado)),
         ("Parados há 7+ dias", str(parados))],
        nota="Retrato de agora: o período não se aplica a este relatório.")


@relatorio("comercial", "criados", "Negócios criados", "Todos os negócios criados no período e como estão hoje.",
           PERM, "comercial", [FUNIL, Filtro("status", "Situação", _status)], ordem=5)
def criados(ctx):
    qs = base(ctx).filter(**ctx.no_periodo("criado_em"))
    if ctx.valores.get("status"):
        qs = qs.filter(status=ctx.valores["status"])
    lista = list(qs.order_by("-criado_em"))
    rot = dict(Status.choices)
    linhas = [{"negocio": _link(n), "cliente": _cliente(n), "vendedor": n.responsavel.nome, "funil": n.funil.nome,
               "etapa": n.etapa.nome, "status": rot.get(n.status, n.status), "origem": n.origem or "",
               "total": n.valor_total, "criado": n.criado_em, "fechado": n.fechado_em} for n in lista]
    ganhos = sum(1 for n in lista if n.status == Status.GANHO)
    return Resultado(
        [Coluna("negocio", "Negócio", "link"), Coluna("cliente", "Cliente"), Coluna("vendedor", "Vendedor"),
         Coluna("funil", "Funil"), Coluna("etapa", "Etapa atual"), Coluna("status", "Situação"),
         Coluna("origem", "Origem"), Coluna("total", "Valor", "dinheiro", True), Coluna("criado", "Criado em", "data"),
         Coluna("fechado", "Fechado em", "data")],
        linhas,
        [("Criados", str(len(lista))), ("Já ganhos", str(ganhos)),
         ("Conversão", f"{rel.pct(ganhos, len(lista))}%".replace(".", ",")), ("Valor criado", brl(_soma(lista, "valor_total")))])


def _desempenho(ctx, chave_de):
    """Agrupa criados, ganhos e perdidos do período por vendedor ou por origem."""
    qs = base(ctx).filter(Q(**ctx.no_periodo("criado_em")) | Q(**ctx.no_periodo("fechado_em")))
    por = defaultdict(lambda: {"criados": 0, "ganhos": 0, "perdidos": 0, "valor": Decimal("0"), "perdido": Decimal("0"),
                               "ciclos": []})
    for n in qs:
        k = chave_de(n)
        if ctx.inicio <= n.criado_em < ctx.fim:
            por[k]["criados"] += 1
        if n.fechado_em and ctx.inicio <= n.fechado_em < ctx.fim:
            if n.status == Status.GANHO:
                por[k]["ganhos"] += 1
                por[k]["valor"] += n.valor_total
                por[k]["ciclos"].append(_dias(n.criado_em, n.fechado_em))
            elif n.status == Status.PERDIDO:
                por[k]["perdidos"] += 1
                por[k]["perdido"] += n.valor_total
    linhas = []
    for k, v in sorted(por.items(), key=lambda x: (-x[1]["valor"], -x[1]["ganhos"])):
        fechados = v["ganhos"] + v["perdidos"]
        linhas.append({"nome": k, "criados": v["criados"], "ganhos": v["ganhos"], "perdidos": v["perdidos"],
                       "taxa": rel.pct(v["ganhos"], fechados), "valor": v["valor"], "perdido": v["perdido"],
                       "ticket": v["valor"] / v["ganhos"] if v["ganhos"] else None, "ciclo": rel.media(v["ciclos"])})
    return linhas


def _colunas_desempenho(titulo):
    return [Coluna("nome", titulo), Coluna("criados", "Criados", "inteiro", True), Coluna("ganhos", "Ganhos", "inteiro", True),
            Coluna("perdidos", "Perdidos", "inteiro", True), Coluna("taxa", "Taxa de ganho", "pct"),
            Coluna("valor", "Valor ganho", "dinheiro", True), Coluna("perdido", "Valor perdido", "dinheiro", True),
            Coluna("ticket", "Ticket médio", "dinheiro"), Coluna("ciclo", "Ciclo médio", "dias")]


@relatorio("comercial", "vendedores", "Desempenho por vendedor",
           "Criados, ganhos, perdidos, taxa de ganho, valor vendido, ticket e ciclo de cada vendedor.",
           PERM, "comercial", [FUNIL], ordem=6)
def vendedores(ctx):
    linhas = _desempenho(ctx, lambda n: n.responsavel.nome)
    melhor = linhas[0]["nome"] if linhas and linhas[0]["valor"] else "—"
    return Resultado(_colunas_desempenho("Vendedor"), linhas,
                     [("Vendedores", str(len(linhas))), ("Quem mais vendeu", melhor)])


@relatorio("comercial", "origens", "Vendas por origem", "De onde vêm os negócios e quais origens mais fecham.",
           PERM, "comercial", [FUNIL], ordem=7)
def origens(ctx):
    linhas = _desempenho(ctx, lambda n: n.origem or "Não informada")
    melhor = linhas[0]["nome"] if linhas and linhas[0]["valor"] else "—"
    return Resultado(_colunas_desempenho("Origem"), linhas, [("Origens", str(len(linhas))), ("Que mais vendeu", melhor)])


@relatorio("comercial", "etapas", "Funil por etapa", "Quantos negócios e quanto valor estão em cada etapa e quanto tempo ficam.",
           PERM, "comercial", [FUNIL], ordem=8)
def etapas(ctx):
    from django.db.models import Avg

    qs = base(ctx)
    tempos = {r["de_etapa_id"]: r["m"] for r in MudancaEtapa.objects.filter(negocio__in=qs, **ctx.no_periodo("em"))
              .values("de_etapa_id").annotate(m=Avg("segundos_na_anterior"))}
    entraram = defaultdict(int)
    for eid in MudancaEtapa.objects.filter(negocio__in=qs, **ctx.no_periodo("em")).values_list("para_etapa_id", flat=True):
        entraram[eid] += 1
    agora = defaultdict(lambda: {"n": 0, "valor": Decimal("0")})
    for n in qs.filter(status=Status.ABERTO):
        agora[n.etapa_id]["n"] += 1
        agora[n.etapa_id]["valor"] += n.valor_total
    funis = Funil.objects.filter(empresa=ctx.empresa, ativo=True).prefetch_related("etapas")
    if ctx.valores.get("funil"):
        funis = funis.filter(id=ctx.valores["funil"])
    linhas = []
    for f in funis:
        for e in f.etapas.all():
            linhas.append({"funil": f.nome, "etapa": e.nome, "chance": e.probabilidade, "agora": agora[e.id]["n"],
                           "valor": agora[e.id]["valor"], "entraram": entraram[e.id],
                           "tempo": round((tempos.get(e.id) or 0) / 86400, 1) if tempos.get(e.id) else None})
    return Resultado(
        [Coluna("funil", "Funil"), Coluna("etapa", "Etapa"), Coluna("chance", "Chance", "pct"),
         Coluna("agora", "Negócios agora", "inteiro", True), Coluna("valor", "Valor agora", "dinheiro", True),
         Coluna("entraram", "Entraram no período", "inteiro", True), Coluna("tempo", "Tempo médio na etapa", "dias")],
        linhas, [("Etapas", str(len(linhas))), ("Negócios em aberto", str(sum(li["agora"] for li in linhas)))])


@relatorio("comercial", "produtos", "Produtos e serviços vendidos",
           "Quanto de cada produto ou serviço entrou nos negócios ganhos do período.", PERM, "comercial", [FUNIL], ordem=9)
def produtos(ctx):
    ganhos = base(ctx).filter(status=Status.GANHO, **ctx.no_periodo("fechado_em"))
    por = defaultdict(lambda: {"qtd": Decimal("0"), "mensal": Decimal("0"), "unico": Decimal("0"), "negocios": set()})
    for i in ItemNegocio.objects.filter(negocio__in=ganhos):
        k = i.nome
        por[k]["qtd"] += i.quantidade
        por[k]["mensal" if i.recorrencia == "MENSAL" else "unico"] += i.total
        por[k]["negocios"].add(i.negocio_id)
    linhas = [{"item": k, "qtd": v["qtd"], "negocios": len(v["negocios"]), "mensal": v["mensal"], "unico": v["unico"],
               "total": v["mensal"] + v["unico"]} for k, v in sorted(por.items(), key=lambda x: -(x[1]["mensal"] + x[1]["unico"]))]
    return Resultado(
        [Coluna("item", "Produto / serviço"), Coluna("qtd", "Quantidade", "numero", True),
         Coluna("negocios", "Negócios", "inteiro", True), Coluna("mensal", "Mensal", "dinheiro", True),
         Coluna("unico", "Único", "dinheiro", True), Coluna("total", "Total", "dinheiro", True)],
        linhas, [("Itens diferentes", str(len(linhas))), ("Mais vendido", linhas[0]["item"] if linhas else "—")],
        nota="Considera os itens lançados nos negócios ganhos.")


@relatorio("comercial", "previsao", "Previsão de receita", "Negócios em aberto pela previsão de fechamento, mês a mês.",
           PERM, "comercial", [FUNIL], ordem=10)
def previsao(ctx):
    meses = defaultdict(lambda: {"n": 0, "bruto": Decimal("0"), "ponderado": Decimal("0"), "mensal": Decimal("0")})
    hoje = timezone.localdate()
    for n in base(ctx).filter(status=Status.ABERTO):
        d = n.previsao_fechamento or hoje
        k = d.strftime("%Y-%m") if d >= hoje.replace(day=1) else "atrasada"
        meses[k]["n"] += 1
        meses[k]["bruto"] += n.valor_total
        meses[k]["mensal"] += n.valor_mensal
        meses[k]["ponderado"] += n.valor_total * n.etapa.probabilidade / 100
    linhas = [{"mes": "Previsão vencida" if k == "atrasada" else f"{k[5:]}/{k[:4]}", **v}
              for k, v in sorted(meses.items(), key=lambda x: ("0" if x[0] == "atrasada" else x[0]))]
    return Resultado(
        [Coluna("mes", "Mês"), Coluna("n", "Negócios", "inteiro", True), Coluna("mensal", "Recorrente", "dinheiro", True),
         Coluna("bruto", "Valor total", "dinheiro", True), Coluna("ponderado", "Valor x chance", "dinheiro", True)],
        linhas, [("Valor previsto", brl(sum((li["bruto"] for li in linhas), Decimal("0")))),
                 ("Previsão x chance", brl(sum((li["ponderado"] for li in linhas), Decimal("0"))))],
        nota="Sem previsão de fechamento, o negócio conta no mês atual.")
