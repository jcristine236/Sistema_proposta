from django.urls import path

from leads import views

urlpatterns = [
    path("admin/leads", views.busca),
    path("admin/leads/adicionar", views.adicionar),
    path("admin/sistema/cnpj", views.base),
]
