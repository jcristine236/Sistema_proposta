from django.urls import path

from conversas import comentarios_views, outras_redes_views, redes_views, views, whatsapp_views

urlpatterns = [
    path("admin/conversas", views.caixa),
    path("admin/conversas/novo", views.novo),
    path("admin/conversas/caixa", views.minha_caixa),
    path("admin/conversas/whatsapp", views.whatsapp),
    path("admin/conversas/whatsapp/config", whatsapp_views.configurar),
    path("admin/conversas/whatsapp/estado", whatsapp_views.estado),
    path("api/conversas/whatsapp/<str:token>", whatsapp_views.webhook),
    path("admin/conversas/whatsapp/oficial", whatsapp_views.oficial_cadastro),
    path("admin/conversas/whatsapp/modelo", views.whatsapp_modelo),
    path("api/conversas/whatsapp-oficial", whatsapp_views.webhook_meta),
    path("admin/conversas/redes", redes_views.configurar),
    path("admin/conversas/comentarios", comentarios_views.lista),
    path("admin/conversas/comentarios/<str:cid>", comentarios_views.acao),
    path("admin/conversas/redes/paginas", redes_views.paginas),
    path("admin/conversas/redes/escolher", outras_redes_views.escolher),
    path("admin/conversas/redes/telegram", outras_redes_views.conectar_telegram),
    path("admin/conversas/redes/conta/<str:cid>", outras_redes_views.conta),
    path("admin/conversas/redes/<str:rede>/conectar", outras_redes_views.conectar),
    path("admin/conversas/redes/<str:rede>/retorno", outras_redes_views.retorno),
    path("api/conversas/telegram/<str:token>", outras_redes_views.webhook_telegram),
    path("admin/conversas/pessoas", views.buscar_pessoas),
    path("api/conversas/meta", redes_views.webhook),
    path("api/conversas/meta/<str:token>", redes_views.webhook),
    path("api/conversas/arquivo/<str:assinado>", redes_views.arquivo_publico),
    path("api/conversas/whatsapp-oficial/<str:token>", whatsapp_views.webhook_meta),
    path("admin/conversas/anexos/<str:aid>", views.baixar),
    path("admin/conversas/<str:cid>/responder", views.responder),
    path("admin/conversas/<str:cid>/acao", views.acao),
]
