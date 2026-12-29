from django.apps import AppConfig


class PropostasConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "propostas"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from propostas import indicadores, ouvintes, relatorios  # noqa: F401
