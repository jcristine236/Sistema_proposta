from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

admin.site.site_header = "Licenças CADDI — Usuários"
admin.site.site_title = "Licenças CADDI"
admin.site.index_title = "Usuários e permissões"
admin.site.site_url = "/"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("entrar/", auth_views.LoginView.as_view(template_name="licencas/login.html"), name="login"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path("caddi/", include("estoque.urls")),
    path("", include("licencas.urls")),
]
