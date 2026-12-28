from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("buscar/", views.buscar, name="buscar"),
    path("configuracoes/auditoria/", views.auditoria, name="auditoria"),
    path("configuracoes/avisos/", views.notificacoes, name="notificacoes"),
    path("configuracoes/avisos/previa/", views.notificacoes_previa, name="notificacoes_previa"),
    path("configuracoes/avisos/<str:acao>/", views.notificacoes_acao, name="notificacoes_acao"),
    path("anexos/<int:ct_id>/<str:obj_id>/enviar/", views.anexo_enviar, name="anexo_enviar"),
    path("anexos/<int:pk>/", views.anexo_baixar, name="anexo_baixar"),
    path("anexos/<int:pk>/excluir/", views.anexo_excluir, name="anexo_excluir"),
]
