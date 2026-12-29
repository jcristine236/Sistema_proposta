"""Relatórios de Conversas: volume por canal, tempo de resposta por pessoa, aguardando resposta e conversas."""

from collections import defaultdict

from django.utils import timezone

from conversas.indicadores import tempos_de_resposta
from conversas.models import Canal, Direcao, Mensagem, Origem
from conversas.ouvintes import visiveis
from nucleo import relatorios as rel
from nucleo.relatorios import Coluna, Filtro, Resultado, relatorio

PERM = ("conversas", "ver")


def _canais(_empresa):
    return [(c.value, c.label) for c in Canal]


CANAL = Filtro("canal", "Canal", _canais)


def conversas(ctx):
    qs = visiveis(ctx.empresa, ctx.usuario)
    if ctx.responsavel:
        qs = qs.filter(responsavel_id=ctx.responsavel)
    if ctx.valores.get("canal"):
        qs = qs.filter(canal=ctx.valores["canal"])
    return qs


def mensagens(ctx):
    return Mensagem.objects.filter(empresa=ctx.empresa, conversa_id__in=conversas(ctx).values("id"), **ctx.no_periodo("data"))


@relatorio("conversas", "canais", "Mensagens por canal", "Recebidas e enviadas em cada canal, e o tempo médio de resposta.",
           PERM, "conversas", [CANAL], ordem=1)
def canais(ctx):
    msgs = list(mensagens(ctx).values("conversa_id", "direcao", "data", "conversa__canal"))
    rot = dict(Canal.choices)
    por = defaultdict(lambda: {"rec": 0, "env": 0, "conversas": set(), "msgs": []})
    for m in msgs:
        v = por[m["conversa__canal"]]
        v["rec" if m["direcao"] == Direcao.ENTRADA else "env"] += 1
        v["conversas"].add(m["conversa_id"])
        v["msgs"].append(m)
    linhas = [{"canal": rot.get(k, k), "conversas": len(v["conversas"]), "rec": v["rec"], "env": v["env"],
               "tempo": rel.media([h for _, h in tempos_de_resposta(v["msgs"])])} for k, v in
              sorted(por.items(), key=lambda x: -x[1]["rec"])]
    t = rel.media([h for _, h in tempos_de_resposta(msgs)])
    return Resultado(
        [Coluna("canal", "Canal"), Coluna("conversas", "Conversas", "inteiro", True), Coluna("rec", "Recebidas", "inteiro", True),
         Coluna("env", "Enviadas", "inteiro", True), Coluna("tempo", "Tempo médio de resposta", "horas")],
        linhas, [("Recebidas", str(sum(li["rec"] for li in linhas))), ("Enviadas", str(sum(li["env"] for li in linhas))),
                 ("Tempo médio de resposta", rel.formatar(t, "horas") if t is not None else "—")])


@relatorio("conversas", "atendimento", "Atendimento por pessoa", "Quantas mensagens cada pessoa respondeu e em quanto tempo.",
           PERM, "conversas", [CANAL], ordem=2)
def atendimento(ctx):
    msgs = list(mensagens(ctx).values("conversa_id", "direcao", "data", "autor__nome", "conversa__responsavel__nome",
                                      "origem"))
    tempos = defaultdict(list)
    dono = {m["conversa_id"]: m["conversa__responsavel__nome"] or "Sem responsável" for m in msgs}
    for cid, h in tempos_de_resposta(msgs):
        tempos[dono.get(cid, "Sem responsável")].append(h)
    por = defaultdict(lambda: {"env": 0, "auto": 0, "conversas": set()})
    for m in msgs:
        if m["direcao"] != Direcao.SAIDA:
            continue
        auto = m["origem"] in (Origem.CADENCIA, Origem.CAMPANHA)
        nome = m["autor__nome"] or dono.get(m["conversa_id"], "Sem responsável")
        por[nome]["auto" if auto else "env"] += 1
        por[nome]["conversas"].add(m["conversa_id"])
    nomes = set(por) | set(tempos)
    linhas = [{"nome": k, "env": por[k]["env"], "auto": por[k]["auto"], "conversas": len(por[k]["conversas"]),
               "tempo": rel.media(tempos.get(k, [])), "respostas": len(tempos.get(k, []))}
              for k in sorted(nomes, key=lambda k: -por[k]["env"])]
    return Resultado(
        [Coluna("nome", "Pessoa"), Coluna("conversas", "Conversas atendidas", "inteiro", True),
         Coluna("env", "Mensagens escritas", "inteiro", True), Coluna("auto", "Automáticas (cadência/campanha)", "inteiro", True),
         Coluna("respostas", "Respostas a leads", "inteiro", True), Coluna("tempo", "Tempo médio de resposta", "horas")],
        linhas, [("Pessoas", str(len(linhas)))])


@relatorio("conversas", "aguardando", "Aguardando resposta", "Conversas em que a última mensagem é do lead e ninguém respondeu.",
           PERM, "conversas", [CANAL], ordem=3)
def aguardando(ctx):
    agora = timezone.now()
    rot = dict(Canal.choices)
    lista = conversas(ctx).filter(ultima_direcao=Direcao.ENTRADA, arquivada=False).select_related("responsavel").order_by("ultima_em")
    linhas = [{"quem": (c.nome or c.email or "Sem nome", f"/admin/conversas?c={c.id}"), "canal": rot.get(c.canal, c.canal),
               "assunto": c.assunto or c.previa[:80], "responsavel": c.responsavel.nome if c.responsavel else "Sem responsável",
               "desde": c.ultima_em, "espera": round((agora - c.ultima_em).total_seconds() / 3600, 1) if c.ultima_em else None}
              for c in lista]
    mais = sum(1 for li in linhas if (li["espera"] or 0) >= 24)
    return Resultado(
        [Coluna("quem", "Contato", "link"), Coluna("canal", "Canal"), Coluna("assunto", "Assunto / última mensagem"),
         Coluna("responsavel", "Responsável"), Coluna("desde", "Mensagem do lead em", "datahora"),
         Coluna("espera", "Esperando há", "horas")],
        linhas, [("Aguardando", str(len(linhas))), ("Há mais de 24 h", str(mais))],
        nota="Retrato de agora: o período não se aplica a este relatório.")


@relatorio("conversas", "lista", "Conversas do período", "Cada conversa com mensagens no período: canal, responsável e volume.",
           PERM, "conversas", [CANAL], ordem=4)
def lista(ctx):
    rot = dict(Canal.choices)
    por = defaultdict(lambda: {"rec": 0, "env": 0})
    for cid, d in mensagens(ctx).values_list("conversa_id", "direcao"):
        por[cid]["rec" if d == Direcao.ENTRADA else "env"] += 1
    lista = conversas(ctx).filter(id__in=list(por)).select_related("responsavel").order_by("-ultima_em")
    linhas = [{"quem": (c.nome or c.email or "Sem nome", f"/admin/conversas?c={c.id}"), "canal": rot.get(c.canal, c.canal),
               "email": c.email, "assunto": c.assunto, "responsavel": c.responsavel.nome if c.responsavel else "",
               "rec": por[c.id]["rec"], "env": por[c.id]["env"], "ultima": c.ultima_em} for c in lista]
    return Resultado(
        [Coluna("quem", "Contato", "link"), Coluna("canal", "Canal"), Coluna("email", "E-mail / número"),
         Coluna("assunto", "Assunto"), Coluna("responsavel", "Responsável"), Coluna("rec", "Recebidas", "inteiro", True),
         Coluna("env", "Enviadas", "inteiro", True), Coluna("ultima", "Última mensagem", "datahora")],
        linhas, [("Conversas", str(len(linhas)))])
