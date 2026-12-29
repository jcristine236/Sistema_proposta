"""Relatórios de Marketing: campanhas, cadências, modelos de e-mail, descadastros e envios."""

from collections import defaultdict

from django.db.models import Count, Q

from marketing.models import (Cadencia, Campanha, Envio, EstadoEnvio, EstadoInscricao, Inscricao, ModeloEmail, StatusCampanha,
                              Supressao)
from nucleo import relatorios as rel
from nucleo.relatorios import Coluna, Filtro, Resultado, relatorio

ENVIADOS = (EstadoEnvio.ENVIADO, EstadoEnvio.DEVOLVIDO)


def _cadencias(empresa):
    return [(c.id, c.nome) for c in Cadencia.objects.filter(empresa=empresa).order_by("nome")]


def _taxas(env, ab, cl, resp, dev):
    return {"env": env, "ab": ab, "cl": cl, "resp": resp, "dev": dev, "t_ab": rel.pct(ab, env), "t_cl": rel.pct(cl, env),
            "t_resp": rel.pct(resp, env), "t_dev": rel.pct(dev, env)}


COLS_TAXAS = [Coluna("env", "Enviados", "inteiro", True), Coluna("ab", "Abertos", "inteiro", True),
              Coluna("t_ab", "% abertura", "pct"), Coluna("cl", "Cliques", "inteiro", True), Coluna("t_cl", "% cliques", "pct"),
              Coluna("resp", "Respostas", "inteiro", True), Coluna("t_resp", "% respostas", "pct"),
              Coluna("dev", "Devolvidos", "inteiro", True), Coluna("t_dev", "% devolvidos", "pct")]
CONTAGEM = {"e": Count("envios", filter=Q(envios__estado__in=ENVIADOS)),
            "a": Count("envios", filter=Q(envios__aberto_em__isnull=False)),
            "c": Count("envios", filter=Q(envios__clicado_em__isnull=False)),
            "r": Count("envios", filter=Q(envios__respondido_em__isnull=False)),
            "d": Count("envios", filter=Q(envios__estado=EstadoEnvio.DEVOLVIDO))}


@relatorio("marketing", "campanhas", "Campanhas de e-mail", "Cada campanha enviada no período: envios, aberturas, cliques, respostas e devoluções.",
           ("emails", "ver"), "marketing", por_responsavel=False, ordem=1)
def campanhas(ctx):
    lista = (Campanha.objects.filter(empresa=ctx.empresa, **ctx.no_periodo("iniciada_em")).exclude(status=StatusCampanha.RASCUNHO)
             .annotate(**CONTAGEM).order_by("-iniciada_em"))
    rot = dict(StatusCampanha.choices)
    linhas = [{"nome": (c.nome, f"/admin/marketing/campanhas/{c.id}"), "status": rot.get(c.status, c.status),
               "inicio": c.iniciada_em, **_taxas(c.e, c.a, c.c, c.r, c.d)} for c in lista]
    env = sum(li["env"] for li in linhas)
    return Resultado([Coluna("nome", "Campanha", "link"), Coluna("status", "Situação"), Coluna("inicio", "Enviada em", "data"),
                      *COLS_TAXAS], linhas,
                     [("Campanhas", str(len(linhas))), ("E-mails enviados", str(env)),
                      ("Abertura média", f"{rel.pct(sum(li['ab'] for li in linhas), env)}%".replace(".", ",")),
                      ("Cliques", str(sum(li["cl"] for li in linhas)))])


@relatorio("marketing", "cadencias", "Cadências", "Quem entrou em cada cadência, quantos concluíram, saíram ou responderam.",
           ("cadencias", "ver"), "marketing", [Filtro("cadencia", "Cadência", _cadencias)], ordem=2)
def cadencias(ctx):
    insc = Inscricao.objects.filter(empresa=ctx.empresa, **ctx.no_periodo("criado_em"))
    if ctx.responsavel:
        insc = insc.filter(responsavel_id=ctx.responsavel)
    if ctx.valores.get("cadencia"):
        insc = insc.filter(cadencia_id=ctx.valores["cadencia"])
    por = defaultdict(lambda: defaultdict(int))
    nomes = {}
    for cid, nome, estado in insc.values_list("cadencia_id", "cadencia__nome", "estado"):
        por[cid][estado] += 1
        por[cid]["total"] += 1
        nomes[cid] = nome
    envios = defaultdict(lambda: [0, 0, 0, 0, 0])
    for cid, estado, ab, cl, resp in (Envio.objects.filter(inscricao__in=insc, estado__in=ENVIADOS)
                                      .values_list("inscricao__cadencia_id", "estado", "aberto_em", "clicado_em", "respondido_em")):
        e = envios[cid]
        e[0] += 1
        e[1] += 1 if ab else 0
        e[2] += 1 if cl else 0
        e[3] += 1 if resp else 0
        e[4] += 1 if estado == EstadoEnvio.DEVOLVIDO else 0
    linhas = [{"nome": (nomes[cid], f"/admin/marketing/cadencias/{cid}"), "total": v["total"], "ativas": v[EstadoInscricao.ATIVA],
               "concluidas": v[EstadoInscricao.CONCLUIDA], "saiu": v[EstadoInscricao.SAIU], **_taxas(*envios[cid])}
              for cid, v in sorted(por.items(), key=lambda x: -x[1]["total"])]
    return Resultado([Coluna("nome", "Cadência", "link"), Coluna("total", "Entraram", "inteiro", True),
                      Coluna("ativas", "Em andamento", "inteiro", True), Coluna("concluidas", "Concluíram", "inteiro", True),
                      Coluna("saiu", "Saíram", "inteiro", True), *COLS_TAXAS], linhas,
                     [("Entraram em cadências", str(sum(li["total"] for li in linhas))),
                      ("Responderam", str(sum(li["resp"] for li in linhas)))])


@relatorio("marketing", "saidas", "Motivos de saída das cadências", "Por que os contatos saíram das cadências (respondeu, descadastrou, manual...).",
           ("cadencias", "ver"), "marketing", [Filtro("cadencia", "Cadência", _cadencias)], ordem=3)
def saidas(ctx):
    insc = Inscricao.objects.filter(empresa=ctx.empresa, estado=EstadoInscricao.SAIU, **ctx.no_periodo("atualizado_em"))
    if ctx.valores.get("cadencia"):
        insc = insc.filter(cadencia_id=ctx.valores["cadencia"])
    lista = list(insc.values("motivo_saida"))
    linhas = [{"motivo": m, "n": n, "pct": rel.pct(n, len(lista))} for m, n in rel.contar(lista, "motivo_saida")]
    return Resultado([Coluna("motivo", "Motivo"), Coluna("n", "Contatos", "inteiro", True), Coluna("pct", "%", "pct")],
                     linhas, [("Saíram", str(len(lista)))])


@relatorio("marketing", "modelos", "Desempenho dos modelos de e-mail", "Qual modelo abre, gera clique e resposta (campanhas e cadências).",
           ("emails", "ver"), "marketing", por_responsavel=False, ordem=4)
def modelos(ctx):
    por = defaultdict(lambda: [0, 0, 0, 0, 0])
    envs = Envio.objects.filter(empresa=ctx.empresa, estado__in=ENVIADOS, **ctx.no_periodo("enviado_em"))
    nomes = dict(ModeloEmail.objects.filter(empresa=ctx.empresa).values_list("id", "nome"))
    for mid_c, mid_p, assunto, estado, ab, cl, resp in envs.values_list("campanha__modelo_id", "inscricao__cadencia_id", "assunto",
                                                                         "estado", "aberto_em", "clicado_em", "respondido_em"):
        k = nomes.get(mid_c) or (assunto or "Sem assunto")[:80]
        e = por[k]
        e[0] += 1
        e[1] += 1 if ab else 0
        e[2] += 1 if cl else 0
        e[3] += 1 if resp else 0
        e[4] += 1 if estado == EstadoEnvio.DEVOLVIDO else 0
    linhas = [{"nome": k, **_taxas(*v)} for k, v in sorted(por.items(), key=lambda x: -x[1][0])]
    return Resultado([Coluna("nome", "Modelo / assunto"), *COLS_TAXAS], linhas, [("Modelos e assuntos", str(len(linhas)))],
                     nota="Nas cadências, o e-mail aparece pelo assunto enviado.")


@relatorio("marketing", "descadastros", "Descadastros e devoluções", "Quem saiu da lista de e-mails e por quê.",
           ("emails", "ver"), "marketing", por_responsavel=False, ordem=5)
def descadastros(ctx):
    rot = dict(Supressao.Motivo.choices)
    lista = list(Supressao.objects.filter(empresa=ctx.empresa, **ctx.no_periodo("criado_em")).order_by("-criado_em"))
    linhas = [{"email": s.email, "motivo": rot.get(s.motivo, s.motivo), "quando": s.criado_em} for s in lista]
    cont = rel.contar(linhas, "motivo")
    return Resultado([Coluna("email", "E-mail"), Coluna("motivo", "Motivo"), Coluna("quando", "Quando", "datahora")], linhas,
                     [("Saíram da lista", str(len(linhas)))] + [(m, str(n)) for m, n in cont[:3]])


@relatorio("marketing", "envios", "Todos os e-mails enviados", "Cada e-mail enviado no período, com abertura, clique, resposta e devolução.",
           ("emails", "ver"), "marketing", ordem=6)
def envios(ctx):
    qs = Envio.objects.filter(empresa=ctx.empresa, **ctx.no_periodo("enviado_em")).exclude(estado=EstadoEnvio.FILA)
    if ctx.responsavel:
        qs = qs.filter(remetente_id=ctx.responsavel)
    rot = dict(EstadoEnvio.choices)
    lista = qs.select_related("campanha", "inscricao__cadencia", "remetente").order_by("-enviado_em")[:rel_max()]
    linhas = [{"para": e.email, "nome": e.nome, "assunto": e.assunto,
               "origem": e.campanha.nome if e.campanha else (e.inscricao.cadencia.nome if e.inscricao else "Avulso"),
               "remetente": e.remetente.nome if e.remetente else "", "estado": rot.get(e.estado, e.estado),
               "enviado": e.enviado_em, "aberto": e.aberto_em, "clicado": e.clicado_em, "respondido": e.respondido_em}
              for e in lista]
    env = [li for li in linhas if li["estado"] == rot[EstadoEnvio.ENVIADO]]
    return Resultado([Coluna("para", "Para"), Coluna("nome", "Nome"), Coluna("assunto", "Assunto"), Coluna("origem", "Campanha / cadência"),
                      Coluna("remetente", "Remetente"), Coluna("estado", "Situação"), Coluna("enviado", "Enviado em", "datahora"),
                      Coluna("aberto", "Aberto em", "datahora"), Coluna("clicado", "Clicado em", "datahora"),
                      Coluna("respondido", "Respondido em", "datahora")], linhas,
                     [("E-mails", str(len(linhas))), ("Abertos", str(sum(1 for li in env if li["aberto"]))),
                      ("Respondidos", str(sum(1 for li in env if li["respondido"])))])


def rel_max():
    return 50_000
