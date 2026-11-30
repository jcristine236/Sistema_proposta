from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("licencas/", views.licencas_lista, name="licencas_lista"),
    path("licencas/exportar.csv", views.licencas_exportar, name="licencas_exportar"),
    path("licencas/nova/", views.licenca_form, name="licenca_nova"),
    path("licencas/<int:pk>/", views.licenca_detalhe, name="licenca_detalhe"),
    path("licencas/<int:pk>/editar/", views.licenca_form, name="licenca_editar"),
    path("licencas/<int:pk>/baixa/", views.licenca_baixa, name="licenca_baixa"),
    path("licencas/<int:pk>/ativo/", views.licenca_ativo, name="licenca_ativo"),
    path("licencas/<int:pk>/excluir/", views.licenca_excluir, name="licenca_excluir"),
    path("clientes/", views.clientes_lista, name="clientes_lista"),
    path("clientes/novo/", views.cliente_form, name="cliente_novo"),
    path("clientes/<int:pk>/", views.cliente_detalhe, name="cliente_detalhe"),
    path("clientes/<int:pk>/editar/", views.cliente_form, name="cliente_editar"),
    path("clientes/<int:pk>/excluir/", views.cliente_excluir, name="cliente_excluir"),
    path("tipos/", views.tipos_lista, name="tipos_lista"),
    path("tipos/novo/", views.tipo_form, name="tipo_novo"),
    path("tipos/<int:pk>/editar/", views.tipo_form, name="tipo_editar"),
    path("tipos/<int:pk>/excluir/", views.tipo_excluir, name="tipo_excluir"),
]
