from django.urls import path

from . import views

app_name = "estoque"

urlpatterns = [
    path("", views.chaves, name="chaves"),
    path("exportar.csv", views.chaves_exportar, name="chaves_exportar"),
    path("cadastrar/", views.compra, name="compra"),
    path("<int:pk>/", views.chave, name="chave"),
    path("<int:pk>/editar/", views.chave_editar, name="chave_editar"),
    path("<int:pk>/ativar/", views.chave_ativar, name="chave_ativar"),
    path("<int:pk>/transferir/", views.chave_transferir, name="chave_transferir"),
    path("<int:pk>/inutilizar/", views.chave_inutilizar, name="chave_inutilizar"),
    path("<int:pk>/reativar/", views.chave_reativar, name="chave_reativar"),
    path("<int:pk>/excluir/", views.chave_excluir, name="chave_excluir"),
    path("ativacoes/<int:pk>/desativar/", views.desativar, name="desativar"),
    path("ativacoes/<int:pk>/trocar/", views.trocar, name="trocar"),
    path("dispositivos/", views.dispositivos, name="dispositivos"),
    path("dispositivos/novo/", views.dispositivo_novo, name="dispositivo_novo"),
    path("dispositivos/<int:pk>/", views.dispositivo, name="dispositivo"),
    path("dispositivos/<int:pk>/editar/", views.dispositivo_editar, name="dispositivo_editar"),
    path("dispositivos/<int:pk>/ativar/", views.dispositivo_ativar, name="dispositivo_ativar"),
    path("dispositivos/<int:pk>/excluir/", views.dispositivo_excluir, name="dispositivo_excluir"),
    path("produtos/", views.produtos, name="produtos"),
    path("produtos/novo/", views.produto_novo, name="produto_novo"),
    path("produtos/<int:pk>/editar/", views.produto_editar, name="produto_editar"),
    path("produtos/<int:pk>/excluir/", views.produto_excluir, name="produto_excluir"),
]
