"""Dashboard de Propostas: envio, abertura, leitura, aceite, recusas e seções mais lidas."""

from collections import Counter, defaultdict

from django.db.models import Sum

from nucleo import indicadores as ind
from nucleo.eventos import fornecer
from nucleo.formato import duracao
from nucleo.permissoes import pode
from propostas.models import Evento, Proposta, StatusProposta, TempoSecao, Visualizacao

STATUS = dict(StatusProposta.choices)
CORES_STATUS = {"PUBLICADA": "#2257c9", "ABERTA": "#d97706", "ACEITA": "#16a34a", "RECUSADA": "#dc2626",
                "EXPIRADA": "#94a3b8", "RASCUNHO": "#cbd5e1"}
EVENTOS = {"ABERTA": "Cliente abriu a proposta", "REABERTA": "Cliente voltou à proposta", "COMENTARIO": "Comentário do cliente",
           "ACEITA": "Proposta aceita", "RECUSADA": "Proposta recusada", "EDITADA": "Proposta editada",
           "CONTRATO_ENVIADO": "Contrato enviado", "CONTRATO_ASSINADO": "Contrato assinado",
           "CONTRATO_CANCELADO": "Contrato cancelado"}


@fornecer("indicadores.propostas", modulo="propostas")
def painel(empresa, request, periodo: ind.Periodo):
    if not pode(request.usuario, "painel", "ver"):
        return None
    from nucleo.auth import filtro_propostas
    from propostas.views.proposta_detalhe import _rotulo_secao

    p, fatias = periodo, ind.baldes(periodo)
    filtro = filtro_propostas(request)
    janela = list(Proposta.objects.filter(filtro, publicada_em__gte=p.anterior)
                  .values("id", "status", "valor_mensal", "publicada_em", "primeira_abertura_em", "decidida_em",
                          "motivo_recusa", "autor__nome"))
    atual = [x for x in janela if x["publicada_em"] >= p.inicio]
    ant = [x for x in janela if x["publicada_em"] < p.inicio]

    def aceitas(lista):
        return [x for x in lista if x["status"] == StatusProposta.ACEITA]

    def abertas(lista):
        return [x for x in lista if x["primeira_abertura_em"]]

    def mensal(lista):
        return ind.soma(x["valor_mensal"] for x in lista)

    tempo = dict(Visualizacao.objects.filter(proposta_id__in=[x["id"] for x in janela])
                 .values_list("proposta_id").annotate(t=Sum("tempo_total_seg")))
    leit = [tempo[x["id"]] for x in atual if tempo.get(x["id"])]
    leit_ant = [tempo[x["id"]] for x in ant if tempo.get(x["id"])]
    media = sum(leit) / len(leit) if leit else 0
    media_ant = sum(leit_ant) / len(leit_ant) if leit_ant else 0
    conv, conv_ant = ind.pct(len(aceitas(atual)), len(atual)), ind.pct(len(aceitas(ant)), len(ant))
    abert, abert_ant = ind.pct(len(abertas(atual)), len(atual)), ind.pct(len(abertas(ant)), len(ant))
    pendentes = list(Proposta.objects.filter(filtro, status=StatusProposta.PUBLICADA).order_by("publicada_em")[:6])

    serie_env = ind.contar_por_balde([x["publicada_em"] for x in atual], fatias)
    serie_ac = ind.contar_por_balde([x["decidida_em"] for x in aceitas(janela)], fatias)
    lnk = "/admin/propostas"
    kpis = [
        ind.kpi("Propostas enviadas", str(len(atual)), p.rotulo.lower(), len(atual), len(ant), serie_env, link=lnk),
        ind.kpi("Taxa de abertura", f"{abert}%" if atual else "—", f"{len(abertas(atual))} aberta(s)", abert, abert_ant),
        ind.kpi("Conversão", f"{conv}%" if atual else "—", f"{len(aceitas(atual))} aceita(s)", conv, conv_ant,
                link=f"{lnk}?status=ACEITA"),
        ind.kpi("Tempo médio de leitura", duracao(media) if media else "—", "por proposta aberta", media, media_ant),
        ind.kpi("Mensalidade enviada", ind.dinheiro(mensal(atual)), "soma das propostas", mensal(atual), mensal(ant)),
        ind.kpi("Mensalidade fechada", ind.dinheiro(mensal(aceitas(atual))), "propostas aceitas",
                mensal(aceitas(atual)), mensal(aceitas(ant)), serie_ac),
        ind.kpi("Ticket médio", ind.dinheiro(mensal(atual) / len(atual)) if atual else "—", "mensal",
                mensal(atual) / len(atual) if atual else 0, mensal(ant) / len(ant) if ant else 0),
        ind.kpi("Aguardando abertura", str(len(pendentes)), "enviadas e não abertas", link=f"{lnk}?status=PUBLICADA"),
    ]

    env_x_ac = ind.colunas("Enviadas x aceitas", fatias, [("Enviadas", serie_env, ind.COR_1), ("Aceitas", serie_ac, ind.COR_2)])
    etapas = [("Enviadas", len(atual)), ("Abertas", len(abertas(atual))), ("Aceitas", len(aceitas(atual)))]
    funil = ind.barras("Do envio ao aceite", [(r, n, c) for (r, n), c in zip(etapas, (ind.COR_1, "#d97706", "#16a34a"))],
                       sub=["", f"{abert}% das enviadas", f"{conv}% das enviadas"])
    status = Counter(x["status"] for x in atual)
    por_status = ind.barras("Situação das propostas do período",
                            [(STATUS[s], status[s], CORES_STATUS[s]) for s in CORES_STATUS if status.get(s)])
    secoes = (TempoSecao.objects.filter(visualizacao__proposta_id__in=[x["id"] for x in atual])
              .values("secao").annotate(t=Sum("segundos")).order_by("-t")[:8])
    nomes = {}
    for snap in Proposta.objects.filter(id__in=[x["id"] for x in atual]).values_list("snapshot", flat=True):
        for s in (snap or {}).get("secoes", []) if isinstance(snap, dict) else []:
            if isinstance(s, dict) and s.get("id") and s["id"] not in nomes:
                nomes[s["id"]] = _rotulo_secao(s)
    lidas = ind.barras("Seções mais lidas pelos clientes",
                       [(nomes.get(s["secao"]) or s["secao"].replace("-", " ").capitalize(), s["t"], ind.COR_1)
                        for s in secoes],
                       formato=lambda v: duracao(v), nota="Tempo total de leitura somando todos os clientes.")
    motivos = Counter(x["motivo_recusa"] or "Sem motivo" for x in atual if x["status"] == StatusProposta.RECUSADA).most_common(6)
    recusas = ind.barras("Motivos de recusa", [(m, n, ind.COR_RUIM) for m, n in motivos])

    vend = defaultdict(lambda: {"env": 0, "ac": 0, "valor": 0.0})
    for x in atual:
        v = vend[x["autor__nome"]]
        v["env"] += 1
        if x["status"] == StatusProposta.ACEITA:
            v["ac"] += 1
            v["valor"] += float(x["valor_mensal"] or 0)
    linhas = [[n, v["env"], v["ac"], f"{ind.pct(v['ac'], v['env'])}%", ind.dinheiro(v["valor"])]
              for n, v in sorted(vend.items(), key=lambda i: (-i[1]["valor"], -i[1]["env"]))]
    vendedores = ind.tabela("Por vendedor", ["Vendedor", "Enviadas", "Aceitas", "Conversão", "Mensalidade fechada"], linhas)

    eventos = (Evento.objects.filter(proposta__in=Proposta.objects.filter(filtro), tipo__in=list(EVENTOS))
               .select_related("proposta").order_by("-criado_em")[:10])
    recentes = ind.lista("Atividade recente", [
        {"quando": e.criado_em, "texto": f"{EVENTOS[e.tipo]} · {e.proposta.cliente_nome}", "link": f"/admin/propostas/{e.proposta_id}",
         "extra": e.proposta.codigo} for e in eventos], vazio="Nenhuma atividade ainda. Envie uma proposta para começar.")
    nao_abertas = ind.lista("Ainda não abertas", [
        {"quando": x.publicada_em, "texto": x.cliente_nome, "link": f"/admin/propostas/{x.id}", "extra": x.codigo}
        for x in pendentes], vazio="Tudo em dia.")

    return {"chave": "propostas", "titulo": "Propostas", "link": "/admin/propostas/painel", "kpis": kpis,
            "graficos": [env_x_ac, funil, por_status, lidas, recusas, vendedores, recentes, nao_abertas],
            "destaque": env_x_ac}
