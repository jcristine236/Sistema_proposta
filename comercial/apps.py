from django.apps import AppConfig


class ComercialConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "comercial"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from comercial import indicadores, ouvintes  # noqa: F401  (registra ouvintes e indicadores)
