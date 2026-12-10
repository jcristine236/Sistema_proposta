"""Relatórios básicos do Comercial: conversão por etapa, motivos de perda, tempo por etapa,
atividades por vendedor e previsão de receita por mês."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Avg, Count, Q, Sum
from django.shortcuts import render
from django.utils import timezone

from comercial.models import Funil, MudancaEtapa, Negocio, Status
from contatos.models import Atividade
from nucleo.auth import exige_sessao, filtro_escopo

PERIODOS = {"30": "Últimos 30 dias", "90": "Últimos 90 dias", "365": "Últimos 12 meses"}


@exige_sessao("negocios")
def relatorios(request):
    empresa = request.empresa
    funis = list(Funil.objects.filter(empresa=empresa, ativo=True))
    fid = request.GET.get("funil") or (funis[0].id if funis else "")
    funil = next((f for f in funis if f.id == fid), None)
    periodo = request.GET.get("periodo") if request.GET.get("periodo") in PERIODOS else "90"
    desde = timezone.now() - timedelta(days=int(periodo))
    base = Negocio.objects.filter(filtro_escopo(request, "negocios", "responsavel"), excluido_em__isnull=True)
    if funil:
        base = base.filter(funil=funil)
    criados = base.filter(criado_em__gte=desde)

    # Conversão: quantos negócios criados no período chegaram (passaram) por cada etapa
    etapas = list(funil.etapas.all()) if funil else []
    chegaram = defaultdict(set)
    for negocio_id, etapa_id in MudancaEtapa.objects.filter(negocio__in=criados).values_list("negocio_id", "para_etapa_id"):
        chegaram[etapa_id].add(negocio_id)
    ordem = {e.id: e.ordem for e in etapas}
    for n in criados.values("id", "etapa_id"):  # posição atual também conta para as etapas anteriores
        for e in etapas:
            if e.tipo == "aberta" and ordem.get(n["etapa_id"], -1) >= e.ordem:
                chegaram[e.id].add(n["id"])
    total = criados.count() or 1
    conversao = [{"etapa": e, "n": len(chegaram[e.id]), "pct": round(100 * len(chegaram[e.id]) / total)}
                 for e in etapas]

    tempos = {r["de_etapa_id"]: r["media"] for r in MudancaEtapa.objects.filter(negocio__in=base, em__gte=desde)
              .values("de_etapa_id").annotate(media=Avg("segundos_na_anterior"))}
    tempo_etapas = [{"etapa": e, "dias": round((tempos.get(e.id) or 0) / 86400, 1)} for e in etapas if e.tipo == "aberta"]

    fechados = base.filter(fechado_em__gte=desde)
    ganhos = fechados.filter(status=Status.GANHO)
    resumo = {
        "criados": criados.count(), "ganhos": ganhos.count(), "perdidos": fechados.filter(status=Status.PERDIDO).count(),
        "valor_ganho": ganhos.aggregate(v=Sum("valor_mensal"))["v"] or Decimal("0"),
        "valor_ganho_unico": ganhos.aggregate(v=Sum("valor_unico"))["v"] or Decimal("0"),
    }
    resumo["taxa"] = round(100 * resumo["ganhos"] / (resumo["ganhos"] + resumo["perdidos"])) \
        if resumo["ganhos"] + resumo["perdidos"] else 0
    ciclos = [(n.fechado_em - n.criado_em).days for n in ganhos.only("criado_em", "fechado_em")]
    resumo["ciclo"] = round(sum(ciclos) / len(ciclos), 1) if ciclos else 0

    motivos = list(fechados.filter(status=Status.PERDIDO).values("motivo_perda").annotate(n=Count("id")).order_by("-n"))
    maior = max((m["n"] for m in motivos), default=1)
    for m in motivos:
        m["pct"] = round(100 * m["n"] / maior)

    por_vendedor = list(base.filter(Q(criado_em__gte=desde) | Q(fechado_em__gte=desde))
                        .values("responsavel__nome").annotate(
                            criados=Count("id", filter=Q(criado_em__gte=desde)),
                            ganhos=Count("id", filter=Q(status=Status.GANHO, fechado_em__gte=desde)),
                            valor=Sum("valor_mensal", filter=Q(status=Status.GANHO, fechado_em__gte=desde)))
                        .order_by("-ganhos", "-criados"))
    atividades = dict(Atividade.objects.filter(empresa=empresa, criado_em__gte=desde, autor__isnull=False)
                      .values_list("autor__nome").annotate(n=Count("id")))
    for v in por_vendedor:
        v["atividades"] = atividades.get(v["responsavel__nome"], 0)

    # Previsão: abertos com previsão de fechamento, por mês, ponderado pela chance da etapa
    previsao = defaultdict(lambda: {"bruto": Decimal("0"), "ponderado": Decimal("0"), "n": 0})
    for n in base.filter(status=Status.ABERTO).select_related("etapa"):
        mes = (n.previsao_fechamento or timezone.localdate()).strftime("%Y-%m")
        previsao[mes]["bruto"] += n.valor_total
        previsao[mes]["ponderado"] += n.valor_total * n.etapa.probabilidade / 100
        previsao[mes]["n"] += 1
    previsao = [{"mes": f"{m[5:]}/{m[:4]}", **v} for m, v in sorted(previsao.items())][:12]

    return render(request, "comercial/relatorios.html", {
        "funis": funis, "funil": funil, "periodo": periodo, "periodos": PERIODOS, "resumo": resumo,
        "conversao": conversao, "tempo_etapas": tempo_etapas, "motivos": motivos, "por_vendedor": por_vendedor,
        "previsao": previsao,
    })
