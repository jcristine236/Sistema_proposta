from django.contrib import messages
from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core import registro
from core.auditoria import registrar
from core.telas import formulario
from core.datas import hoje
from core.models import Anexo
from core.permissoes import exige

from .forms import CategoriaForm, ClienteForm, ContatoForm
from .models import Categoria, Cliente, Contato


# ---------------------------------------------------------------- clientes


ORDENS = {
    "nome": "Nome (A–Z)",
    "proximo": "Vencimento mais próximo",
    "distante": "Vencimento mais distante",
    "pendencias": "Mais pendências",
    "itens": "Mais itens",
}


@exige("cadastros.view_cliente")
def clientes(request):
    q = request.GET.get("q", "").strip()
    qs = Cliente.objects.all()
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(codigo__icontains=q) | Q(documento__icontains=q) | Q(contato__icontains=q))
    if request.GET.get("inativos") != "1":
        qs = qs.filter(ativo=True)
    lista = list(qs)
    ind = registro.indicadores_clientes([c.pk for c in lista], hoje())
    for c in lista:
        c.ind = ind.get(c.pk, {})
    ordem = request.GET.get("ordem", "nome")
    longe = hoje().replace(year=9999)
    chaves = {
        "proximo": lambda c: (c.ind.get("proximo") or longe, c.nome.lower()),
        "distante": lambda c: (-(c.ind["proximo"].toordinal()) if c.ind.get("proximo") else 1, c.nome.lower()),
        "pendencias": lambda c: (-c.ind.get("vencidas", 0), -c.ind.get("proximas", 0), c.nome.lower()),
        "itens": lambda c: (-c.ind.get("itens", 0), c.nome.lower()),
    }
    lista.sort(key=chaves.get(ordem, lambda c: c.nome.lower()))
    return render(request, "cadastros/clientes.html", {"clientes": lista, "f": request.GET, "ordem": ordem,
                                                       "ordens": ORDENS.items(), "ref": hoje()})


@exige("cadastros.view_cliente")
def cliente(request, pk):
    c = get_object_or_404(Cliente, pk=pk)
    abas = registro.abas_cliente(request.user)
    chave = request.GET.get("aba") or "resumo"
    if chave not in {a.chave for a in abas}:
        chave = "resumo"
    aba = next(a for a in abas if a.chave == chave)
    lista_abas = [{"chave": a.chave, "rotulo": a.rotulo, "icone": a.icone,
                   "n": a.contador(c) if a.contador else None} for a in abas]
    ctx = {"cliente": c, "abas": lista_abas, "aba": aba, "aba_atual": chave}
    ctx.update(aba.contexto(request, c) or {})
    return render(request, "cadastros/cliente.html", ctx)


def contexto_resumo(request, c):
    cartoes = []
    for a in registro.abas_cliente(request.user):
        if a.resumo:
            for card in a.resumo(c):
                card.setdefault("url", f"?aba={a.chave}")
                cartoes.append(card)
    return {"cartoes": cartoes, "contatos": c.contatos.all()}


def contexto_historico(request, c):
    return {"registros": c.auditoria.select_related("usuario")[:100]}


@exige("cadastros.add_cliente")
def cliente_novo(request):
    return formulario(request, ClienteForm, None, "Novo cliente", reverse("cadastros:clientes"), "Cliente cadastrado.")


@exige("cadastros.change_cliente")
def cliente_editar(request, pk):
    c = get_object_or_404(Cliente, pk=pk)
    return formulario(request, ClienteForm, c, "Editar cliente", c.get_absolute_url(), "Cliente salvo.")


@exige("cadastros.delete_cliente")
@require_POST
def cliente_excluir(request, pk):
    c = get_object_or_404(Cliente, pk=pk)
    try:
        nome = str(c)
        Anexo.objects.filter(cliente=c).delete()
        c.delete()
        registrar(request.user, None, "excluiu", f"Cliente {nome}")
        messages.success(request, "Cliente excluído.")
        return redirect("cadastros:clientes")
    except ProtectedError:
        messages.error(request, "Este cliente tem vencimentos, licenças ou dispositivos. Marque-o como inativo em vez de excluir.")
        return redirect(c)


# ---------------------------------------------------------------- contatos


@exige("cadastros.add_contato")
def contato_novo(request, cliente_pk):
    c = get_object_or_404(Cliente, pk=cliente_pk)
    obj = Contato(cliente=c)
    return formulario(request, ContatoForm, obj, f"Novo contato · {c}", c.get_absolute_url(), "Contato adicionado.")


@exige("cadastros.change_contato")
def contato_editar(request, pk):
    obj = get_object_or_404(Contato, pk=pk)
    return formulario(request, ContatoForm, obj, f"Editar contato · {obj.cliente}", obj.get_absolute_url(), "Contato salvo.")


@exige("cadastros.delete_contato")
@require_POST
def contato_excluir(request, pk):
    obj = get_object_or_404(Contato, pk=pk)
    url = obj.get_absolute_url()
    registrar(request.user, obj.cliente, "removeu contato", obj.nome)
    obj.delete()
    messages.success(request, "Contato removido.")
    return redirect(url)


# ---------------------------------------------------------------- categorias


@exige("cadastros.view_categoria")
def categorias(request):
    lista = list(Categoria.objects.all())
    for cat in lista:
        cat.usos = []
        for rel in Categoria._meta.related_objects:
            n = getattr(cat, rel.get_accessor_name()).count()
            if n:
                cat.usos.append((rel.related_model._meta.verbose_name_plural, n))
    return render(request, "cadastros/categorias.html", {"categorias": lista})


@exige("cadastros.add_categoria")
def categoria_nova(request):
    return formulario(request, CategoriaForm, None, "Nova categoria", reverse("cadastros:categorias"), "Categoria salva.",
                      extra={"preview_icone": True}, destino=reverse("cadastros:categorias"))


@exige("cadastros.change_categoria")
def categoria_editar(request, pk):
    obj = get_object_or_404(Categoria, pk=pk)
    return formulario(request, CategoriaForm, obj, "Editar categoria", reverse("cadastros:categorias"), "Categoria salva.",
                      extra={"preview_icone": True}, destino=reverse("cadastros:categorias"))


@exige("cadastros.delete_categoria")
@require_POST
def categoria_excluir(request, pk):
    obj = get_object_or_404(Categoria, pk=pk)
    try:
        nome = str(obj)
        obj.delete()
        registrar(request.user, None, "excluiu", f"Categoria {nome}")
        messages.success(request, "Categoria excluída.")
    except ProtectedError:
        messages.error(request, "Esta categoria está em uso. Desative-a em vez de excluir.")
    return redirect("cadastros:categorias")
