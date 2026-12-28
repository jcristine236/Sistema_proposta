import csv

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Max, ProtectedError, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from cadastros.models import Cliente
from core.auditoria import registrar
from core.datas import hoje
from core.permissoes import exige
from core.telas import formulario

from . import servicos
from .forms import (AtivarForm, AtivarNoDispositivoForm, ChaveForm, CompraForm, DesativarForm, DispositivoForm,
                    InutilizarForm, ProdutoForm, TransferirForm, TrocarForm)
from .models import Ativacao, Chave, Dispositivo, Modalidade, Produto

SITUACOES = [("disponivel", "Disponíveis"), ("em_uso", "Em uso"), ("vencida", "Vencidas"), ("invalida", "Inutilizadas")]
ORDENS = [("produto", "Produto"), ("compra_recente", "Compra mais recente"), ("compra_antiga", "Compra mais antiga"),
          ("vencimento", "Vencimento mais próximo"), ("cliente", "Cliente (dono)")]


def _erro(request, e: ValidationError):
    messages.error(request, " ".join(e.messages))


# ---------------------------------------------------------------- licenças (chaves)


def filtrar(request, qs=None):
    g = request.GET
    sit = g.get("situacao", "")
    base = qs if qs is not None else Chave.objects.all()
    qs = base.situacao(sit) if sit in dict(SITUACOES) else base.com_uso()
    qs = qs.select_related("produto__tipo", "cliente")
    if g.get("produto"):
        qs = qs.filter(produto_id=g["produto"])
    if g.get("modalidade"):
        qs = qs.filter(modalidade=g["modalidade"])
    if g.get("cliente"):
        qs = qs.filter(cliente_id=g["cliente"])
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(chave__icontains=q) | Q(produto__nome__icontains=q) | Q(nota_fiscal__icontains=q)
                       | Q(fornecedor__icontains=q) | Q(conta__icontains=q) | Q(observacoes__icontains=q)
                       | Q(cliente__nome__icontains=q) | Q(ativacoes__dispositivo__nome__icontains=q)).distinct()
    ordem = g.get("ordem", "produto")
    ordens = {
        "produto": ["produto__nome", "id"],
        "compra_recente": [F("data_compra").desc(nulls_last=True), "-id"],
        "compra_antiga": [F("data_compra").asc(nulls_last=True), "id"],
        "vencimento": [F("vencimento").asc(nulls_last=True), "produto__nome"],
        "cliente": ["cliente__nome", "produto__nome"],
    }
    return qs.order_by(*ordens.get(ordem, ordens["produto"])), ordem


def anotar_ativas(chaves):
    ativas = {}
    for a in (Ativacao.objects.filter(chave__in=[c.pk for c in chaves], desativada_em__isnull=True)
              .select_related("dispositivo__cliente")):
        ativas.setdefault(a.chave_id, []).append(a)
    for c in chaves:
        c.ativas_lista = ativas.get(c.pk, [])
    return chaves


def contexto_filtros(request):
    return {"situacoes": SITUACOES, "modalidades": Modalidade.choices, "ordens": ORDENS, "f": request.GET,
            "produtos": Produto.objects.all()}


@exige("estoque.view_chave")
def chaves(request):
    qs, ordem = filtrar(request)
    pagina = Paginator(qs, 30).get_page(request.GET.get("page"))
    anotar_ativas(list(pagina))
    params = request.GET.copy()
    params.pop("page", None)
    ctx = {"pagina": pagina, "total": pagina.paginator.count, "ordem": ordem, "querystring": params.urlencode(),
           "clientes": Cliente.objects.filter(chaves__isnull=False).distinct()}
    ctx.update(contexto_filtros(request))
    return render(request, "estoque/chaves.html", ctx)


@exige("estoque.view_chave")
def chaves_exportar(request):
    qs, _ = filtrar(request)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="licencas-{hoje():%Y-%m-%d}.csv"'
    resp.write("\ufeff")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Cliente (dono)", "Produto", "Chave", "Modalidade", "Situação", "Em uso", "Ativações permitidas",
                "Dispositivo(s)", "Compra", "Vencimento", "Fornecedor", "Nota fiscal", "Valor", "Observações"])
    for c in qs.prefetch_related("ativacoes__dispositivo"):
        at = [a for a in c.ativacoes.all() if a.ativa]
        w.writerow([c.cliente.nome, c.produto.nome, c.chave, c.get_modalidade_display(), c.situacao_label, c.uso_atual,
                    c.ativacoes_max, ", ".join(a.dispositivo.nome for a in at),
                    c.data_compra.strftime("%d/%m/%Y") if c.data_compra else "",
                    c.vencimento.strftime("%d/%m/%Y") if c.vencimento else "", c.fornecedor, c.nota_fiscal,
                    str(c.valor).replace(".", ",") if c.valor is not None else "", c.observacoes])
    return resp


@exige("estoque.view_chave")
def chave(request, pk):
    c = get_object_or_404(Chave.objects.select_related("produto__tipo", "criado_por", "cliente"), pk=pk)
    historico = c.ativacoes.select_related("dispositivo__cliente", "ativada_por", "desativada_por",
                                           "substituida_por__chave", "substituiu__chave")
    return render(request, "estoque/chave.html", {
        "c": c, "historico": historico, "inutilizar_form": InutilizarForm(), "transferir_form": TransferirForm(chave=c),
        "transferencias": c.transferencias.select_related("de", "para", "registrado_por"),
    })


@exige("estoque.add_chave")
def compra(request):
    if request.method == "POST":
        form = CompraForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            with transaction.atomic():
                criadas = [Chave.objects.create(
                    cliente=d["cliente"], produto=d["produto"], chave=k, modalidade=d["modalidade"],
                    ativacoes_max=d["ativacoes_max"], data_compra=d["data_compra"], vencimento=d["vencimento"],
                    fornecedor=d["fornecedor"], nota_fiscal=d["nota_fiscal"], valor=d["valor"], conta=d["conta"],
                    observacoes=d["observacoes"], criado_por=request.user) for k in d["lista"]]
                for c in criadas:
                    registrar(request.user, c, "criou", f"compra · NF {d['nota_fiscal']}" if d["nota_fiscal"] else "compra")
            messages.success(request, f"{len(criadas)} licença(s) de {d['produto']} cadastrada(s) para {d['cliente']}.")
            if len(criadas) == 1:
                return redirect(criadas[0])
            return redirect(reverse("estoque:chaves") + f"?produto={d['produto'].pk}&cliente={d['cliente'].pk}&ordem=compra_recente")
    else:
        inicial = {}
        p = Produto.objects.filter(pk=request.GET.get("produto")).first() if request.GET.get("produto", "").isdigit() else None
        if p:
            inicial.update(produto=p, modalidade=p.modalidade_padrao)
        if request.GET.get("cliente", "").isdigit():
            inicial["cliente"] = request.GET["cliente"]
        form = CompraForm(initial=inicial)
    modalidades = {p.id: p.modalidade_padrao for p in Produto.objects.all()}
    return render(request, "estoque/compra.html", {"form": form, "modalidades": modalidades})


@exige("estoque.change_chave")
def chave_editar(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    return formulario(request, ChaveForm, c, "Editar licença", c.get_absolute_url(), "Licença atualizada.")


@exige("estoque.delete_chave")
@require_POST
def chave_excluir(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    if c.ativacoes.exists() or c.transferencias.exists():
        messages.error(request, "Esta licença tem histórico e não pode ser excluída. Use “Inutilizar”.")
        return redirect(c)
    cliente, nome = c.cliente, str(c)
    c.delete()
    registrar(request.user, None, "excluiu", f"Licença {nome} (cadastrada por engano)", cliente=cliente)
    messages.success(request, "Licença excluída.")
    return redirect("estoque:chaves")


@exige("estoque.change_chave")
@require_POST
def chave_inutilizar(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    form = InutilizarForm(request.POST)
    if form.is_valid():
        servicos.inutilizar(c, form.cleaned_data["motivo"], form.cleaned_data["data"], request.user)
        messages.success(request, "Licença inutilizada. As ativações dela foram encerradas e ficam no histórico.")
    else:
        messages.error(request, "Informe o motivo.")
    return redirect(c)


@exige("estoque.change_chave")
@require_POST
def chave_reativar(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    servicos.reativar_chave(c, request.user)
    messages.success(request, "Licença voltou a ficar disponível.")
    return redirect(c)


@exige("estoque.change_chave")
@require_POST
def chave_transferir(request, pk):
    c = get_object_or_404(Chave, pk=pk)
    form = TransferirForm(request.POST, chave=c)
    if form.is_valid():
        try:
            servicos.transferir(c, form.cleaned_data["para"], request.user, form.cleaned_data["data"],
                                form.cleaned_data["observacao"])
            messages.success(request, f"Licença transferida para {form.cleaned_data['para']}.")
        except ValidationError as e:
            _erro(request, e)
    else:
        messages.error(request, "Selecione o novo dono.")
    return redirect(c)


@exige("estoque.add_ativacao")
def chave_ativar(request, pk):
    c = get_object_or_404(Chave.objects.select_related("produto", "cliente"), pk=pk)
    if not c.pode_ativar:
        messages.error(request, f"Esta licença não pode ser ativada (situação: {c.situacao_label.lower()}).")
        return redirect(c)
    if request.method == "POST":
        form = AtivarForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    disp = form.obter_dispositivo()
                    servicos.ativar(c, disp, request.user, form.cleaned_data["data"], form.cleaned_data["observacao"])
                messages.success(request, f"Licença ativada em {disp.nome} ({disp.cliente}).")
                return redirect(disp)
            except ValidationError as e:
                _erro(request, e)
    else:
        inicial = {"cliente": c.cliente}
        d = Dispositivo.objects.filter(pk=request.GET["dispositivo"]).first() if request.GET.get("dispositivo", "").isdigit() else None
        if d:
            inicial = {"cliente": d.cliente, "dispositivo": d}
        form = AtivarForm(initial=inicial)
    mapa = {}
    for d in Dispositivo.objects.filter(ativo=True).order_by("nome"):
        mapa.setdefault(d.cliente_id, []).append([d.pk, f"{d.nome}{' · ' + d.usuario if d.usuario else ''}"])
    return render(request, "estoque/ativar.html", {"c": c, "form": form, "mapa": mapa})


# ---------------------------------------------------------------- ativações


@exige("estoque.change_ativacao")
def desativar(request, pk):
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
                messages.success(request, "Licença desativada. O registro continua no histórico do dispositivo e da licença.")
                nxt = request.POST.get("next", "")
                return redirect(nxt if nxt.startswith("/") else a.dispositivo.get_absolute_url())
            except ValidationError as e:
                _erro(request, e)
    else:
        form = DesativarForm(initial={"destino": "estoque", "motivo": "formatacao"})
    return render(request, "estoque/desativar.html", {"a": a, "form": form, "next": request.GET.get("next", "")})


@exige("estoque.change_ativacao")
def trocar(request, pk):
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
                                                   "tem_estoque": len(form.fields["chave_estoque"].choices) > 1})


# ---------------------------------------------------------------- dispositivos


def filtrar_dispositivos(request, qs=None):
    g = request.GET
    qs = (qs if qs is not None else Dispositivo.objects.all()).select_related("cliente").annotate(
        ativas=Count("ativacoes", filter=Q(ativacoes__desativada_em__isnull=True)),
        historico=Count("ativacoes"), ultima=Max("ativacoes__ativada_em"))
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
    lista = list(qs)
    ativas = {}
    for a in Ativacao.objects.filter(desativada_em__isnull=True, dispositivo__in=lista).select_related("chave__produto__tipo"):
        ativas.setdefault(a.dispositivo_id, []).append(a)
    for d in lista:
        d.ativas_lista = ativas.get(d.pk, [])
    return lista, ordem


@exige("estoque.view_dispositivo")
def dispositivos(request):
    lista, ordem = filtrar_dispositivos(request)
    return render(request, "estoque/dispositivos.html", {
        "dispositivos": lista, "f": request.GET, "ordem": ordem,
        "clientes": Cliente.objects.filter(dispositivos__isnull=False).distinct(),
    })


@exige("estoque.view_dispositivo")
def dispositivo(request, pk):
    d = get_object_or_404(Dispositivo.objects.select_related("cliente"), pk=pk)
    historico = d.ativacoes.select_related("chave__produto__tipo", "chave__cliente", "ativada_por", "desativada_por",
                                           "substituida_por__chave", "substituiu__chave")
    return render(request, "estoque/dispositivo.html", {
        "d": d, "ativas": [a for a in historico if a.ativa], "historico": historico,
        "form_ativar": AtivarNoDispositivoForm(dispositivo=d),
    })


@exige("estoque.add_ativacao")
@require_POST
def dispositivo_ativar(request, pk):
    d = get_object_or_404(Dispositivo, pk=pk)
    form = AtivarNoDispositivoForm(request.POST, dispositivo=d)
    if form.is_valid():
        try:
            servicos.ativar(form.cleaned_data["chave"], d, request.user, form.cleaned_data["data"],
                            form.cleaned_data["observacao"])
            messages.success(request, "Licença ativada neste dispositivo.")
        except ValidationError as e:
            _erro(request, e)
    else:
        messages.error(request, "Selecione uma licença disponível.")
    return redirect(d)


@exige("estoque.add_dispositivo")
def dispositivo_novo(request):
    inicial = {"cliente": request.GET["cliente"]} if request.GET.get("cliente", "").isdigit() else None
    return formulario(request, DispositivoForm, None, "Novo dispositivo", reverse("estoque:dispositivos"),
                      "Dispositivo cadastrado.", inicial=inicial)


@exige("estoque.change_dispositivo")
def dispositivo_editar(request, pk):
    d = get_object_or_404(Dispositivo, pk=pk)
    return formulario(request, DispositivoForm, d, "Editar dispositivo", d.get_absolute_url(), "Dispositivo salvo.")


@exige("estoque.delete_dispositivo")
@require_POST
def dispositivo_excluir(request, pk):
    d = get_object_or_404(Dispositivo, pk=pk)
    try:
        cliente, nome = d.cliente, str(d)
        d.delete()
        registrar(request.user, None, "excluiu", f"Dispositivo {nome} (cadastrado por engano)", cliente=cliente)
        messages.success(request, "Dispositivo excluído.")
        return redirect("estoque:dispositivos")
    except ProtectedError:
        messages.error(request, "Este dispositivo tem histórico de ativações e não pode ser excluído. Marque-o como inativo.")
        return redirect(d)


# ---------------------------------------------------------------- produtos


def resumo_produtos(somente_ativos=False):
    """Contagens por produto em poucas consultas (sem uma consulta por produto)."""
    produtos = list((Produto.objects.filter(ativo=True) if somente_ativos else Produto.objects.all()).select_related("tipo"))
    def por_produto(qs):
        return dict(qs.values_list("produto_id").annotate(n=Count("id")))
    total = por_produto(Chave.objects.all())
    disp = por_produto(Chave.objects.situacao("disponivel"))
    uso = por_produto(Chave.objects.situacao("em_uso"))
    inut = por_produto(Chave.objects.filter(invalida=True))
    out = []
    for p in produtos:
        d = disp.get(p.pk, 0)
        out.append({"p": p, "total": total.get(p.pk, 0), "disponiveis": d, "em_uso": uso.get(p.pk, 0),
                    "inutilizadas": inut.get(p.pk, 0), "baixo": d < p.estoque_minimo})
    return out


@exige("estoque.view_produto")
def produtos(request):
    return render(request, "estoque/produtos.html", {"produtos": resumo_produtos()})


@exige("estoque.add_produto")
def produto_novo(request):
    return formulario(request, ProdutoForm, None, "Novo produto", reverse("estoque:produtos"), "Produto salvo.",
                      destino=reverse("estoque:produtos"))


@exige("estoque.change_produto")
def produto_editar(request, pk):
    p = get_object_or_404(Produto, pk=pk)
    return formulario(request, ProdutoForm, p, "Editar produto", reverse("estoque:produtos"), "Produto salvo.",
                      destino=reverse("estoque:produtos"))


@exige("estoque.delete_produto")
@require_POST
def produto_excluir(request, pk):
    p = get_object_or_404(Produto, pk=pk)
    try:
        nome = str(p)
        p.delete()
        registrar(request.user, None, "excluiu", f"Produto {nome}")
        messages.success(request, "Produto excluído.")
    except ProtectedError:
        messages.error(request, "Há licenças deste produto. Desative o produto em vez de excluir.")
    return redirect("estoque:produtos")
