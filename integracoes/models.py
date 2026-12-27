"""Credenciais de serviços externos (cofre) e webhooks recebidos."""

from django.db import models

from nucleo.models import Empresa, Usuario, novo_id


class Credencial(models.Model):
    """Senha/token de um serviço externo, criptografado (ver integracoes/cofre.py).

    Uma por empresa e provedor (ex.: "smtp", "meta", "gmail:ana@empresa.com")."""

    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="credenciais")
    provedor = models.CharField(max_length=80)
    conta = models.CharField(max_length=200, blank=True, default="")  # o que mostrar na tela (e-mail, nome da página)
    cifrado = models.TextField()
    expira_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "provedor"], name="credencial_unica")]

    def __str__(self):
        return f"{self.provedor} · {self.conta}"


class Webhook(models.Model):
    """Aviso recebido de um serviço externo. Guardado antes de processar (nada se perde se der erro)."""

    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    provedor = models.CharField(max_length=40, db_index=True)
    empresa = models.ForeignKey(Empresa, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    corpo = models.TextField()
    cabecalhos = models.JSONField(default=dict)
    recebido_em = models.DateTimeField(auto_now_add=True, db_index=True)
    processado_em = models.DateTimeField(null=True, blank=True)
    erro = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-recebido_em"]
