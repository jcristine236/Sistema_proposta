from django.urls import path

from . import views

app_name = "estoque"

urlpatterns = [
    path("", views.painel, name="painel"),
    path("chaves/", views.chaves, name="chaves"),
    path("chaves/exportar.csv", views.chaves_exportar, name="chaves_exportar"),
    path("chaves/comprar/", views.compra, name="compra"),
    path("chaves/<int:pk>/", views.chave, name="chave"),
    path("chaves/<int:pk>/editar/", views.chave_editar, name="chave_editar"),
    path("chaves/<int:pk>/ativar/", views.chave_ativar, name="chave_ativar"),
    path("chaves/<int:pk>/inutilizar/", views.chave_inutilizar, name="chave_inutilizar"),
    path("chaves/<int:pk>/reativar/", views.chave_reativar, name="chave_reativar"),
    path("chaves/<int:pk>/excluir/", views.chave_excluir, name="chave_excluir"),
    path("ativacoes/<int:pk>/desativar/", views.ativacao_desativar, name="desativar"),
    path("ativacoes/<int:pk>/trocar/", views.ativacao_trocar, name="trocar"),
    path("dispositivos/", views.dispositivos, name="dispositivos"),
    path("dispositivos/novo/", views.dispositivo_form, name="dispositivo_novo"),
    path("dispositivos/<int:pk>/", views.dispositivo, name="dispositivo"),
    path("dispositivos/<int:pk>/editar/", views.dispositivo_form, name="dispositivo_editar"),
    path("dispositivos/<int:pk>/ativar/", views.dispositivo_ativar, name="dispositivo_ativar"),
    path("dispositivos/<int:pk>/excluir/", views.dispositivo_excluir, name="dispositivo_excluir"),
    path("produtos/", views.produtos, name="produtos"),
    path("produtos/novo/", views.produto_form, name="produto_novo"),
    path("produtos/<int:pk>/editar/", views.produto_form, name="produto_editar"),
    path("produtos/<int:pk>/excluir/", views.produto_excluir, name="produto_excluir"),
]
