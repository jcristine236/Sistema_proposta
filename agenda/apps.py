from django.apps import AppConfig


class AgendaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "agenda"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from agenda import ouvintes, relatorios, tarefas  # noqa: F401 — registram ouvintes, painéis, relatórios e trabalhos
