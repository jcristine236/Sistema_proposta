from django.urls import path

from . import views

app_name = "licencas"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("exportar.csv", views.exportar, name="exportar"),
    path("novo/", views.novo, name="novo"),
    path("<int:pk>/", views.detalhe, name="detalhe"),
    path("<int:pk>/editar/", views.editar, name="editar"),
    path("<int:pk>/baixa/", views.baixa, name="baixa"),
    path("<int:pk>/ativo/", views.alternar_ativo, name="ativo"),
    path("<int:pk>/excluir/", views.excluir, name="excluir"),
]
