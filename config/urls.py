from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from core.views import LoginView

admin.site.site_header = "Portal CADDI — Usuários"
admin.site.site_title = "Portal CADDI"
admin.site.index_title = "Usuários e permissões"
admin.site.site_url = "/"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("entrar/", LoginView.as_view(), name="login"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("core.urls")),
    path("", include("cadastros.urls")),
    path("vencimentos/", include("licencas.urls")),
    path("licencas/", include("estoque.urls")),
]

handler403 = "core.views.erro_403"
handler404 = "core.views.erro_404"
handler500 = "core.views.erro_500"
