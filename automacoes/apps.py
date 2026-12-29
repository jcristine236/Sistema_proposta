from django.apps import AppConfig


class AutomacoesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "automacoes"

    def ready(self):
        from nucleo.modulos import registrar_de

        registrar_de(self.name)
        from automacoes import ouvintes, tarefas  # noqa: F401 — registram gatilhos e a varredura
