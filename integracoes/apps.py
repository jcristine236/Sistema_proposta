from django.apps import AppConfig


class IntegracoesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "integracoes"
    verbose_name = "Integrações"

    def ready(self):
        from integracoes import webhooks  # noqa: F401  (registra a tarefa que processa webhooks)
