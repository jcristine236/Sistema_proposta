from django.urls import path

from assistente import views

urlpatterns = [
    path("admin/assistente", views.lista),
    path("admin/assistente/gerar", views.gerar),
    path("admin/assistente/config", views.configurar),
    path("admin/assistente/pacote", views.pacote),
    path("admin/assistente/planos", views.planos),
    path("admin/assistente/playbook", views.playbook),
    path("admin/assistente/playbook/novo", views.material),
    path("admin/assistente/playbook/partida", views.partida),
    path("admin/assistente/playbook/<int:numero>", views.material),
    path("admin/assistente/<str:sid>", views.acao),
]
