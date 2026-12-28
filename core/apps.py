from django.apps import AppConfig
from django.db.models.signals import post_migrate


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Portal"

    def ready(self):
        from . import registro
        from .permissoes import configurar_grupos
        from .registro import ItemMenu

        post_migrate.connect(configurar_grupos, dispatch_uid="portal_grupos")  # todos os apps: o último completa as permissões

        registro.secao_menu("inicio", "", 0)
        registro.secao_menu("clientes", "Painel do cliente", 10)
        registro.secao_menu("config", "Configurações", 90)
        registro.item_menu("inicio", ItemMenu("Início", "core:inicio", "bi-house-door", ordem=0))
        registro.item_menu("config", ItemMenu("Avisos por e-mail", "core:notificacoes", "bi-envelope-paper",
                                              ativo_em=("core:notificacoes",), perm="core.gerenciar_portal", ordem=50))
        registro.item_menu("config", ItemMenu("Auditoria", "core:auditoria", "bi-journal-text",
                                              perm="core.gerenciar_portal", ordem=60))
        registro.item_menu("config", ItemMenu("Usuários", "admin:auth_user_changelist", "bi-people",
                                              perm="auth.view_user", ordem=70))
