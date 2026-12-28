from django.urls import path

from assistente import views

urlpatterns = [
    path("admin/assistente", views.lista),
    path("admin/assistente/gerar", views.gerar),
    path("admin/assistente/config", views.configurar),
    path("admin/assistente/<str:sid>", views.acao),
]
