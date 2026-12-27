"""Fila de tarefas em segundo plano guardada no próprio PostgreSQL (sem Redis).

Um processo `python manage.py trabalhador` (serviço do Windows, como o servidor web) pega as
tarefas vencidas com SELECT ... FOR UPDATE SKIP LOCKED, então dá para rodar mais de um."""

from django.db import models
from django.db.models import Q

from nucleo.models import Empresa, novo_id


class Estado(models.TextChoices):
    PENDENTE = "pendente", "Na fila"
    EXECUTANDO = "executando", "Executando"
    FEITO = "feito", "Concluída"
    FALHOU = "falhou", "Falhou"
    CANCELADO = "cancelado", "Cancelada"


class Trabalho(models.Model):
    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    nome = models.CharField(max_length=80, db_index=True)  # nome registrado com @tarefa
    args = models.JSONField(default=dict, blank=True)
    empresa = models.ForeignKey(Empresa, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    # Evita enfileirar duas vezes a mesma coisa enquanto a primeira não terminou
    chave = models.CharField(max_length=200, null=True, blank=True)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDENTE)
    prioridade = models.SmallIntegerField(default=100)  # menor roda antes
    executar_em = models.DateTimeField()
    tentativas = models.PositiveSmallIntegerField(default=0)
    max_tentativas = models.PositiveSmallIntegerField(default=5)
    erro = models.TextField(blank=True, default="")
    resultado = models.JSONField(null=True, blank=True)
    trabalhador = models.CharField(max_length=80, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)
    iniciado_em = models.DateTimeField(null=True, blank=True)
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]
        indexes = [models.Index(fields=["estado", "executar_em", "prioridade"], name="fila_pronto")]
        constraints = [
            models.UniqueConstraint(fields=["chave"], condition=Q(estado__in=["pendente", "executando"]),
                                    name="fila_chave_ativa_unica"),
        ]

    def __str__(self):
        return f"{self.nome} ({self.estado})"


class Periodica(models.Model):
    """Última vez que cada tarefa periódica (@periodica) foi enfileirada."""

    nome = models.CharField(primary_key=True, max_length=80)
    ultima = models.DateTimeField()
