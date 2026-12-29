"""Rotas dos cadastros do painel: catálogo, empresa, empresas, usuários, auditoria e uploads."""

from django.urls import path

from painel.views import auditoria, cadastros, cadastros_uploads, empresa, grupos, usuarios

urlpatterns = [
    path("admin/catalogo", cadastros.catalogo),
    path("admin/comercial/produtos", cadastros.catalogo),
    path("admin/catalogo/<str:pid>/alternar", cadastros.alternar_produto),
    path("admin/catalogo/<str:pid>/excluir", cadastros.excluir_produto),
    path("admin/empresa", empresa.empresa),
    path("admin/empresas", empresa.empresas),
    path("admin/empresas/<str:eid>/alternar", empresa.alternar_empresa),
    path("admin/usuarios", usuarios.usuarios),
    path("admin/grupos", grupos.lista),
    path("admin/grupos/<str:gid>", grupos.editar),
    path("admin/grupos/<str:gid>/excluir", grupos.excluir),
    path("admin/usuarios/salvar", usuarios.salvar),
    path("admin/usuarios/<str:uid>", usuarios.usuario),
    path("admin/usuarios/<str:uid>/redefinir-senha", usuarios.redefinir_senha),
    path("admin/usuarios/<str:uid>/excluir", usuarios.excluir),
    path("admin/auditoria", auditoria.auditoria),
    path("api/uploads", cadastros_uploads.uploads),
]
