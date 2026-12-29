"""Relatórios de Propostas: enviadas, aceitas, recusadas, por vendedor e por modelo, leitura e tempo até a decisão."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from nucleo import relatorios as rel
from nucleo.auth import filtro_propostas
from nucleo.formato import brl
from nucleo.relatorios import Coluna, Filtro, Resultado, relatorio
from propostas.models import Modelo, Proposta, StatusProposta, Visualizacao

PERM = ("propostas", "ver")
ABERTAS = (StatusProposta.PUBLICADA, StatusProposta.ABERTA)


def _modelos(empresa):
    return [(m.id, m.nome) for m in Modelo.objects.filter(empresa=empresa).order_by("nome")]


def _status(_empresa):
    return [(s.value, s.label) for s in StatusProposta if s != StatusProposta.RASCUNHO]


MODELO = Filtro("modelo", "Modelo", _modelos)


def base(ctx):
    qs = Proposta.objects.filter(filtro_propostas(ctx.request), empresa=ctx.empresa).exclude(status=StatusProposta.RASCUNHO)
    if ctx.responsavel:
        qs = qs.filter(autor_id=ctx.responsavel)
    if ctx.valores.get("modelo"):
        qs = qs.filter(modelo_id=ctx.valores["modelo"])
    if ctx.valores.get("status"):
        qs = qs.filter(status=ctx.valores["status"])
    return qs.select_related("autor", "modelo")


def _v(x):
    return x or Decimal("0")


def _dias(a, b):
    return round((b - a).total_seconds() / 86400, 1) if a and b else None


@relatorio("propostas", "enviadas", "Propostas enviadas", "Todas as propostas enviadas no período, com valores, leitura e decisão.",
           PERM, "propostas", [MODELO, Filtro("status", "Situação", _status)], ordem=1)
def enviadas(ctx):
    lista = list(base(ctx).filter(**ctx.no_periodo("publicada_em")).order_by("-publicada_em"))
    tempo = dict(Visualizacao.objects.filter(proposta__in=[p.id for p in lista]).values("proposta_id")
                 .annotate(t=Sum("tempo_total_seg")).values_list("proposta_id", "t"))
    rot = dict(StatusProposta.choices)
    linhas = [{"codigo": (p.codigo, f"/admin/propostas/{p.id}"), "cliente": p.cliente_nome, "autor": p.autor.nome,
               "modelo": p.modelo.nome if p.modelo else "", "mensal": _v(p.valor_mensal), "unico": _v(p.valor_unico),
               "status": rot.get(p.status, p.status), "enviada": p.publicada_em, "aberta": p.primeira_abertura_em,
               "leitura": round((tempo.get(p.id) or 0) / 60, 1), "decidida": p.decidida_em,
               "dias": _dias(p.publicada_em, p.decidida_em), "desconto": "Sim" if p.desconto_acima_limite else ""}
              for p in lista]
    aceitas = [p for p in lista if p.status == StatusProposta.ACEITA]
    abertas = [p for p in lista if p.primeira_abertura_em]
    return Resultado(
        [Coluna("codigo", "Proposta", "link"), Coluna("cliente", "Cliente"), Coluna("autor", "Vendedor"),
         Coluna("modelo", "Modelo"), Coluna("mensal", "Mensal", "dinheiro", True), Coluna("unico", "Único", "dinheiro", True),
         Coluna("status", "Situação"), Coluna("enviada", "Enviada em", "data"), Coluna("aberta", "Aberta pelo cliente em", "datahora"),
         Coluna("leitura", "Tempo de leitura (min)", "numero"), Coluna("decidida", "Decidida em", "data"),
         Coluna("dias", "Dias até decidir", "dias"), Coluna("desconto", "Desconto acima do limite")],
        linhas,
        [("Enviadas", str(len(lista))), ("Abertas pelo cliente", f"{rel.pct(len(abertas), len(lista))}%".replace(".", ",")),
         ("Aceitas", str(len(aceitas))), ("Valor enviado", brl(sum((_v(p.valor_mensal) + _v(p.valor_unico) for p in lista), Decimal("0"))))])


@relatorio("propostas", "aceitas", "Propostas aceitas", "O que foi aceito no período: cliente, valores e tempo até o aceite.",
           PERM, "propostas", [MODELO], ordem=2)
def aceitas(ctx):
    lista = list(base(ctx).filter(status=StatusProposta.ACEITA, **ctx.no_periodo("decidida_em")).order_by("-decidida_em"))
    linhas = [{"codigo": (p.codigo, f"/admin/propostas/{p.id}"), "cliente": p.cliente_nome, "quem": p.decisao_nome or "",
               "autor": p.autor.nome, "modelo": p.modelo.nome if p.modelo else "", "mensal": _v(p.valor_mensal),
               "unico": _v(p.valor_unico), "anual": _v(p.valor_mensal) * 12 + _v(p.valor_unico), "aceita": p.decidida_em,
               "dias": _dias(p.publicada_em, p.decidida_em)} for p in lista]
    total = sum((li["mensal"] + li["unico"] for li in linhas), Decimal("0"))
    return Resultado(
        [Coluna("codigo", "Proposta", "link"), Coluna("cliente", "Cliente"), Coluna("quem", "Aceita por"),
         Coluna("autor", "Vendedor"), Coluna("modelo", "Modelo"), Coluna("mensal", "Mensal", "dinheiro", True),
         Coluna("unico", "Único", "dinheiro", True), Coluna("anual", "Valor em 12 meses", "dinheiro", True),
         Coluna("aceita", "Aceita em", "data"), Coluna("dias", "Dias até aceitar", "dias")],
        linhas,
        [("Aceitas", str(len(lista))), ("Valor aceito", brl(total)),
         ("Recorrente aceito", brl(sum((li["mensal"] for li in linhas), Decimal("0")))),
         ("Tempo médio até o aceite", rel.formatar(rel.media([li["dias"] for li in linhas]), "dias") if linhas else "—")])


@relatorio("propostas", "recusadas", "Propostas recusadas e expiradas", "O que não foi fechado e o motivo dado pelo cliente.",
           PERM, "propostas", [MODELO], ordem=3)
def recusadas(ctx):
    lista = list(base(ctx).filter(status__in=(StatusProposta.RECUSADA, StatusProposta.EXPIRADA))
                 .filter(**ctx.no_periodo("publicada_em")).order_by("-publicada_em"))
    rot = dict(StatusProposta.choices)
    linhas = [{"codigo": (p.codigo, f"/admin/propostas/{p.id}"), "cliente": p.cliente_nome, "autor": p.autor.nome,
               "status": rot.get(p.status, p.status), "motivo": p.motivo_recusa or "", "comentario": p.comentario_decisao or "",
               "total": _v(p.valor_mensal) + _v(p.valor_unico), "quando": p.decidida_em or p.valida_ate} for p in lista]
    motivos = rel.contar([li for li in linhas if li["motivo"]], "motivo")
    return Resultado(
        [Coluna("codigo", "Proposta", "link"), Coluna("cliente", "Cliente"), Coluna("autor", "Vendedor"),
         Coluna("status", "Situação"), Coluna("motivo", "Motivo"), Coluna("comentario", "Comentário do cliente"),
         Coluna("total", "Valor", "dinheiro", True), Coluna("quando", "Quando", "data")],
        linhas, [("Não fechadas", str(len(lista))), ("Valor", brl(sum((li["total"] for li in linhas), Decimal("0")))),
                 ("Motivo mais comum", motivos[0][0] if motivos else "—")])


def _agrupado(ctx, chave, titulo, plural):
    por = defaultdict(lambda: {"enviadas": 0, "abertas": 0, "aceitas": 0, "recusadas": 0, "valor_env": Decimal("0"),
                               "valor_ac": Decimal("0"), "dias": []})
    for p in base(ctx).filter(**ctx.no_periodo("publicada_em")):
        v = por[chave(p) or "Sem modelo"]
        v["enviadas"] += 1
        v["abertas"] += 1 if p.primeira_abertura_em else 0
        v["valor_env"] += _v(p.valor_mensal) + _v(p.valor_unico)
        if p.status == StatusProposta.ACEITA:
            v["aceitas"] += 1
            v["valor_ac"] += _v(p.valor_mensal) + _v(p.valor_unico)
            v["dias"].append(_dias(p.publicada_em, p.decidida_em))
        elif p.status == StatusProposta.RECUSADA:
            v["recusadas"] += 1
    linhas = [{"nome": k, **{x: y for x, y in v.items() if x != "dias"}, "taxa": rel.pct(v["aceitas"], v["enviadas"]),
               "leitura": rel.pct(v["abertas"], v["enviadas"]), "dias": rel.media(v["dias"])}
              for k, v in sorted(por.items(), key=lambda x: -x[1]["valor_ac"])]
    return Resultado(
        [Coluna("nome", titulo), Coluna("enviadas", "Enviadas", "inteiro", True), Coluna("leitura", "% abertas", "pct"),
         Coluna("aceitas", "Aceitas", "inteiro", True), Coluna("recusadas", "Recusadas", "inteiro", True),
         Coluna("taxa", "% aceitas", "pct"), Coluna("valor_env", "Valor enviado", "dinheiro", True),
         Coluna("valor_ac", "Valor aceito", "dinheiro", True), Coluna("dias", "Dias até aceitar", "dias")],
        linhas, [(plural, str(len(linhas))),
                 ("Melhor taxa de aceite", max(linhas, key=lambda li: li["taxa"])["nome"] if linhas else "—")])


@relatorio("propostas", "vendedores", "Propostas por vendedor", "Envios, leitura, aceite e valores de cada vendedor.",
           PERM, "propostas", [MODELO], ordem=4)
def vendedores(ctx):
    return _agrupado(ctx, lambda p: p.autor.nome, "Vendedor", "Vendedores")


@relatorio("propostas", "modelos", "Propostas por modelo", "Quais modelos de proposta mais convertem.", PERM, "propostas", ordem=5)
def modelos(ctx):
    return _agrupado(ctx, lambda p: p.modelo.nome if p.modelo else "", "Modelo", "Modelos usados")


@relatorio("propostas", "pendentes", "Aguardando resposta", "Propostas enviadas que ainda não foram aceitas nem recusadas.",
           PERM, "propostas", [MODELO], ordem=6)
def pendentes(ctx):
    from django.utils import timezone

    agora = timezone.now()
    lista = list(base(ctx).filter(status__in=ABERTAS).order_by("publicada_em"))
    linhas = [{"codigo": (p.codigo, f"/admin/propostas/{p.id}"), "cliente": p.cliente_nome, "autor": p.autor.nome,
               "total": _v(p.valor_mensal) + _v(p.valor_unico), "enviada": p.publicada_em,
               "aberta": "Sim" if p.primeira_abertura_em else "Não", "dias": _dias(p.publicada_em, agora),
               "validade": p.valida_ate} for p in lista]
    return Resultado(
        [Coluna("codigo", "Proposta", "link"), Coluna("cliente", "Cliente"), Coluna("autor", "Vendedor"),
         Coluna("total", "Valor", "dinheiro", True), Coluna("enviada", "Enviada em", "data"), Coluna("aberta", "Cliente abriu"),
         Coluna("dias", "Esperando há", "dias"), Coluna("validade", "Válida até", "data")],
        linhas, [("Aguardando", str(len(lista))), ("Valor em jogo", brl(sum((li["total"] for li in linhas), Decimal("0")))),
                 ("Nunca abertas", str(sum(1 for li in linhas if li["aberta"] == "Não")))],
        nota="Retrato de agora: o período não se aplica a este relatório.")
