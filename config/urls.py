from django.urls import include, path

urlpatterns = [
    path("", include("publico.urls")),
    path("", include("painel.urls")),
    path("", include("fila.urls")),
    path("", include("contatos.urls")),
    path("", include("agenda.urls")),
    path("", include("comercial.urls")),
    path("", include("marketing.urls")),
    path("", include("leads.urls")),
    path("", include("conversas.urls")),
    path("", include("assistente.urls")),
    path("", include("automacoes.urls")),
    path("", include("propostas.urls")),
]
