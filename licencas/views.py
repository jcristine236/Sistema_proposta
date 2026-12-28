import csv
from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cadastros.models import Categoria, Cliente
from core.auditoria import diferencas, registrar, snapshot
from core.datas import hoje
from core.permissoes import exige

from . import consultas
from .forms import BaixaForm, LicencaForm
from .models import Licenca, Renovacao, Situacao, filtro_situacao

ORDENACOES = {
    "proximo": ("Vencimento mais próximo", [F("vencimento").asc(nulls_last=True), "cliente__nome"]),
    "distante": ("Vencimento mais distante", [F("vencimento").desc(nulls_last=True), "cliente__nome"]),
    "cliente": ("Cliente (A–Z)", ["cliente__nome", F("vencimento").asc(nulls_last=True)]),
    "produto": ("Item (A–Z)", ["produto", "cliente__nome"]),
    "atualizado": ("Atualizados recentemente", ["-atualizado_em"]),
}


def filtrar(request, qs=None):
    ref = hoje()
    qs = (qs if qs is not None else Licenca.objects.all()).select_related("cliente", "tipo")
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
    consulta = g.get("consulta", "")
    if consulta == "configurada":
        qs = qs.exclude(consulta_tipo="")
    elif consulta == "sem_dominio":
        qs = qs.filter(consulta_tipo="").filter(Q(tipo__nome__istartswith="dom") | Q(produto__icontains="registro.br"))
    elif consulta == "problema":
        qs = qs.exclude(consulta_tipo="").filter(Q(consulta_ok=False) | (Q(consulta_vencimento__isnull=False)
                                                                         & ~Q(consulta_vencimento=F("vencimento"))))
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


def contexto_filtros(request):
    return {"ordenacoes": [(k, v[0]) for k, v in ORDENACOES.items()], "situacoes": Situacao.choices,
            "filtros_consulta": [("configurada", "Com consulta automática"), ("problema", "Consulta com erro ou data diferente"),
                                 ("sem_dominio", "Domínios sem consulta automática")],
            "tipos": Categoria.objects.all(), "f": request.GET}


@exige("licencas.view_licenca")
def lista(request):
    qs, ordem = filtrar(request)
    pagina = Paginator(qs, 30).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    ctx = {"pagina": pagina, "total": pagina.paginator.count, "ordem": ordem, "querystring": params.urlencode(),
           "clientes": Cliente.objects.all()}
    ctx.update(contexto_filtros(request))
    return render(request, "licencas/lista.html", ctx)


@exige("licencas.view_licenca")
def exportar(request):
    qs, _ = filtrar(request)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="vencimentos-{hoje():%Y-%m-%d}.csv"'
    resp.write("\ufeff")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Cliente", "Categoria", "Item", "Fornecedor", "Nº de série / conta", "Quantidade", "Periodicidade",
                "Renovação automática", "Avisar", "Valor", "Vencimento", "Dias", "Situação", "Observações"])
    for l in qs:
        w.writerow([l.cliente.nome, l.tipo.nome, l.produto, l.fornecedor, l.numero_serie, l.quantidade or "",
                    l.get_periodicidade_display(), "Sim" if l.renovacao_automatica else "Não", "Sim" if l.avisar else "Não",
                    str(l.valor).replace(".", ",") if l.valor is not None else "",
                    l.vencimento.strftime("%d/%m/%Y") if l.vencimento else "", l.dias if l.dias is not None else "",
                    l.situacao_label, l.observacoes])
    return resp


@exige("licencas.view_licenca")
def detalhe(request, pk):
    lic = get_object_or_404(Licenca.objects.select_related("cliente", "tipo"), pk=pk)
    return render(request, "licencas/detalhe.html", {
        "lic": lic,
        "baixa_form": BaixaForm(initial={"vencimento_novo": lic.sugerir_proximo_vencimento(), "valor": lic.valor}),
        "renovacoes": lic.renovacoes.select_related("registrado_por")[:30],
        "avisos": lic.notificacoes.all()[:20],
    })


def _salvar(request, lic, titulo, voltar):
    antes = snapshot(lic)
    venc_antes = lic.vencimento
    consulta_antes = (lic.consulta_tipo, lic.consulta_alvo)
    if request.method == "POST":
        form = LicencaForm(request.POST, instance=lic)
        if form.is_valid():
            novo = form.instance.pk is None
            with transaction.atomic():
                lic = form.save()
                if novo:
                    registrar(request.user, lic, "criou")
                else:
                    dif = diferencas(lic, antes)
                    if dif:
                        registrar(request.user, lic, "alterou", ", ".join(dif), dif)
                    if lic.vencimento != venc_antes:
                        Renovacao.objects.create(licenca=lic, tipo=Renovacao.Tipo.CORRECAO, vencimento_anterior=venc_antes,
                                                 vencimento_novo=lic.vencimento, registrado_por=request.user,
                                                 observacao="Data alterada na edição do cadastro")
            if lic.consulta_tipo and (novo or (lic.consulta_tipo, lic.consulta_alvo) != consulta_antes):
                sem_data = lic.vencimento is None
                res = consultas.aplicar(lic, request.user, renovar=not novo)
                if res is not None and novo and sem_data and res.vencimento:
                    lic.vencimento = res.vencimento          # cadastro novo: a data encontrada é o vencimento inicial
                    lic.save(update_fields=["vencimento", "atualizado_em"])
                if res is None:
                    messages.warning(request, f"Vencimento salvo, mas a consulta automática falhou: {lic.consulta_detalhe.get('erro')}")
                    return redirect(lic)
            messages.success(request, "Vencimento salvo.")
            return redirect(lic)
    else:
        inicial = {}
        if lic.pk is None:
            for k in ("cliente", "tipo"):
                if request.GET.get(k):
                    inicial[k] = request.GET[k]
        form = LicencaForm(instance=lic, initial=inicial)
    periodicidades = {t.id: t.periodicidade_padrao for t in Categoria.objects.all()}
    return render(request, "licencas/form.html", {"form": form, "obj": lic, "titulo": titulo, "voltar": voltar,
                                                  "periodicidades": periodicidades})


@exige("licencas.add_licenca")
def novo(request):
    voltar = request.GET.get("voltar") or "/vencimentos/"
    return _salvar(request, Licenca(), "Novo vencimento", voltar)


@exige("licencas.change_licenca")
def editar(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    return _salvar(request, lic, "Editar vencimento", lic.get_absolute_url())


@exige("licencas.change_licenca")
@require_POST
def baixa(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    form = BaixaForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Informe a nova data de vencimento.")
        return redirect(lic)
    d = form.cleaned_data
    with transaction.atomic():
        Renovacao.objects.create(licenca=lic, vencimento_anterior=lic.vencimento, vencimento_novo=d["vencimento_novo"],
                                 valor=d["valor"], observacao=d["observacao"], registrado_por=request.user)
        anterior = lic.vencimento
        lic.vencimento = d["vencimento_novo"]
        if d["valor"] is not None:
            lic.valor = d["valor"]
        lic.save()
        registrar(request.user, lic, "renovou",
                  f"{anterior:%d/%m/%Y} → {lic.vencimento:%d/%m/%Y}" if anterior else f"novo vencimento {lic.vencimento:%d/%m/%Y}")
    messages.success(request, f"Renovação registrada. Novo vencimento: {lic.vencimento:%d/%m/%Y}. Avisos reiniciados.")
    return redirect(request.POST.get("next") or lic.get_absolute_url())


@exige("licencas.view_licenca")
def consulta_previa(request):
    """Usado pelo botão “Buscar” do cadastro: consulta sem gravar nada."""
    try:
        res = consultas.consultar(request.GET.get("tipo", ""), request.GET.get("alvo", ""))
    except consultas.ErroConsulta as e:
        return JsonResponse({"ok": False, "erro": str(e)})
    return JsonResponse({"ok": True, "vencimento": res.vencimento.isoformat() if res.vencimento else None,
                         "vencimento_br": f"{res.vencimento:%d/%m/%Y}" if res.vencimento else "",
                         "fonte": res.fonte, "detalhes": res.detalhes})


@exige("licencas.change_licenca")
@require_POST
def consultar_agora(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    if not lic.consulta_tipo:
        messages.error(request, "Configure a consulta automática (edite o vencimento).")
        return redirect(lic)
    venc_antes = lic.vencimento
    res = consultas.aplicar(lic, request.user)
    if res is None:
        messages.error(request, f"A consulta falhou: {lic.consulta_detalhe.get('erro')}")
    elif lic.vencimento != venc_antes:
        messages.success(request, f"Renovação detectada: novo vencimento {lic.vencimento:%d/%m/%Y} (registrado no histórico).")
    elif lic.consulta_diverge:
        messages.warning(request, f"A consulta encontrou {res.vencimento:%d/%m/%Y}, diferente do cadastrado. Confira e, se for o caso, use a data encontrada.")
    else:
        messages.success(request, f"Consulta ok: vence em {res.vencimento:%d/%m/%Y}, igual ao cadastrado.")
    return redirect(lic)


@exige("licencas.change_licenca")
@require_POST
def usar_data_consulta(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    if consultas.usar_data_encontrada(lic, request.user):
        messages.success(request, f"Vencimento ajustado para {lic.vencimento:%d/%m/%Y} (registrado como correção).")
    return redirect(lic)


@exige("licencas.change_licenca")
@require_POST
def consultar_todas(request):
    qs = Licenca.objects.filter(ativo=True).exclude(consulta_tipo="")
    ok = renov = erro = 0
    for lic in qs:
        antes = lic.vencimento
        if consultas.aplicar(lic, request.user) is None:
            erro += 1
        else:
            ok += 1
            renov += lic.vencimento != antes
    partes = [f"{ok} consultado(s)"] + ([f"{renov} renovação(ões) detectada(s)"] if renov else []) + ([f"{erro} com erro"] if erro else [])
    (messages.warning if erro else messages.success)(request, "Consultas atualizadas: " + ", ".join(partes) + ".")
    return redirect(request.POST.get("next") or "licencas:lista")


@exige("licencas.change_licenca")
@require_POST
def alternar_ativo(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    lic.ativo = not lic.ativo
    lic.save(update_fields=["ativo", "atualizado_em"])
    registrar(request.user, lic, "reativou" if lic.ativo else "desativou")
    messages.success(request, "Vencimento reativado." if lic.ativo else "Vencimento desativado — não gera mais avisos.")
    return redirect(lic)


@exige("licencas.delete_licenca")
@require_POST
def excluir(request, pk):
    lic = get_object_or_404(Licenca, pk=pk)
    if lic.tem_historico:
        messages.error(request, "Este vencimento tem histórico de renovações ou avisos e não pode ser excluído. Desative-o.")
        return redirect(lic)
    cliente, nome = lic.cliente, str(lic)
    lic.delete()
    registrar(request.user, None, "excluiu", f"Vencimento {nome} (cadastrado por engano)", cliente=cliente)
    messages.success(request, "Vencimento excluído.")
    return redirect(f"{cliente.get_absolute_url()}?aba=vencimentos")
