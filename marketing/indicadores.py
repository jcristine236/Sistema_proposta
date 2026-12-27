"""Dashboard de Marketing: e-mails enviados, abertura, cliques, descadastros e cadências."""

from django.db.models import Count, Q

from marketing.models import Campanha, Envio, EstadoEnvio, EstadoInscricao, Inscricao, Supressao
from nucleo import indicadores as ind
from nucleo.eventos import fornecer
from nucleo.permissoes import pode


@fornecer("indicadores.marketing", modulo="marketing")
def painel(empresa, request, periodo: ind.Periodo):
    if not pode(request.usuario, "emails", "ver"):
        return None
    p, fatias = periodo, ind.baldes(periodo)
    enviados = list(Envio.objects.filter(empresa=empresa, estado=EstadoEnvio.ENVIADO, enviado_em__gte=p.anterior)
                    .values("enviado_em", "aberto_em", "clicado_em", "campanha_id", "inscricao_id"))
    atual = [e for e in enviados if e["enviado_em"] >= p.inicio]
    ant = [e for e in enviados if e["enviado_em"] < p.inicio]

    def taxa(lista, campo):
        return ind.pct(sum(1 for e in lista if e[campo]), len(lista))

    saidas = list(Supressao.objects.filter(empresa=empresa, criado_em__gte=p.anterior).values_list("criado_em", "motivo"))
    saidas_atual = [s for s in saidas if s[0] >= p.inicio]
    serie_env = ind.contar_por_balde([e["enviado_em"] for e in atual], fatias)
    serie_ab = ind.contar_por_balde([e["aberto_em"] for e in atual if e["aberto_em"]], fatias)
    ativas = Inscricao.objects.filter(empresa=empresa, estado=EstadoInscricao.ATIVA).count()
    kpis = [
        ind.kpi("E-mails enviados", str(len(atual)), f"{ativas} contato(s) em cadências agora", len(atual), len(ant), serie_env,
                link="/admin/marketing/campanhas"),
        ind.kpi("Taxa de abertura", f"{taxa(atual, 'aberto_em')}%" if atual else "—", "aproximada",
                taxa(atual, "aberto_em"), taxa(ant, "aberto_em")),
        ind.kpi("Taxa de cliques", f"{taxa(atual, 'clicado_em')}%" if atual else "—", "de quem recebeu",
                taxa(atual, "clicado_em"), taxa(ant, "clicado_em")),
        ind.kpi("Descadastros", str(len(saidas_atual)), "pediram para sair ou devolveram", len(saidas_atual),
                len(saidas) - len(saidas_atual), maior_e_melhor=False, link="/admin/marketing/descadastros"),
    ]
    env_x_ab = ind.colunas("Enviados x abertos", fatias, [("Enviados", serie_env, ind.COR_1), ("Abertos", serie_ab, ind.COR_2)])
    origem = [("Campanhas", sum(1 for e in atual if e["campanha_id"]), ind.COR_1),
              ("Cadências", sum(1 for e in atual if e["inscricao_id"]), ind.COR_2)]
    por_origem = ind.barras("De onde saíram os e-mails", origem)
    camps = list(Campanha.objects.filter(empresa=empresa, iniciada_em__gte=p.inicio).annotate(
        env=Count("envios", filter=Q(envios__estado=EstadoEnvio.ENVIADO)),
        ab=Count("envios", filter=Q(envios__aberto_em__isnull=False)),
        cl=Count("envios", filter=Q(envios__clicado_em__isnull=False))).order_by("-iniciada_em")[:10])
    tabela = ind.tabela("Campanhas do período", ["Campanha", "Enviados", "Abertura", "Cliques"],
                        [[c.nome, c.env, f"{ind.pct(c.ab, c.env)}%", f"{ind.pct(c.cl, c.env)}%"] for c in camps],
                        largura=1, vazio="Nenhuma campanha enviada no período.")
    saidas_motivo = {}
    for _, m in saidas_atual:
        saidas_motivo[m] = saidas_motivo.get(m, 0) + 1
    rot = dict(Supressao.Motivo.choices)
    motivos = ind.barras("Por que saíram", [(rot.get(m, m), n, ind.COR_RUIM) for m, n in saidas_motivo.items()])
    return {"chave": "marketing", "titulo": "Marketing", "link": "/admin/marketing/painel", "kpis": kpis,
            "graficos": [env_x_ab, por_origem, tabela, motivos], "destaque": env_x_ab}
