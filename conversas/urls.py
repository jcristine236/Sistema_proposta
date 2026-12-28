from django.urls import path

from conversas import views

urlpatterns = [
    path("admin/conversas", views.caixa),
    path("admin/conversas/novo", views.novo),
    path("admin/conversas/caixa", views.minha_caixa),
    path("admin/conversas/<str:cid>/responder", views.responder),
    path("admin/conversas/<str:cid>/acao", views.acao),
]
