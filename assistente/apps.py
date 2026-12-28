from django.apps import AppConfig


class AssistenteConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "assistente"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from assistente import ouvintes, tarefas  # noqa: F401 — registram fornecedores e tarefas
