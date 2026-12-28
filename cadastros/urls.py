from django.urls import path

from . import views

app_name = "cadastros"

urlpatterns = [
    path("clientes/", views.clientes, name="clientes"),
    path("clientes/novo/", views.cliente_novo, name="cliente_novo"),
    path("clientes/<int:pk>/", views.cliente, name="cliente"),
    path("clientes/<int:pk>/editar/", views.cliente_editar, name="cliente_editar"),
    path("clientes/<int:pk>/excluir/", views.cliente_excluir, name="cliente_excluir"),
    path("clientes/<int:cliente_pk>/contatos/novo/", views.contato_novo, name="contato_novo"),
    path("contatos/<int:pk>/editar/", views.contato_editar, name="contato_editar"),
    path("contatos/<int:pk>/excluir/", views.contato_excluir, name="contato_excluir"),
    path("configuracoes/categorias/", views.categorias, name="categorias"),
    path("configuracoes/categorias/nova/", views.categoria_nova, name="categoria_nova"),
    path("configuracoes/categorias/<int:pk>/editar/", views.categoria_editar, name="categoria_editar"),
    path("configuracoes/categorias/<int:pk>/excluir/", views.categoria_excluir, name="categoria_excluir"),
]
