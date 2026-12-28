"""Painel de Leads: quantos entraram, de onde, quantos foram qualificados e passados para o comercial."""

from collections import Counter

from contatos.firmografia import PORTES, SITUACOES_LEAD
from contatos.models import Contato
from nucleo import indicadores as ind
from nucleo.eventos import fornecer
from nucleo.permissoes import pode


@fornecer("indicadores.leads", modulo="leads")
def painel(empresa, request, periodo: ind.Periodo):
    if not pode(request.usuario, "leads", "ver"):
        return None
    p, fatias = periodo, ind.baldes(periodo)
    base = Contato.objects.filter(empresa=empresa, excluido_em__isnull=True)
    leads = list(base.filter(situacao_lead__isnull=False, criado_em__gte=p.anterior)
                 .values("criado_em", "origem", "situacao_lead", "segmento", "porte"))
    atual = [x for x in leads if x["criado_em"] >= p.inicio]
    ant = [x for x in leads if x["criado_em"] < p.inicio]
    mud = list(base.filter(situacao_em__gte=p.anterior, situacao_lead__in=("qualificado", "descartado"))
               .values_list("situacao_em", "situacao_lead"))
    qualif = [d for d, s in mud if s == "qualificado" and d >= p.inicio]
    qualif_ant = [d for d, s in mud if s == "qualificado" and d < p.inicio]
    descart = [d for d, s in mud if s == "descartado" and d >= p.inicio]
    em_aberto = base.filter(situacao_lead__in=("novo", "contato")).count()
    serie_novos = ind.contar_por_balde([x["criado_em"] for x in atual], fatias)
    serie_qual = ind.contar_por_balde(qualif, fatias)
    taxa, taxa_ant = ind.pct(len(qualif), len(atual)), ind.pct(len(qualif_ant), len(ant))
    kpis = [
        ind.kpi("Leads novos", str(len(atual)), f"{em_aberto} em prospecção agora", len(atual), len(ant), serie_novos,
                link="/admin/leads/lista"),
        ind.kpi("Qualificados", str(len(qualif)), "passaram para o comercial ou foram aprovados", len(qualif),
                len(qualif_ant), serie_qual, link="/admin/leads/lista?situacao_lead=qualificado"),
        ind.kpi("Taxa de qualificação", f"{taxa}%" if atual else "—", "qualificados ÷ novos do período", taxa, taxa_ant),
        ind.kpi("Descartados", str(len(descart)), "sem perfil ou sem resposta", len(descart), None,
                maior_e_melhor=False, link="/admin/leads/lista?situacao_lead=descartado"),
    ]
    novos_x_qual = ind.colunas("Novos x qualificados", fatias,
                               [("Novos", serie_novos, ind.COR_1), ("Qualificados", serie_qual, ind.COR_2)])
    origens = Counter((x["origem"] or "Sem origem") for x in atual)
    por_origem = ind.barras("De onde vieram", [(o, n, ind.COR_1) for o, n in origens.most_common(8)])
    situ = Counter(base.filter(situacao_lead__isnull=False).values_list("situacao_lead", flat=True))
    por_situacao = ind.barras("Situação de todos os leads", [(SITUACOES_LEAD[k], situ.get(k, 0), ind.COR_2)
                                                           for k in SITUACOES_LEAD])
    nichos = Counter((x["segmento"] or "Não informado")[:40] for x in atual)
    tabela = ind.tabela("Nichos que mais entraram", ["Nicho", "Leads"], [[n, q] for n, q in nichos.most_common(8)],
                        vazio="Nenhum lead novo no período.")
    portes = Counter(PORTES.get(x["porte"] or "", "Não informado") for x in atual)
    por_porte = ind.barras("Porte dos leads novos", [(k, n, ind.COR_1) for k, n in portes.most_common()])
    return {"chave": "leads", "titulo": "Leads", "link": "/admin/leads/painel", "kpis": kpis,
            "graficos": [novos_x_qual, por_origem, por_situacao, tabela, por_porte], "destaque": novos_x_qual}
