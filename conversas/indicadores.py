"""Dashboard de Conversas: volume por canal, tempo de resposta e quem está aguardando retorno."""

from conversas.models import Canal, Direcao, Mensagem
from conversas.ouvintes import visiveis
from nucleo import indicadores as ind
from nucleo.eventos import fornecer
from nucleo.permissoes import pode


def tempos_de_resposta(msgs) -> list[tuple[str, float]]:
    """(conversa_id, horas) de cada mensagem recebida que teve resposta nossa depois."""
    por_conversa = {}
    for m in sorted(msgs, key=lambda m: m["data"]):
        por_conversa.setdefault(m["conversa_id"], []).append(m)
    saida = []
    for cid, lista in por_conversa.items():
        aguardando = None
        for m in lista:
            if m["direcao"] == Direcao.ENTRADA:
                aguardando = aguardando or m["data"]
            elif aguardando:
                saida.append((cid, (m["data"] - aguardando).total_seconds() / 3600))
                aguardando = None
    return saida


def horas(h) -> str:
    if h is None:
        return "—"
    if h < 1:
        return f"{max(1, round(h * 60))} min"
    if h < 48:
        return f"{h:.1f} h".replace(".", ",")
    return f"{h / 24:.0f} dias"


def media(valores):
    return sum(valores) / len(valores) if valores else None


@fornecer("indicadores.conversas", modulo="conversas")
def painel(empresa, request, periodo: ind.Periodo):
    if not pode(request.usuario, "conversas", "ver"):
        return None
    p, fatias = periodo, ind.baldes(periodo)
    conversas = visiveis(empresa, request.usuario)
    ids = conversas.values("id")
    msgs = list(Mensagem.objects.filter(empresa=empresa, conversa_id__in=ids, data__gte=p.anterior)
                .values("conversa_id", "direcao", "data", "conversa__canal", "autor__nome"))
    atual = [m for m in msgs if m["data"] >= p.inicio]
    ant = [m for m in msgs if m["data"] < p.inicio]
    rec = [m for m in atual if m["direcao"] == Direcao.ENTRADA]
    env = [m for m in atual if m["direcao"] == Direcao.SAIDA]
    rec_ant = sum(1 for m in ant if m["direcao"] == Direcao.ENTRADA)
    env_ant = sum(1 for m in ant if m["direcao"] == Direcao.SAIDA)
    t_atual = [h for _, h in tempos_de_resposta(atual)]
    t_ant = [h for _, h in tempos_de_resposta(ant)]
    novas = conversas.filter(criado_em__gte=p.inicio).count()
    novas_ant = conversas.filter(criado_em__gte=p.anterior, criado_em__lt=p.inicio).count()
    aguardando = conversas.filter(ultima_direcao=Direcao.ENTRADA, arquivada=False)
    serie_rec = ind.contar_por_balde([m["data"] for m in rec], fatias)
    serie_env = ind.contar_por_balde([m["data"] for m in env], fatias)
    kpis = [
        ind.kpi("Mensagens recebidas", str(len(rec)), f"{novas} conversa(s) nova(s)", len(rec), rec_ant, serie_rec,
                link="/admin/conversas"),
        ind.kpi("Mensagens enviadas", str(len(env)), "pelo time e automáticas", len(env), env_ant, serie_env),
        ind.kpi("Tempo médio de resposta", horas(media(t_atual)), "da mensagem do lead até a nossa",
                media(t_atual) or 0, media(t_ant) or 0, maior_e_melhor=False),
        ind.kpi("Aguardando resposta", str(aguardando.count()), "última mensagem é do lead",
                link="/admin/conversas?ver=aguardando"),
        ind.kpi("Conversas novas", str(novas), "no período", novas, novas_ant),
    ]
    volume = ind.colunas("Recebidas x enviadas", fatias,
                         [("Recebidas", serie_rec, ind.COR_1), ("Enviadas", serie_env, ind.COR_2)])
    rot = dict(Canal.choices)
    por_canal = {}
    for m in rec:
        por_canal[m["conversa__canal"]] = por_canal.get(m["conversa__canal"], 0) + 1
    canais = ind.barras("Recebidas por canal", [(rot.get(c, c), n, ind.COR_1) for c, n in
                                                 sorted(por_canal.items(), key=lambda x: -x[1])],
                        nota="" if por_canal else "Conecte WhatsApp, e-mail e redes em Conversas → Canais.")
    por_pessoa = {}
    for m in env:
        nome = m["autor__nome"] or "Automático"
        por_pessoa[nome] = por_pessoa.get(nome, 0) + 1
    pessoas = ind.tabela("Quem respondeu", ["Pessoa", "Mensagens enviadas"],
                         [[n, q] for n, q in sorted(por_pessoa.items(), key=lambda x: -x[1])[:10]])
    fila = ind.lista("Aguardando resposta há mais tempo", [
        {"quando": c.ultima_em, "texto": c.nome or c.email or "Sem nome", "extra": f"{rot.get(c.canal, c.canal)} · {c.previa[:60]}",
         "link": f"/admin/conversas?c={c.id}"} for c in aguardando.order_by("ultima_em")[:8]],
        vazio="Ninguém esperando resposta.")
    return {"chave": "conversas", "titulo": "Conversas", "link": "/admin/conversas/painel", "kpis": kpis,
            "graficos": [volume, canais, pessoas, fila], "destaque": volume}
