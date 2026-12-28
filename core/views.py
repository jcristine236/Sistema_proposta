from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import avisos, registro
from .auditoria import registrar, salvar_form, snapshot
from .forms import AnexoForm, ConfiguracaoForm, LoginForm
from .models import Anexo, Auditoria, Configuracao, EnvioAviso
from .permissoes import exige


class LoginView(auth_views.LoginView):
    template_name = "core/login.html"
    authentication_form = LoginForm


@exige()
def inicio(request):
    blocos = []
    for b in registro.blocos_inicio(request.user):
        ctx = b.contexto(request)
        if ctx is not None:
            blocos.append((b.template, ctx))
    ultimo = EnvioAviso.objects.exclude(tipo="teste").first()
    return render(request, "core/inicio.html", {"blocos": blocos, "ultimo_envio": ultimo})


@exige()
def buscar(request):
    q = request.GET.get("q", "").strip()
    resultados = registro.buscar(q, request.user) if len(q) >= 2 else []
    grupos = {}
    for r in resultados:
        grupos.setdefault(r.grupo, []).append(r)
    if len(resultados) == 1:
        return redirect(resultados[0].url)
    return render(request, "core/buscar.html", {"q": q, "grupos": grupos, "total": len(resultados)})


# ---------------------------------------------------------------- auditoria


@exige("core.gerenciar_portal")
def auditoria(request):
    qs = Auditoria.objects.select_related("usuario", "cliente")
    g = request.GET
    if g.get("usuario"):
        qs = qs.filter(usuario_id=g["usuario"])
    if g.get("acao"):
        qs = qs.filter(acao=g["acao"])
    if g.get("q"):
        qs = qs.filter(objeto__icontains=g["q"]) | qs.filter(descricao__icontains=g["q"])
    pagina = Paginator(qs, 50).get_page(g.get("page"))
    from django.contrib.auth import get_user_model
    params = g.copy()
    params.pop("page", None)
    return render(request, "core/auditoria.html", {
        "pagina": pagina, "f": g, "querystring": params.urlencode(),
        "usuarios": get_user_model().objects.order_by("username"),
        "acoes": Auditoria.objects.order_by("acao").values_list("acao", flat=True).distinct(),
    })


# ---------------------------------------------------------------- avisos por e-mail


@exige("core.gerenciar_portal")
def notificacoes(request):
    cfg = Configuracao.atual()
    if request.method == "POST":
        antes = snapshot(cfg)
        form = ConfiguracaoForm(request.POST, instance=cfg)
        if form.is_valid():
            salvar_form(form, request.user, antes)
            messages.success(request, "Configurações salvas.")
            return redirect("core:notificacoes")
    else:
        form = ConfiguracaoForm(instance=cfg)
    itens, assunto, _ = avisos.previa()
    return render(request, "core/notificacoes.html", {
        "form": form, "cfg": cfg, "envios": EnvioAviso.objects.select_related("usuario")[:20],
        "previa_qtd": len(itens), "previa_assunto": assunto,
    })


@exige("core.gerenciar_portal")
def notificacoes_previa(request):
    _, _, html = avisos.previa()
    return HttpResponse(html or "<p style='font-family:sans-serif'>Nenhum aviso pendente hoje.</p>")


@exige("core.gerenciar_portal")
@require_POST
def notificacoes_acao(request, acao):
    if acao == "teste":
        envio = avisos.enviar_teste(request.user)
    elif acao == "enviar":
        envio = avisos.executar(tipo="manual", usuario=request.user)
    else:
        raise Http404
    if envio.status == EnvioAviso.Status.FALHA:
        messages.error(request, f"Falha no envio: {envio.erro}")
    elif envio.status == EnvioAviso.Status.NADA:
        messages.info(request, "Nenhum aviso pendente hoje.")
    else:
        messages.success(request, f"E-mail enviado para {envio.destinatarios}.")
    return redirect("core:notificacoes")


# ---------------------------------------------------------------- anexos (servidos só para quem pode ver o objeto)


def _alvo(ct_id, obj_id):
    ct = get_object_or_404(ContentType, pk=ct_id)
    obj = ct.get_object_for_this_type(pk=obj_id)
    return ct, obj


def _pode_ver(user, ct):
    return user.has_perm(f"{ct.app_label}.view_{ct.model}")


@exige("core.add_anexo")
@require_POST
def anexo_enviar(request, ct_id, obj_id):
    ct, obj = _alvo(ct_id, obj_id)
    if not _pode_ver(request.user, ct):
        raise PermissionDenied
    form = AnexoForm(request.POST, request.FILES)
    if form.is_valid():
        arq = form.cleaned_data["arquivo"]
        from .auditoria import cliente_de
        a = Anexo.objects.create(content_type=ct, object_id=str(obj.pk), arquivo=arq, nome=arq.name[:200],
                                 tamanho=arq.size, descricao=form.cleaned_data["descricao"], enviado_por=request.user,
                                 cliente=cliente_de(obj))
        registrar(request.user, obj, "anexou", a.nome)
        messages.success(request, f"Arquivo “{a.nome}” anexado.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect(request.POST.get("next") or "/")


@exige("core.view_anexo")
def anexo_baixar(request, pk):
    a = get_object_or_404(Anexo, pk=pk)
    if not _pode_ver(request.user, a.content_type):
        raise PermissionDenied
    try:
        return FileResponse(a.arquivo.open("rb"), as_attachment=request.GET.get("ver") != "1", filename=a.nome)
    except FileNotFoundError:
        raise Http404("Arquivo não encontrado no servidor.")


@exige("core.delete_anexo")
@require_POST
def anexo_excluir(request, pk):
    a = get_object_or_404(Anexo, pk=pk)
    if a.alvo is not None:
        registrar(request.user, a.alvo, "removeu anexo", a.nome)
    a.arquivo.delete(save=False)
    a.delete()
    messages.success(request, "Anexo removido.")
    return redirect(request.POST.get("next") or "/")


# ---------------------------------------------------------------- páginas de erro


def erro_403(request, exception=None):
    return render(request, "core/erro.html", {"codigo": 403, "titulo": "Sem permissão",
                                              "texto": "Seu usuário não tem acesso a esta área. Fale com um administrador."},
                  status=403)


def erro_404(request, exception=None):
    return render(request, "core/erro.html", {"codigo": 404, "titulo": "Página não encontrada",
                                              "texto": "O endereço não existe ou o registro foi removido."}, status=404)


def erro_500(request):
    return render(request, "core/erro.html", {"codigo": 500, "titulo": "Erro no servidor",
                                              "texto": "Algo deu errado. Tente de novo; se continuar, avise o suporte."},
                  status=500)
