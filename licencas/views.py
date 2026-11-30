import csv
import json
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, F, Min, ProtectedError, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import BaixaForm, ClienteForm, LicencaForm, TipoLicencaForm
from .models import Cliente, Licenca, Renovacao, Situacao, SITUACAO_ICONE, TipoLicenca, filtro_situacao, hoje
from .servicos import somar_meses

MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

ORDENACOES = {
    "proximo": ("Vencimento mais próximo", [F("vencimento").asc(nulls_last=True), "cliente__nome"]),
    "distante": ("Vencimento mais distante", [F("vencimento").desc(nulls_last=True), "cliente__nome"]),
    "cliente": ("Cliente (A–Z)", ["cliente__nome", F("vencimento").asc(nulls_last=True)]),
    "produto": ("Produto (A–Z)", ["produto", "cliente__nome"]),
    "atualizado": ("Atualizadas recentemente", ["-atualizado_em"]),
}


def contagem_situacoes(qs, ref):
    return {s: qs.filter(filtro_situacao(s, ref)).count() for s in Situacao.values}


# ---------------------------------------------------------------- dashboard
@login_required
def dashboard(request):
    ref = hoje()
    todas = Licenca.objects.select_related("cliente", "tipo")
    ativas = todas.filter(ativo=True)
    cont = contagem_situacoes(todas, ref)

    # vencimentos por mês nos próximos 12 meses
    inicio = ref.replace(day=1)
    meses = [somar_meses(inicio, i) for i in range(12)]
    fim = somar_meses(inicio, 12)
    por_mes = {(m.year, m.month): 0 for m in meses}
    for v in ativas.filter(vencimento__gte=ref, vencimento__lt=fim).values_list("vencimento", flat=True):
        por_mes[(v.year, v.month)] += 1
    grafico_meses = {
        "labels": [f"{MESES_ABREV[m.month - 1]}/{str(m.year)[2:]}" for m in meses],
        "params": [f"{m:%Y-%m}" for m in meses],
        "valores": [por_mes[(m.year, m.month)] for m in meses],
    }

    tipos = (TipoLicenca.objects.annotate(
        total=Count("licencas", filter=Q(licencas__ativo=True)),
        pendentes=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__lte=ref + timedelta(days=30))),
    ).filter(total__gt=0).order_by("-total"))
    grafico_tipos = {
        "labels": [t.nome for t in tipos], "valores": [t.total for t in tipos],
        "cores": [t.cor for t in tipos], "ids": [t.id for t in tipos],
    }

    clientes_atencao = (Cliente.objects.annotate(
        vencidas=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__lt=ref)),
        proximas=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__gte=ref,
                                            licencas__vencimento__lte=ref + timedelta(days=30))),
        proximo_venc=Min("licencas__vencimento", filter=Q(licencas__ativo=True, licencas__vencimento__gte=ref)),
    ).filter(Q(vencidas__gt=0) | Q(proximas__gt=0)).order_by("-vencidas", "-proximas", "nome")[:8])

    valor_30 = ativas.filter(vencimento__gte=ref, vencimento__lte=ref + timedelta(days=30)).aggregate(s=Sum("valor"))["s"]

    ctx = {
        "ref": ref,
        "cont": cont,
        "total_ativas": ativas.count(),
        "total_clientes": Cliente.objects.filter(ativo=True).count(),
        "proximos": ativas.filter(vencimento__gte=ref).order_by("vencimento", "cliente__nome")[:8],
        "vencidas": ativas.filter(vencimento__lt=ref).order_by("vencimento")[:8],
        "clientes_atencao": clientes_atencao,
        "tipos": tipos,
        "valor_30": valor_30,
        "grafico_meses": json.dumps(grafico_meses),
        "grafico_tipos": json.dumps(grafico_tipos),
    }
    return render(request, "licencas/dashboard.html", ctx)


# ---------------------------------------------------------------- licenças
def filtrar_licencas(request):
    ref = hoje()
    qs = Licenca.objects.select_related("cliente", "tipo")
    g = request.GET
    sit = g.get("situacao", "")
    if sit in Situacao.values:
        qs = qs.filter(filtro_situacao(sit, ref))
    elif sit == "pendentes":
        qs = qs.filter(ativo=True, vencimento__lte=ref + timedelta(days=30))
    elif sit != "todas":
        qs = qs.filter(ativo=True)
    if g.get("cliente"):
        qs = qs.filter(cliente_id=g["cliente"])
    if g.get("tipo"):
        qs = qs.filter(tipo_id=g["tipo"])
    if g.get("mes"):  # AAAA-MM
        try:
            a, m = map(int, g["mes"].split("-"))
            qs = qs.filter(vencimento__year=a, vencimento__month=m)
        except ValueError:
            pass
    if g.get("de"):
        qs = qs.filter(vencimento__gte=g["de"])
    if g.get("ate"):
        qs = qs.filter(vencimento__lte=g["ate"])
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(produto__icontains=q) | Q(cliente__nome__icontains=q) | Q(numero_serie__icontains=q)
                       | Q(fornecedor__icontains=q) | Q(observacoes__icontains=q))
    ordem = g.get("ordem", "proximo")
    if ordem not in ORDENACOES:
        ordem = "proximo"
    return qs.order_by(*ORDENACOES[ordem][1]), ordem


@login_required
def licencas_lista(request):
    qs, ordem = filtrar_licencas(request)
    pagina = Paginator(qs, 30).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    ctx = {
        "pagina": pagina, "total": qs.count(), "ordem": ordem,
        "ordenacoes": [(k, v[0]) for k, v in ORDENACOES.items()],
        "clientes": Cliente.objects.all(), "tipos": TipoLicenca.objects.all(),
        "situacoes": Situacao.choices, "f": request.GET, "querystring": params.urlencode(),
    }
    return render(request, "licencas/licencas_lista.html", ctx)


@login_required
def licencas_exportar(request):
    qs, _ = filtrar_licencas(request)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="licencas-{hoje():%Y-%m-%d}.csv"'
    resp.write("﻿")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Cliente", "Tipo", "Produto", "Fornecedor", "Nº de série", "Quantidade", "Periodicidade",
                "Renovação automática", "Valor", "Vencimento", "Dias", "Situação", "Observações"])
    for l in qs:
        w.writerow([l.cliente.nome, l.tipo.nome, l.produto, l.fornecedor, l.numero_serie, l.quantidade or "",
                    l.get_periodicidade_display(), "Sim" if l.renovacao_automatica else "Não",
                    str(l.valor).replace(".", ",") if l.valor is not None else "",
                    l.vencimento.strftime("%d/%m/%Y") if l.vencimento else "", l.dias if l.dias is not None else "",
                    l.situacao_label, l.observacoes])
    return resp


@login_required
def licenca_detalhe(request, pk):
    lic = get_object_or_404(Licenca.objects.select_related("cliente", "tipo"), pk=pk)
    form = BaixaForm(initial={"vencimento_novo": lic.sugerir_proximo_vencimento(), "valor": lic.valor})
    return render(request, "licencas/licenca_detalhe.html", {
        "lic": lic, "baixa_form": form,
        "renovacoes": lic.renovacoes.select_related("registrado_por")[:20],
        "avisos": lic.notificacoes.all()[:20],
    })


@login_required
def licenca_form(request, pk=None):
    lic = get_object_or_404(Licenca, pk=pk) if pk else None
    if request.method == "POST":
        form = LicencaForm(request.POST, instance=lic)
        if form.is_valid():
            lic = form.save()
            messages.success(request, "Licença salva.")
            return redirect(lic)
    else:
        inicial = {}
        if not lic:
            if request.GET.get("cliente"):
                inicial["cliente"] = request.GET["cliente"]
            if request.GET.get("tipo"):
                inicial["tipo"] = request.GET["tipo"]
        form = LicencaForm(instance=lic, initial=inicial)
    periodicidades = {t.id: t.periodicidade_padrao for t in TipoLicenca.objects.all()}
    return render(request, "licencas/form.html", {
        "form": form, "obj": lic, "titulo": "Editar licença" if lic else "Nova licença",
        "voltar": lic.get_absolute_url() if lic else "/licencas/",
        "periodicidades_json": json.dumps(periodicidades),
    })


@login_required
@require_POST
def licenca_baixa(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    form = BaixaForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Informe a nova data de vencimento.")
        return redirect(lic)
    d = form.cleaned_data
    Renovacao.objects.create(licenca=lic, vencimento_anterior=lic.vencimento, vencimento_novo=d["vencimento_novo"],
                             valor=d["valor"], observacao=d["observacao"], registrado_por=request.user)
    lic.vencimento = d["vencimento_novo"]
    if d["valor"] is not None:
        lic.valor = d["valor"]
    lic.save()
    messages.success(request, f"Renovação registrada. Novo vencimento: {lic.vencimento:%d/%m/%Y}. Avisos reiniciados.")
    return redirect(request.POST.get("next") or lic.get_absolute_url())


@login_required
@require_POST
def licenca_ativo(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    lic.ativo = not lic.ativo
    lic.save(update_fields=["ativo", "atualizado_em"])
    messages.success(request, "Licença reativada." if lic.ativo else "Licença desativada — não gera mais avisos.")
    return redirect(lic)


@login_required
@require_POST
def licenca_excluir(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    cliente = lic.cliente
    lic.delete()
    messages.success(request, "Licença excluída.")
    return redirect(cliente)


# ---------------------------------------------------------------- clientes
@login_required
def clientes_lista(request):
    ref = hoje()
    q = request.GET.get("q", "").strip()
    qs = Cliente.objects.annotate(
        total=Count("licencas", filter=Q(licencas__ativo=True)),
        vencidas=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__lt=ref)),
        proximas=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__gte=ref,
                                            licencas__vencimento__lte=ref + timedelta(days=30))),
        sem_data=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__isnull=True)),
        proximo_venc=Min("licencas__vencimento", filter=Q(licencas__ativo=True, licencas__vencimento__gte=ref)),
    )
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(codigo__icontains=q) | Q(documento__icontains=q))
    if request.GET.get("inativos") != "1":
        qs = qs.filter(ativo=True)
    ordem = request.GET.get("ordem", "nome")
    ordens = {
        "nome": ("Nome (A–Z)", ["nome"]),
        "proximo": ("Vencimento mais próximo", [F("proximo_venc").asc(nulls_last=True), "nome"]),
        "distante": ("Vencimento mais distante", [F("proximo_venc").desc(nulls_last=True), "nome"]),
        "pendencias": ("Mais pendências", ["-vencidas", "-proximas", "nome"]),
        "licencas": ("Mais licenças", ["-total", "nome"]),
    }
    qs = qs.order_by(*ordens.get(ordem, ordens["nome"])[1])
    return render(request, "licencas/clientes_lista.html", {
        "clientes": qs, "f": request.GET, "ordem": ordem, "ordens": [(k, v[0]) for k, v in ordens.items()], "ref": ref,
    })


@login_required
def cliente_detalhe(request, pk):
    ref = hoje()
    cliente = get_object_or_404(Cliente, pk=pk)
    qs = cliente.licencas.select_related("tipo")
    ordem = request.GET.get("ordem", "proximo")
    if ordem not in ORDENACOES:
        ordem = "proximo"
    licencas = qs.order_by("-ativo", *ORDENACOES[ordem][1])
    return render(request, "licencas/cliente_detalhe.html", {
        "cliente": cliente, "licencas": licencas, "cont": contagem_situacoes(qs, ref), "ordem": ordem,
        "ordenacoes": [(k, v[0]) for k, v in ORDENACOES.items() if k != "cliente"],
        "valor_total": qs.filter(ativo=True).aggregate(s=Sum("valor"))["s"],
        "dispositivos": cliente.dispositivos.filter(ativo=True).prefetch_related("ativacoes__chave__produto__tipo"),
    })


@login_required
def cliente_form(request, pk=None):
    cliente = get_object_or_404(Cliente, pk=pk) if pk else None
    if request.method == "POST":
        form = ClienteForm(request.POST, instance=cliente)
        if form.is_valid():
            cliente = form.save()
            messages.success(request, "Cliente salvo.")
            return redirect(cliente)
    else:
        form = ClienteForm(instance=cliente)
    return render(request, "licencas/form.html", {
        "form": form, "obj": cliente, "titulo": "Editar cliente" if cliente else "Novo cliente",
        "voltar": cliente.get_absolute_url() if cliente else "/clientes/",
    })


@login_required
@require_POST
def cliente_excluir(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    if cliente.licencas.exists():
        messages.error(request, "Este cliente tem licenças. Exclua ou mova as licenças antes, ou marque o cliente como inativo.")
        return redirect(cliente)
    cliente.delete()
    messages.success(request, "Cliente excluído.")
    return redirect("clientes_lista")


# ---------------------------------------------------------------- tipos
@login_required
def tipos_lista(request):
    ref = hoje()
    tipos = TipoLicenca.objects.annotate(
        total=Count("licencas", filter=Q(licencas__ativo=True)),
        vencidas=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__lt=ref)),
        proximas=Count("licencas", filter=Q(licencas__ativo=True, licencas__vencimento__gte=ref,
                                            licencas__vencimento__lte=ref + timedelta(days=30))),
        clientes=Count("licencas__cliente", filter=Q(licencas__ativo=True), distinct=True),
    ).order_by("ordem", "nome")
    return render(request, "licencas/tipos_lista.html", {"tipos": tipos})


@login_required
def tipo_form(request, pk=None):
    tipo = get_object_or_404(TipoLicenca, pk=pk) if pk else None
    if request.method == "POST":
        form = TipoLicencaForm(request.POST, instance=tipo)
        if form.is_valid():
            form.save()
            messages.success(request, "Tipo de licença salvo.")
            return redirect("tipos_lista")
    else:
        form = TipoLicencaForm(instance=tipo)
    return render(request, "licencas/form.html", {
        "form": form, "obj": tipo, "titulo": "Editar tipo de licença" if tipo else "Novo tipo de licença",
        "voltar": "/tipos/", "eh_tipo": True,
    })


@login_required
@require_POST
def tipo_excluir(request, pk):
    tipo = get_object_or_404(TipoLicenca, pk=pk)
    try:
        tipo.delete()
        messages.success(request, "Tipo excluído.")
    except ProtectedError:
        messages.error(request, "Há licenças usando este tipo. Mude o tipo delas antes ou desative o tipo.")
    return redirect("tipos_lista")
