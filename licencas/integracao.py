"""Como o módulo Vencimentos se pluga no portal (registrado em apps.py)."""
from datetime import timedelta

from django.db.models import Count, Min, Q, Sum
from django.urls import reverse

from cadastros.models import Categoria
from core.datas import MESES_ABREV, hoje, marco_atual, somar_meses
from core.registro import ItemAviso, Resultado

from .forms import BaixaForm  # noqa: F401  (usado no template da aba)
from .models import Licenca, Notificacao, Situacao, filtro_situacao


def contagem(qs, ref):
    return {s: qs.filter(filtro_situacao(s, ref)).count() for s in Situacao.values}


def contador_menu(request):
    if not request.user.has_perm("licencas.view_licenca"):
        return None
    return Licenca.objects.filter(ativo=True, vencimento__lte=hoje() + timedelta(days=30)).count() or None


# ---------------------------------------------------------------- tela inicial


def bloco_inicio(request):
    ref = hoje()
    todas = Licenca.objects.select_related("cliente", "tipo")
    ativas = todas.filter(ativo=True)
    cont = contagem(todas, ref)

    inicio = ref.replace(day=1)
    meses = [somar_meses(inicio, i) for i in range(12)]
    por_mes = {(m.year, m.month): 0 for m in meses}
    for v in ativas.filter(vencimento__gte=ref, vencimento__lt=somar_meses(inicio, 12)).values_list("vencimento", flat=True):
        por_mes[(v.year, v.month)] += 1
    grafico = {"labels": [f"{MESES_ABREV[m.month - 1]}/{str(m.year)[2:]}" for m in meses],
               "params": [f"{m:%Y-%m}" for m in meses], "valores": [por_mes[(m.year, m.month)] for m in meses]}

    tipos = list(Categoria.objects.annotate(
        total=Count("licencas", filter=Q(licencas__ativo=True)),
        pendentes=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__lte=ref + timedelta(days=30))),
    ).filter(total__gt=0).order_by("-total"))

    from django.db.models import F
    sem_consulta = ativas.filter(consulta_tipo="").filter(Q(tipo__nome__istartswith="dom") | Q(produto__icontains="registro.br")).count()
    problema = ativas.exclude(consulta_tipo="").filter(Q(consulta_ok=False) | (Q(consulta_vencimento__isnull=False)
                                                                              & ~Q(consulta_vencimento=F("vencimento")))).count()
    return {
        "sem_consulta": sem_consulta, "consulta_problema": problema,
        "ref": ref, "cont": cont, "total_ativas": ativas.count(),
        "valor_30": ativas.filter(vencimento__gte=ref, vencimento__lte=ref + timedelta(days=30)).aggregate(s=Sum("valor"))["s"],
        "proximos": ativas.filter(vencimento__gte=ref).order_by("vencimento", "cliente__nome")[:8],
        "vencidas": ativas.filter(vencimento__lt=ref).order_by("vencimento")[:8],
        "tipos": tipos, "maximo": tipos[0].total if tipos else 1,
        "grafico": grafico, "script": "licencas/inicio_script.html",
    }


# ---------------------------------------------------------------- painel do cliente


def aba_contexto(request, cliente):
    from .views import contexto_filtros, filtrar
    qs, ordem = filtrar(request, Licenca.objects.filter(cliente=cliente))
    ctx = {"vencimentos": qs, "ordem": ordem, "cont": contagem(Licenca.objects.filter(cliente=cliente), hoje())}
    ctx.update(contexto_filtros(request))
    return ctx


def aba_contador(cliente):
    return cliente.licencas.filter(ativo=True).count()


def resumo(cliente):
    ref = hoje()
    qs = Licenca.objects.filter(cliente=cliente)
    c = contagem(qs, ref)
    cards = [{"rotulo": "Vencimentos", "valor": qs.filter(ativo=True).count(), "classe": "primary", "icone": "bi-calendar-check"}]
    if c["vencida"]:
        cards.append({"rotulo": "Vencidos", "valor": c["vencida"], "classe": "critical", "icone": "bi-x-octagon-fill",
                      "url": "?aba=vencimentos&situacao=vencida"})
    pend = c["critico"] + c["atencao"]
    cards.append({"rotulo": "Vencem em 30 dias", "detalhe": "a renovar", "valor": pend, "classe": "warning" if pend else "good", "icone": "bi-clock-fill",
                  "url": "?aba=vencimentos&situacao=pendentes"})
    prox = qs.filter(ativo=True, vencimento__gte=ref).order_by("vencimento").first()
    if prox:
        cards.append({"rotulo": "Próximo vencimento", "valor": f"{prox.vencimento:%d/%m}", "classe": "neutral",
                      "icone": "bi-hourglass-split", "detalhe": prox.produto, "url": prox.get_absolute_url()})
    return cards


def indicadores(ids, ref):
    linhas = (Licenca.objects.filter(cliente_id__in=ids, ativo=True).values("cliente_id").annotate(
        itens=Count("id"),
        vencidas=Count("id", filter=Q(vencimento__lt=ref)),
        proximas=Count("id", filter=Q(vencimento__gte=ref, vencimento__lte=ref + timedelta(days=30))),
        sem_data=Count("id", filter=Q(vencimento__isnull=True)),
        proximo=Min("vencimento", filter=Q(vencimento__gte=ref)),
    ))
    return {l.pop("cliente_id"): l for l in linhas}


# ---------------------------------------------------------------- busca


def buscar(q):
    qs = (Licenca.objects.filter(Q(produto__icontains=q) | Q(numero_serie__icontains=q) | Q(cliente__nome__icontains=q))
          .select_related("cliente", "tipo").order_by("cliente__nome")[:15])
    return [Resultado("Vencimentos", l.produto, l.get_absolute_url(),
                      f"{l.cliente} · {l.vencimento:%d/%m/%Y}" if l.vencimento else f"{l.cliente} · sem data",
                      l.tipo.icone) for l in qs]


# ---------------------------------------------------------------- avisos por e-mail


def avisos_pendentes(ref, marcos):
    qs = (Licenca.objects.filter(ativo=True, avisar=True, vencimento__isnull=False)
          .select_related("cliente", "tipo").order_by("vencimento"))
    enviados = set(Notificacao.objects.filter(licenca__in=qs).values_list("licenca_id", "vencimento", "marco"))
    out = []
    for l in qs:
        m = marco_atual(l.vencimento, ref, marcos)
        if m and (l.id, l.vencimento, m) not in enviados:
            out.append(ItemAviso("Vencimento", l.cliente.nome, l.produto, l.observacoes, l.vencimento,
                                 (l.vencimento - ref).days, reverse("licencas:detalhe", args=[l.pk]), l, m))
    return out


def avisos_registrar(itens):
    Notificacao.objects.bulk_create([Notificacao(licenca=i.obj, vencimento=i.vencimento, marco=i.marco) for i in itens],
                                    ignore_conflicts=True)
