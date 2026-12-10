from django.apps import AppConfig


class ContatosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "contatos"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
