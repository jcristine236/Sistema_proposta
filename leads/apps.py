from django.apps import AppConfig


class LeadsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "leads"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from leads import indicadores, relatorios, tarefas  # noqa: F401 — registram painel, relatórios e tarefas
