from django.urls import include, path

from painel.views import auth, conta, inicio, passos, relatorios, staff

urlpatterns = [
    path("", auth.raiz),
    path("login", auth.login),
    path("admin/sair", auth.sair),
    path("admin/empresa-ativa", auth.empresa_ativa),
    path("admin/conta", conta.conta),
    path("admin/primeiros-passos", passos.primeiros_passos),
    path("admin/primeiros-passos/marcar", passos.marcar),
    path("admin/primeiros-passos/ocultar", passos.ocultar),
    path("admin/favoritos", conta.favorito),
    path("admin/sem-permissao", inicio.sem_permissao),
    path("admin/plano", staff.plano_e_uso),
    path("admin/staff", staff.inicio),
    path("admin/staff/planos", staff.planos),
    path("admin/staff/clientes/<str:cid>", staff.cliente),
    path("admin/staff/clientes/<str:cid>/vincular", staff.vincular),
    path("admin/staff/pedidos/<str:pid>/atender", staff.atender),
    path("admin", inicio.inicio),
    path("admin/leads/painel", inicio.departamento, {"chave": "leads"}),
    path("admin/comercial/painel", inicio.departamento, {"chave": "comercial"}),
    path("admin/conversas/painel", inicio.departamento, {"chave": "conversas"}),
    path("admin/relatorios/<str:depto>", relatorios.indice),
    path("admin/relatorios/<str:depto>/<str:chave>", relatorios.detalhe),
    path("admin/propostas/painel", inicio.departamento, {"chave": "propostas"}),
    path("admin/marketing/painel", inicio.departamento, {"chave": "marketing"}),
    # Cadastros (clientes, catálogo, empresa, empresas, usuários, auditoria, uploads)
    path("", include("painel.urls_cadastros")),
]
