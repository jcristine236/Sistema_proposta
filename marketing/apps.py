from django.apps import AppConfig


class MarketingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "marketing"
    verbose_name = "Marketing"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from marketing import avisos, envio, indicadores, ouvintes, relatorios, tarefas  # noqa: F401  (tarefas, ouvintes, relatórios)
