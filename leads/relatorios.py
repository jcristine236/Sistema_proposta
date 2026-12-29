"""Relatórios de Leads: origem, situação, descarte, perfil (nicho, porte, região) e a lista completa."""

from collections import defaultdict
from decimal import Decimal

from contatos.firmografia import PORTES, SITUACOES_LEAD
from contatos.models import Contato
from nucleo import relatorios as rel
from nucleo.eventos import consultar
from nucleo.formato import brl
from nucleo.relatorios import Coluna, Filtro, Resultado, relatorio

PERM = ("leads", "ver")


def _situacoes(_empresa):
    return list(SITUACOES_LEAD.items())


def _origens(empresa):
    vals = (Contato.objects.filter(empresa=empresa, excluido_em__isnull=True, situacao_lead__isnull=False)
            .exclude(origem__isnull=True).exclude(origem="").values_list("origem", flat=True).distinct())
    return [(o, o) for o in sorted(set(vals))[:100]]


ORIGEM = Filtro("origem", "Origem", _origens)


def base(ctx):
    qs = Contato.objects.filter(empresa=ctx.empresa, excluido_em__isnull=True, situacao_lead__isnull=False,
                                **ctx.no_periodo("criado_em"))
    if ctx.responsavel:
        qs = qs.filter(dono_id=ctx.responsavel)
    if ctx.valores.get("origem"):
        qs = qs.filter(origem=ctx.valores["origem"])
    if ctx.valores.get("situacao"):
        qs = qs.filter(situacao_lead=ctx.valores["situacao"])
    return qs.select_related("dono")


def _agrupar(ctx, chave, titulo):
    leads = list(base(ctx))
    negocios = consultar("comercial.negocios_dos_contatos", ctx.empresa, padrao={}, ids=[c.id for c in leads])
    por = defaultdict(lambda: {"total": 0, "novo": 0, "contato": 0, "qualificado": 0, "descartado": 0, "negocios": 0,
                               "ganhos": 0, "valor": Decimal("0")})
    for c in leads:
        v = por[chave(c) or "Não informado"]
        v["total"] += 1
        v[c.situacao_lead] = v.get(c.situacao_lead, 0) + 1
        n = negocios.get(c.id)
        if n:
            v["negocios"] += 1
            v["ganhos"] += 1 if n["ganhos"] else 0
            v["valor"] += n["valor_ganho"]
    linhas = [{"nome": k, **v, "taxa": rel.pct(v["qualificado"], v["total"]), "conv": rel.pct(v["ganhos"], v["total"])}
              for k, v in sorted(por.items(), key=lambda x: -x[1]["total"])]
    colunas = [Coluna("nome", titulo), Coluna("total", "Leads", "inteiro", True), Coluna("novo", "Novos", "inteiro", True),
               Coluna("contato", "Em contato", "inteiro", True), Coluna("qualificado", "Qualificados", "inteiro", True),
               Coluna("descartado", "Descartados", "inteiro", True), Coluna("taxa", "% qualificados", "pct"),
               Coluna("negocios", "Viraram negócio", "inteiro", True), Coluna("ganhos", "Viraram venda", "inteiro", True),
               Coluna("conv", "% viraram venda", "pct"), Coluna("valor", "Valor vendido", "dinheiro", True)]
    return leads, linhas, colunas


@relatorio("leads", "origens", "Leads por origem", "De onde vêm os leads e quais origens viram negócio e venda.",
           PERM, "leads", [ORIGEM], ordem=1)
def origens(ctx):
    leads, linhas, colunas = _agrupar(ctx, lambda c: c.origem, "Origem")
    melhor = max(linhas, key=lambda li: li["valor"], default=None)
    return Resultado(colunas, linhas, [
        ("Leads no período", str(len(leads))), ("Origens", str(len(linhas))),
        ("Qualificados", str(sum(li["qualificado"] for li in linhas))),
        ("Origem que mais vendeu", melhor["nome"] if melhor and melhor["valor"] else "—")])


@relatorio("leads", "situacao", "Funil de qualificação", "Quantos leads estão em cada situação: novo, em contato, qualificado, descartado.",
           PERM, "leads", [ORIGEM], ordem=2)
def situacao(ctx):
    leads = list(base(ctx))
    n = len(leads)
    cont = defaultdict(int)
    for c in leads:
        cont[c.situacao_lead] += 1
    linhas = [{"situacao": rot, "n": cont[k], "pct": rel.pct(cont[k], n)} for k, rot in SITUACOES_LEAD.items()]
    return Resultado([Coluna("situacao", "Situação"), Coluna("n", "Leads", "inteiro", True), Coluna("pct", "% do total", "pct")],
                     linhas, [("Leads", str(n)), ("Taxa de qualificação", f"{rel.pct(cont['qualificado'], n)}%".replace(".", ","))])


@relatorio("leads", "descarte", "Motivos de descarte", "Por que os leads foram descartados.", PERM, "leads", [ORIGEM], ordem=3)
def descarte(ctx):
    leads = [c for c in base(ctx) if c.situacao_lead == "descartado"]
    linhas = [{"motivo": m, "n": q, "pct": rel.pct(q, len(leads))} for m, q in rel.contar(leads, "motivo_descarte")]
    return Resultado([Coluna("motivo", "Motivo"), Coluna("n", "Leads", "inteiro", True), Coluna("pct", "% dos descartes", "pct")],
                     linhas, [("Descartados", str(len(leads))), ("Motivo principal", linhas[0]["motivo"] if linhas else "—")])


@relatorio("leads", "nichos", "Leads por nicho (segmento)", "Quais segmentos mais entram, qualificam e compram.",
           PERM, "leads", [ORIGEM], ordem=4)
def nichos(ctx):
    leads, linhas, colunas = _agrupar(ctx, lambda c: (c.segmento or "")[:60], "Segmento")
    return Resultado(colunas, linhas, [("Segmentos", str(len(linhas))), ("Leads", str(len(leads)))])


@relatorio("leads", "regioes", "Leads por região", "Leads por estado e cidade.", PERM, "leads", [ORIGEM], ordem=5)
def regioes(ctx):
    leads, linhas, colunas = _agrupar(ctx, lambda c: f"{c.cidade or 'Sem cidade'} / {c.uf}" if c.uf else "", "Cidade / UF")
    ufs = len({c.uf for c in leads if c.uf})
    return Resultado(colunas, linhas, [("Estados", str(ufs)), ("Cidades", str(len(linhas)))])


@relatorio("leads", "portes", "Leads por porte", "MEI, ME, EPP e médias/grandes: quem entra e quem compra.",
           PERM, "leads", [ORIGEM], ordem=6)
def portes(ctx):
    leads, linhas, colunas = _agrupar(ctx, lambda c: PORTES.get(c.porte or "", ""), "Porte")
    return Resultado(colunas, linhas, [("Leads", str(len(leads)))])


@relatorio("leads", "lista", "Lista completa de leads", "Todos os leads do período com dados de contato e perfil.",
           PERM, "leads", [ORIGEM, Filtro("situacao", "Situação", _situacoes)], ordem=7)
def lista(ctx):
    leads = list(base(ctx).order_by("-criado_em"))
    negocios = consultar("comercial.negocios_dos_contatos", ctx.empresa, padrao={}, ids=[c.id for c in leads])
    linhas = [{"empresa": (c.organizacao, f"/admin/contatos/empresas/{c.id}"), "cnpj": c.cnpj or "",
               "contato": c.responsavel or "", "email": c.email or "", "celular": c.celular or c.telefone or "",
               "segmento": c.segmento or "", "porte": PORTES.get(c.porte or "", ""), "cidade": c.cidade or "",
               "uf": c.uf or "", "origem": c.origem or "", "situacao": SITUACOES_LEAD.get(c.situacao_lead, ""),
               "motivo": c.motivo_descarte or "", "dono": c.dono.nome if c.dono else "",
               "negocios": negocios.get(c.id, {}).get("negocios", 0),
               "vendido": negocios.get(c.id, {}).get("valor_ganho", Decimal("0")), "criado": c.criado_em}
              for c in leads]
    vendido = sum((li["vendido"] for li in linhas), Decimal("0"))
    return Resultado(
        [Coluna("empresa", "Empresa", "link"), Coluna("cnpj", "CNPJ"), Coluna("contato", "Contato"), Coluna("email", "E-mail"),
         Coluna("celular", "Telefone"), Coluna("segmento", "Segmento"), Coluna("porte", "Porte"), Coluna("cidade", "Cidade"),
         Coluna("uf", "UF"), Coluna("origem", "Origem"), Coluna("situacao", "Situação"), Coluna("motivo", "Motivo do descarte"),
         Coluna("dono", "Dono"), Coluna("negocios", "Negócios", "inteiro", True), Coluna("vendido", "Vendido", "dinheiro", True),
         Coluna("criado", "Entrou em", "data")],
        linhas, [("Leads", str(len(linhas))), ("Vendido para esses leads", brl(vendido))])
