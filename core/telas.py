"""Telas genéricas reutilizadas pelos módulos."""
from django.contrib import messages
from django.shortcuts import redirect, render

from .auditoria import salvar_form, snapshot


def formulario(request, form_class, obj, titulo, voltar, sucesso, inicial=None, template="core/form.html", extra=None,
               destino=None):
    """Tela genérica de cadastro/edição com auditoria."""
    antes = snapshot(obj)
    if request.method == "POST":
        form = form_class(request.POST, instance=obj)
        if form.is_valid():
            obj = salvar_form(form, request.user, antes)
            messages.success(request, sucesso)
            return redirect(destino or obj.get_absolute_url())
    else:
        form = form_class(instance=obj, initial=inicial)
    ctx = {"form": form, "obj": obj, "titulo": titulo, "voltar": voltar}
    ctx.update(extra or {})
    return render(request, template, ctx)
