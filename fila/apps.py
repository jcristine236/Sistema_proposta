from django.apps import AppConfig


class FilaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "fila"
    verbose_name = "Fila de tarefas"

    def ready(self):
        from fila import trabalhador  # noqa: F401  (registra a limpeza periódica)
