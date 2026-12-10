from django.urls import include, path

urlpatterns = [
    path("", include("publico.urls")),
    path("", include("painel.urls")),
    path("", include("contatos.urls")),
    path("", include("propostas.urls")),
]
