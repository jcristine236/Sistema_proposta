from django.urls import path

from comercial.views import config, negocios, relatorios

urlpatterns = [
    path("admin/comercial", negocios.inicio),
    path("admin/comercial/funis/<str:fid>", negocios.kanban),
    path("admin/comercial/lista", negocios.lista),
    path("admin/comercial/relatorios", relatorios.relatorios),
    path("admin/comercial/negocios/novo", negocios.novo),
    path("admin/comercial/negocios/<str:nid>", negocios.negocio),
    path("admin/comercial/negocios/<str:nid>/mover", negocios.mover),
    path("admin/comercial/negocios/<str:nid>/etapa", negocios.mudar_etapa),
    path("admin/comercial/negocios/<str:nid>/reabrir", negocios.reabrir),
    path("admin/comercial/negocios/<str:nid>/nota", negocios.nota),
    path("admin/comercial/negocios/<str:nid>/item", negocios.item),
    path("admin/comercial/negocios/<str:nid>/item/<str:iid>/excluir", negocios.excluir_item),
    path("admin/comercial/negocios/<str:nid>/anexo", negocios.anexar),
    path("admin/comercial/negocios/<str:nid>/excluir", negocios.excluir),
    path("admin/comercial/negocios/<str:nid>/proposta", negocios.gerar_proposta),
    path("admin/comercial/configurar", config.configurar),
    path("admin/comercial/configurar/funil", config.novo_funil),
    path("admin/comercial/configurar/motivo", config.motivo),
    path("admin/comercial/configurar/funis/<str:fid>", config.salvar_funil),
    path("admin/comercial/configurar/funis/<str:fid>/mover", config.mover_funil),
    path("admin/comercial/configurar/funis/<str:fid>/excluir", config.excluir_funil),
    path("admin/comercial/configurar/funis/<str:fid>/etapa", config.salvar_etapa),
    path("admin/comercial/configurar/funis/<str:fid>/campo", config.campo_funil),
    path("admin/comercial/configurar/funis/<str:fid>/etapas/<str:eid>/mover", config.mover_etapa),
    path("admin/comercial/configurar/funis/<str:fid>/etapas/<str:eid>/excluir", config.excluir_etapa),
]
