from django.urls import path

from conversas import views, whatsapp_views

urlpatterns = [
    path("admin/conversas", views.caixa),
    path("admin/conversas/novo", views.novo),
    path("admin/conversas/caixa", views.minha_caixa),
    path("admin/conversas/whatsapp", views.whatsapp),
    path("admin/conversas/whatsapp/config", whatsapp_views.configurar),
    path("admin/conversas/whatsapp/estado", whatsapp_views.estado),
    path("api/conversas/whatsapp/<str:token>", whatsapp_views.webhook),
    path("admin/conversas/anexos/<str:aid>", views.baixar),
    path("admin/conversas/<str:cid>/responder", views.responder),
    path("admin/conversas/<str:cid>/acao", views.acao),
]
