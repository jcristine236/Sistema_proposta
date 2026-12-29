from django.urls import path

from automacoes import views

urlpatterns = [
    path("admin/automacoes", views.lista),
    path("admin/automacoes/painel", views.painel),
    path("admin/automacoes/nova", views.nova),
    path("admin/automacoes/historico", views.historico),
    path("admin/automacoes/protecao", views.protecao),
    path("admin/automacoes/<str:rid>", views.editar),
    path("admin/automacoes/<str:rid>/alternar", views.alternar),
    path("admin/automacoes/<str:rid>/excluir", views.excluir),
    path("admin/automacoes/<str:rid>/rodar", views.rodar),
]
