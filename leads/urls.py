from django.urls import path

from leads import fontes, publico, telas, views

urlpatterns = [
    path("admin/leads", views.busca),
    path("admin/leads/adicionar", views.adicionar),
    path("admin/leads/lista", telas.lista),
    path("admin/leads/acao", telas.acao),
    path("admin/leads/fontes", fontes.fontes),
    path("admin/leads/google", fontes.google_view),
    path("admin/leads/importar", fontes.importar),
    path("admin/leads/importar/<str:iid>", fontes.importar_mapa),
    path("admin/leads/formularios", fontes.formularios),
    path("admin/leads/formularios/<str:fid>", fontes.formulario),
    path("admin/leads/extensao", fontes.extensao),
    path("admin/leads/extensao/baixar", fontes.extensao_baixar),
    path("admin/sistema/cnpj", views.base),
    path("f/<str:token>", publico.formulario),
    path("api/leads/formulario/<str:token>", publico.api_formulario),
    path("api/leads/captura", publico.api_captura),
    path("api/leads/eu", publico.api_eu),
]
