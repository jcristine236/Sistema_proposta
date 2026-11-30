import csv
import json
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Max, ProtectedError, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from licencas.models import Cliente, hoje

from . import servicos
from .forms import (AtivarForm, AtivarNoDispositivoForm, ChaveForm, CompraForm, DesativarForm, DispositivoForm,
                    InutilizarForm, ProdutoForm, TrocarForm)
from .models import Ativacao, Chave, Dispositivo, Modalidade, Produto

SITUACOES = [("disponivel", "Disponíveis"), ("em_uso", "Em uso"), ("vencida", "Vencidas"), ("invalida", "Inutilizadas")]


def _erro(request, e: ValidationError):
    messages.error(request, " ".join(e.messages))


# ---------------------------------------------------------------- painel
@login_required
def painel(request):
    ref = hoje()
    chaves = Chave.objects.all()
    cont = {s: Chave.objects.situacao(s).count() for s, _ in SITUACOES}
    vencendo = (Chave.objects.filter(invalida=False, vencimento__gte=ref, vencimento__lte=ref + timedelta(days=30))
                .exclude(modalidade=Modalidade.PERPETUA).select_related("produto").com_uso().order_by("vencimento"))

    produtos = []
    for p in Produto.objects.filter(ativo=True).select_related("tipo"):
        qs = Chave.objects.filter(produto=p)
        disp = qs.situacao("disponivel").count()
        uso = qs.situacao("em_uso").count()
        total = qs.count()
        if total or p.estoque_minimo:
            produtos.append({"p": p, "total": total, "disponiveis": disp, "em_uso": uso,
                             "inutilizadas": qs.filter(invalida=True).count(),
                             "baixo": disp < p.estoque_minimo})
    produtos.sort(key=lambda x: (not x["baixo"], -x["total"]))

    movimentos = []
    for a in Ativacao.objects.select_related("chave__produto", "dispositivo__cliente", "ativada_por").order_by("-registrado_em")[:12]:
        movimentos.append({"data": a.ativada_em, "tipo": "ativou", "a": a, "ordem": (a.ativada_em, a.id, 0)})
    for a in (Ativacao.objects.filter(desativada_em__isnull=False)
              .select_related("chave__produto", "dispositivo__cliente", "desativada_por").order_by("-desativada_em", "-id")[:12]):
        movimentos.append({"data": a.desativada_em, "tipo": "trocou" if a.substituida_por_id else "desativou", "a": a,
                           "ordem": (a.desativada_em, a.id, 1)})
    movimentos.sort(key=lambda m: m["ordem"], reverse=True)

    por_cliente = (Cliente.objects.annotate(ativas=Count("dispositivos__ativacoes",
                                                         filter=Q(dispositivos__ativacoes__desativada_em__isnull=True)))
                   .filter(ativas__gt=0).order_by("-ativas", "nome")[:8])

    return render(request, "estoque/painel.html", {
        "cont": cont, "total": chaves.count(), "vencendo": vencendo, "produtos": produtos,
        "movimentos": movimentos[:12], "por_cliente": por_cliente,
        "dispositivos": Dispositivo.objects.filter(ativo=True).count(),
        "valor_estoque": Chave.objects.situacao("disponivel").aggregate(s=Sum("valor"))["s"],
        "ativas": Ativacao.objects.filter(desativada_em__isnull=True).count(),
    })


# ---------------------------------------------------------------- chaves
def _filtrar_chaves(request):
    g = request.GET
    sit = g.get("situacao", "")
    qs = Chave.objects.situacao(sit) if sit in dict(SITUACOES) else Chave.objects.com_uso()
    qs = qs.select_related("produto__tipo")
    if g.get("produto"):
        qs = qs.filter(produto_id=g["produto"])
    if g.get("modalidade"):
        qs = qs.filter(modalidade=g["modalidade"])
    if g.get("cliente"):
        qs = qs.filter(ativacoes__desativada_em__isnull=True, ativacoes__dispositivo__cliente_id=g["cliente"]).distinct()
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(chave__icontains=q) | Q(produto__nome__icontains=q) | Q(nota_fiscal__icontains=q)
                       | Q(fornecedor__icontains=q) | Q(conta__icontains=q) | Q(observacoes__icontains=q)
                       | Q(ativacoes__dispositivo__nome__icontains=q)).distinct()
    ordem = g.get("ordem", "produto")
    ordens = {
        "produto": ["produto__nome", "id"],
        "compra_recente": [F("data_compra").desc(nulls_last=True), "-id"],
        "compra_antiga": [F("data_compra").asc(nulls_last=True), "id"],
        "vencimento": [F("vencimento").asc(nulls_last=True), "produto__nome"],
    }
    return qs.order_by(*ordens.get(ordem, ordens["produto"])), ordem


@login_required
def chaves(request):
    qs, ordem = _filtrar_chaves(request)
    pagina = Paginator(qs, 30).get_page(request.GET.get("page"))
    # dispositivos onde cada chave da página está ativa
    ativas = {}
    for a in (Ativacao.objects.filter(chave__in=[c.pk for c in pagina], desativada_em__isnull=True)
              .select_related("dispositivo__cliente")):
        ativas.setdefault(a.chave_id, []).append(a)
    for c in pagina:
        c.ativas_lista = ativas.get(c.pk, [])
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "estoque/chaves.html", {
        "pagina": pagina, "total": qs.count(), "ordem": ordem, "f": request.GET, "querystring": params.urlencode(),
        "produtos": Produto.objects.all(), "clientes": Cliente.objects.filter(dispositivos__isnull=False).distinct(),
        "situacoes": SITUACOES, "modalidades": Modalidade.choices,
        "ordens": [("produto", "Produto"), ("compra_recente", "Compra mais recente"), ("compra_antiga", "Compra mais antiga"),
                   ("vencimento", "Vencimento mais próximo")],
    })


@login_required
def chaves_exportar(request):
    qs, _ = _filtrar_chaves(request)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="estoque-caddi-{hoje():%Y-%m-%d}.csv"'
    resp.write("﻿")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Produto", "Chave", "Modalidade", "Situação", "Em uso", "Ativações permitidas", "Cliente(s)",
                "Dispositivo(s)", "Compra", "Vencimento", "Fornecedor", "Nota fiscal", "Valor", "Observações"])
    for c in qs.prefetch_related("ativacoes__dispositivo__cliente"):
        at = [a for a in c.ativacoes.all() if a.ativa]
        w.writerow([c.produto.nome, c.chave, c.get_modalidade_display(), c.situacao_label, c.uso_atual, c.ativacoes_max,
                    ", ".join(sorted({a.dispositivo.cliente.nome for a in at})), ", ".join(a.dispositivo.nome for a in at),
                    c.data_compra.strftime("%d/%m/%Y") if c.data_compra else "",
                    c.vencimento.strftime("%d/%m/%Y") if c.vencimento else "", c.fornecedor, c.nota_fiscal,
                    str(c.valor).replace(".", ",") if c.valor is not None else "", c.observacoes])
    return resp


@login_required
def chave(request, pk):
    c = get_object_or_404(Chave.objects.select_related("produto__tipo", "criado_por"), pk=pk)
    historico = (c.ativacoes.select_related("dispositivo__cliente", "ativada_por", "desativada_por",
                                            "substituida_por__chave", "substituiu__chave"))
    return render(request, "estoque/chave.html", {"c": c, "historico": historico,
                                                  "inutilizar_form": InutilizarForm()})


@login_required
def compra(request):
    if request.method == "POST":
        form = CompraForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            with transaction.atomic():
                criadas = [Chave.objects.create(
                    produto=d["produto"], chave=k, modalidade=d["modalidade"], ativacoes_max=d["ativacoes_max"],
                    data_compra=d["data_compra"], vencimento=d["vencimento"], fornecedor=d["fornecedor"],
                    nota_fiscal=d["nota_fiscal"], valor=d["valor"], conta=d["conta"], observacoes=d["observacoes"],
                    criado_por=request.user) for k in d["lista"]]
            messages.success(request, f"{len(criadas)} chave(s) de {d['produto']} adicionada(s) ao estoque.")
            if len(criadas) == 1:
                return redirect(criadas[0])
            return redirect(reverse("estoque:chaves") + f"?produto={d['produto'].pk}&ordem=compra_recente")
    else:
        inicial = {}
        if request.GET.get("produto"):
            p = Produto.objects.filter(pk=request.GET["produto"]).first()
            if p:
                inicial = {"produto": p, "modalidade": p.modalidade_padrao}
        form = CompraForm(initial=inicial)
    modalidades = {p.id: p.modalidade_padrao for p in Produto.objects.all()}
    return render(request, "estoque/compra.html", {"form": form, "modalidades_json": json.dumps(modalidades)})


@login_required
def chave_editar(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    if request.method == "POST":
        form = ChaveForm(request.POST, instance=c)
        if form.is_valid():
            form.save()
            messages.success(request, "Chave atualizada.")
            return redirect(c)
    else:
        form = ChaveForm(instance=c)
    return render(request, "licencas/form.html", {"form": form, "obj": c, "titulo": "Editar chave",
                                                  "voltar": c.get_absolute_url()})


@login_required
@require_POST
def chave_excluir(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    if c.ativacoes.exists():
        messages.error(request, "Esta chave tem histórico de ativações e não pode ser excluída. Use “Inutilizar”.")
        return redirect(c)
    c.delete()
    messages.success(request, "Chave excluída.")
    return redirect("estoque:chaves")


@login_required
@require_POST
def chave_inutilizar(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    form = InutilizarForm(request.POST)
    if form.is_valid():
        servicos.inutilizar(c, form.cleaned_data["motivo"], form.cleaned_data["data"])
        messages.success(request, "Chave inutilizada. As ativações dela foram encerradas e ficam no histórico.")
    else:
        messages.error(request, "Informe o motivo.")
    return redirect(c)


@login_required
@require_POST
def chave_reativar(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    servicos.reativar_chave(c)
    messages.success(request, "Chave voltou para o estoque.")
    return redirect(c)


@login_required
def chave_ativar(request, pk):
    c = get_object_or_404(Chave.objects.select_related("produto"), pk=pk)
    if not c.pode_ativar:
        messages.error(request, f"Esta chave não pode ser ativada (situação: {c.situacao_label.lower()}).")
        return redirect(c)
    if request.method == "POST":
        form = AtivarForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    disp = form.obter_dispositivo()
                    servicos.ativar(c, disp, request.user, form.cleaned_data["data"], form.cleaned_data["observacao"])
                messages.success(request, f"Chave ativada em {disp.nome} ({disp.cliente}).")
                return redirect(disp)
            except ValidationError as e:
                _erro(request, e)
    else:
        inicial = {}
        if request.GET.get("dispositivo"):
            d = Dispositivo.objects.filter(pk=request.GET["dispositivo"]).first()
            if d:
                inicial = {"cliente": d.cliente, "dispositivo": d}
        elif request.GET.get("cliente"):
            inicial = {"cliente": request.GET["cliente"]}
        form = AtivarForm(initial=inicial)
    mapa = {}
    for d in Dispositivo.objects.filter(ativo=True).order_by("nome"):
        mapa.setdefault(d.cliente_id, []).append([d.pk, f"{d.nome}{' · ' + d.usuario if d.usuario else ''}"])
    return render(request, "estoque/ativar.html", {"c": c, "form": form, "mapa_json": json.dumps(mapa)})


# ---------------------------------------------------------------- ativações
@login_required
def ativacao_desativar(request, pk):
    a = get_object_or_404(Ativacao.objects.select_related("chave__produto", "dispositivo__cliente"), pk=pk)
    if not a.ativa:
        messages.info(request, "Esta ativação já está encerrada.")
        return redirect(a.dispositivo)
    if request.method == "POST":
        form = DesativarForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            try:
                servicos.desativar(a, d["motivo"], request.user, d["data"], d["observacao"],
                                   inutilizar_chave=d["destino"] == "inutilizar")
                messages.success(request, "Licença desativada. O registro continua no histórico do dispositivo e da chave.")
                return redirect(request.POST.get("next") or a.dispositivo.get_absolute_url())
            except ValidationError as e:
                _erro(request, e)
    else:
        form = DesativarForm(initial={"destino": "estoque", "motivo": "formatacao"})
    return render(request, "estoque/desativar.html", {"a": a, "form": form, "next": request.GET.get("next", "")})


@login_required
def ativacao_trocar(request, pk):
    a = get_object_or_404(Ativacao.objects.select_related("chave__produto", "dispositivo__cliente"), pk=pk)
    if not a.ativa:
        messages.info(request, "Esta ativação já está encerrada.")
        return redirect(a.dispositivo)
    if request.method == "POST":
        form = TrocarForm(request.POST, ativacao=a)
        if form.is_valid():
            d = form.cleaned_data
            try:
                with transaction.atomic():
                    nova_chave = form.obter_chave(request.user)
                    servicos.trocar(a, nova_chave, d["motivo"], request.user, d["data"], d["observacao"],
                                    inutilizar_antiga=d["destino_antiga"] == "inutilizar")
                messages.success(request, f"Licença trocada em {a.dispositivo.nome}: agora usa {nova_chave.chave_curta}. "
                                          "A anterior ficou no histórico.")
                return redirect(a.dispositivo)
            except ValidationError as e:
                _erro(request, e)
    else:
        form = TrocarForm(ativacao=a)
    return render(request, "estoque/trocar.html", {"a": a, "form": form,
                                                   "tem_estoque": form.fields["chave_estoque"].queryset.exists()})


# ---------------------------------------------------------------- dispositivos
@login_required
def dispositivos(request):
    g = request.GET
    qs = (Dispositivo.objects.select_related("cliente")
          .annotate(ativas=Count("ativacoes", filter=Q(ativacoes__desativada_em__isnull=True)),
                    historico=Count("ativacoes"), ultima=Max("ativacoes__ativada_em")))
    if g.get("cliente"):
        qs = qs.filter(cliente_id=g["cliente"])
    if g.get("inativos") != "1":
        qs = qs.filter(ativo=True)
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(usuario__icontains=q) | Q(patrimonio__icontains=q)
                       | Q(serial_equipamento__icontains=q) | Q(cliente__nome__icontains=q))
    ordem = g.get("ordem", "cliente")
    qs = qs.order_by(*{"cliente": ["cliente__nome", "nome"], "nome": ["nome"],
                       "recente": [F("ultima").desc(nulls_last=True), "nome"]}.get(ordem, ["cliente__nome", "nome"]))
    ativas = {}
    for a in Ativacao.objects.filter(desativada_em__isnull=True, dispositivo__in=qs).select_related("chave__produto__tipo"):
        ativas.setdefault(a.dispositivo_id, []).append(a)
    lista = list(qs)
    for d in lista:
        d.ativas_lista = ativas.get(d.pk, [])
    return render(request, "estoque/dispositivos.html", {
        "dispositivos": lista, "f": g, "ordem": ordem,
        "clientes": Cliente.objects.filter(dispositivos__isnull=False).distinct(),
    })


@login_required
def dispositivo(request, pk):
    d = get_object_or_404(Dispositivo.objects.select_related("cliente"), pk=pk)
    historico = d.ativacoes.select_related("chave__produto__tipo", "ativada_por", "desativada_por",
                                           "substituida_por__chave", "substituiu__chave")
    return render(request, "estoque/dispositivo.html", {
        "d": d, "ativas": [a for a in historico if a.ativa], "historico": historico,
        "form_ativar": AtivarNoDispositivoForm(),
    })


@login_required
@require_POST
def dispositivo_ativar(request, pk):
    d = get_object_or_404(Dispositivo, pk=pk)
    form = AtivarNoDispositivoForm(request.POST)
    if form.is_valid():
        try:
            servicos.ativar(form.cleaned_data["chave"], d, request.user, form.cleaned_data["data"],
                            form.cleaned_data["observacao"])
            messages.success(request, "Licença ativada neste dispositivo.")
        except ValidationError as e:
            _erro(request, e)
    else:
        messages.error(request, "Selecione uma chave disponível.")
    return redirect(d)


@login_required
def dispositivo_form(request, pk=None):
    d = get_object_or_404(Dispositivo, pk=pk) if pk else None
    if request.method == "POST":
        form = DispositivoForm(request.POST, instance=d)
        if form.is_valid():
            d = form.save()
            messages.success(request, "Dispositivo salvo.")
            return redirect(d)
    else:
        form = DispositivoForm(instance=d, initial={"cliente": request.GET.get("cliente")} if not d else None)
    return render(request, "licencas/form.html", {"form": form, "obj": d,
                                                  "titulo": "Editar dispositivo" if d else "Novo dispositivo",
                                                  "voltar": d.get_absolute_url() if d else reverse("estoque:dispositivos")})


@login_required
@require_POST
def dispositivo_excluir(request, pk):
    d = get_object_or_404(Dispositivo, pk=pk)
    try:
        d.delete()
        messages.success(request, "Dispositivo excluído.")
        return redirect("estoque:dispositivos")
    except ProtectedError:
        messages.error(request, "Este dispositivo tem histórico de ativações e não pode ser excluído. Marque-o como inativo.")
        return redirect(d)


# ---------------------------------------------------------------- produtos
@login_required
def produtos(request):
    lista = []
    for p in Produto.objects.select_related("tipo"):
        qs = Chave.objects.filter(produto=p)
        disp = qs.situacao("disponivel").count()
        lista.append({"p": p, "total": qs.count(), "disponiveis": disp, "em_uso": qs.situacao("em_uso").count(),
                      "inutilizadas": qs.filter(invalida=True).count(), "baixo": disp < p.estoque_minimo})
    return render(request, "estoque/produtos.html", {"produtos": lista})


@login_required
def produto_form(request, pk=None):
    p = get_object_or_404(Produto, pk=pk) if pk else None
    if request.method == "POST":
        form = ProdutoForm(request.POST, instance=p)
        if form.is_valid():
            form.save()
            messages.success(request, "Produto salvo.")
            return redirect("estoque:produtos")
    else:
        form = ProdutoForm(instance=p)
    return render(request, "licencas/form.html", {"form": form, "obj": p,
                                                  "titulo": "Editar produto" if p else "Novo produto",
                                                  "voltar": reverse("estoque:produtos")})


@login_required
@require_POST
def produto_excluir(request, pk):
    p = get_object_or_404(Produto, pk=pk)
    try:
        p.delete()
        messages.success(request, "Produto excluído.")
    except ProtectedError:
        messages.error(request, "Há chaves deste produto. Desative o produto em vez de excluir.")
    return redirect("estoque:produtos")
