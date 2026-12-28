from django.urls import path

from contatos.views import config, consulta, telas

urlpatterns = [
    path("admin/contatos", telas.lista),
    path("admin/contatos/duplicados", telas.duplicados),
    path("admin/contatos/segmentos", telas.segmentos),
    path("admin/contatos/mesclar", telas.mesclar),
    path("admin/contatos/configurar", config.configurar),
    path("admin/contatos/configurar/campo", config.salvar_campo),
    path("admin/contatos/configurar/campo/<str:cid>/alternar", config.alternar_campo),
    path("admin/contatos/configurar/campo/<str:cid>/mover", config.mover_campo),
    path("admin/contatos/configurar/etiqueta", config.salvar_etiqueta),
    path("admin/contatos/configurar/etiqueta/<str:eid>/excluir", config.excluir_etiqueta),
    path("admin/contatos/consulta/cnpj", consulta.cnpj),
    path("admin/contatos/consulta/cep", consulta.cep),
    path("admin/contatos/anexos/<str:aid>", telas.baixar_anexo),
    path("admin/contatos/anexos/<str:aid>/excluir", telas.excluir_anexo),
    path("admin/contatos/notas/<str:aid>/excluir", telas.excluir_nota),
    path("admin/contatos/<str:tipo>/<str:rid>", telas.perfil),
    path("admin/contatos/<str:tipo>/<str:rid>/nota", telas.nota),
    path("admin/contatos/<str:tipo>/<str:rid>/anexo", telas.anexar),
    path("admin/contatos/<str:tipo>/<str:rid>/excluir", telas.excluir),
    path("admin/contatos/<str:tipo>/<str:rid>/restaurar", telas.restaurar),
    path("admin/contatos/<str:tipo>/<str:rid>/apagar", telas.apagar),
    path("admin/contatos/<str:tipo>/<str:rid>/exportar", telas.exportar),
]
