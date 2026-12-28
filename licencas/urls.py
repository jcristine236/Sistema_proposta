from django.urls import path

from . import views

app_name = "licencas"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("exportar.csv", views.exportar, name="exportar"),
    path("novo/", views.novo, name="novo"),
    path("consulta/", views.consulta_previa, name="consulta_previa"),
    path("consultar-todas/", views.consultar_todas, name="consultar_todas"),
    path("<int:pk>/consultar/", views.consultar_agora, name="consultar"),
    path("<int:pk>/usar-data-consulta/", views.usar_data_consulta, name="usar_data_consulta"),
    path("<int:pk>/", views.detalhe, name="detalhe"),
    path("<int:pk>/editar/", views.editar, name="editar"),
    path("<int:pk>/baixa/", views.baixa, name="baixa"),
    path("<int:pk>/ativo/", views.alternar_ativo, name="ativo"),
    path("<int:pk>/excluir/", views.excluir, name="excluir"),
]
