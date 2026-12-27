from django.urls import path

from fila import views

urlpatterns = [
    path("admin/sistema/fila", views.lista),
    path("admin/sistema/fila/<str:trabalho_id>/tentar", views.tentar_de_novo),
]
