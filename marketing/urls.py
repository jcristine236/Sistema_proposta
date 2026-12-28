from django.urls import path

from marketing.views import cadencias, campanhas, config, m365, modelos, publico

urlpatterns = [
    # Público (links dentro do e-mail)
    path("e/a/<str:token>.gif", publico.abertura),
    path("e/c/<str:token>/<int:indice>", publico.clique),
    path("e/sair/<str:token>", publico.sair),
    # Painel
    path("admin/marketing/envio", config.envio),
    path("admin/marketing/envio/microsoft365", m365.assistente_view),
    path("admin/marketing/envio/microsoft365/chegada", m365.chegada),
    path("admin/marketing/saude", config.saude),
    path("admin/marketing/saude/caixas/<str:cid>/retomar", config.retomar_caixa),
    path("admin/marketing/assinatura", config.assinatura),
    path("admin/marketing/modelos", modelos.lista),
    path("admin/marketing/modelos/novo", modelos.novo),
    path("admin/marketing/previa", modelos.previa),
    path("admin/marketing/modelos/<str:mid>", modelos.editar),
    path("admin/marketing/modelos/<str:mid>/salvar", modelos.salvar),
    path("admin/marketing/modelos/<str:mid>/testar", modelos.testar),
    path("admin/marketing/modelos/<str:mid>/alternar", modelos.alternar),
    path("admin/marketing/modelos/<str:mid>/excluir", modelos.excluir),
    path("admin/marketing/campanhas", campanhas.lista),
    path("admin/marketing/campanhas/nova", campanhas.nova),
    path("admin/marketing/campanhas/publico", campanhas.contar_publico),
    path("admin/marketing/campanhas/<str:cid>", campanhas.detalhe),
    path("admin/marketing/campanhas/<str:cid>/editar", campanhas.editar),
    path("admin/marketing/campanhas/<str:cid>/cancelar", campanhas.cancelar),
    path("admin/marketing/campanhas/<str:cid>/excluir", campanhas.excluir),
    path("admin/marketing/descadastros", campanhas.descadastros),
    path("admin/marketing/cadencias", cadencias.lista),
    path("admin/marketing/cadencias/nova", cadencias.nova),
    path("admin/marketing/cadencias/<str:cid>", cadencias.detalhe),
    path("admin/marketing/cadencias/<str:cid>/salvar", cadencias.salvar),
    path("admin/marketing/cadencias/<str:cid>/passos", cadencias.passo),
    path("admin/marketing/cadencias/<str:cid>/passos/<str:pid>", cadencias.passo_acao),
    path("admin/marketing/cadencias/<str:cid>/inscrever", cadencias.inscrever),
    path("admin/marketing/cadencias/<str:cid>/inscricoes/<str:iid>", cadencias.inscricao_acao),
    path("admin/marketing/cadencias/<str:cid>/excluir", cadencias.excluir),
]
