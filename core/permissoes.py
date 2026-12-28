"""Permissões do portal.

Cada tela exige a permissão do modelo correspondente (view/add/change/delete). Três grupos padrão
são criados/atualizados automaticamente a cada `migrate`:

- Administradores: tudo, inclusive usuários, configurações e auditoria.
- Operação: consulta, cadastra e altera; não exclui nada e não mexe em configurações.
- Consulta: só visualiza.
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

APPS_PORTAL = ["core", "cadastros", "licencas", "estoque"]


def exige(*perms):
    def deco(view):
        @login_required
        @wraps(view)
        def w(request, *a, **k):
            if perms and not request.user.has_perms(perms):
                raise PermissionDenied
            return view(request, *a, **k)
        return w
    return deco


def configurar_grupos(sender=None, **kwargs):
    from django.contrib.auth.models import Group, Permission

    todas = Permission.objects.filter(content_type__app_label__in=APPS_PORTAL)
    if not todas.exists():
        return
    usuarios = Permission.objects.filter(content_type__app_label="auth")
    operacao = todas.filter(codename__regex=r"^(view|add|change)_").exclude(content_type__app_label="core") \
        | Permission.objects.filter(content_type__app_label="core", codename__in=["view_anexo", "add_anexo", "delete_anexo"])
    consulta = todas.filter(codename__startswith="view_").exclude(
        content_type__app_label="core", codename__in=["view_auditoria", "view_configuracao", "view_envioaviso"])

    for nome, perms in (("Administradores", todas | usuarios), ("Operação", operacao), ("Consulta", consulta)):
        g, _ = Group.objects.get_or_create(name=nome)
        g.permissions.set(perms)
