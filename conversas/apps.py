from django.apps import AppConfig


class ConversasConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "conversas"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from conversas import indicadores, ouvintes, tarefas  # noqa: F401 — registram painel, ouvintes e tarefas
