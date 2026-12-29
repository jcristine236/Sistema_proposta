"""Automações: regras "quando (gatilho) + se (condições) → faça (ações)" e o histórico de cada execução."""

from django.db import models

from nucleo.ids import novo_id
from nucleo.models import Empresa, Usuario


def _pk():
    return models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)


class Regra(models.Model):
    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="regras_automacao")
    nome = models.CharField(max_length=120)
    ativa = models.BooleanField(default=True)
    gatilho = models.CharField(max_length=40)  # chave de automacoes.catalogo.GATILHOS
    # Parâmetros do gatilho e condições: {"dias", "funil_id", "etapa_id", "valor_min", "so_nao_abertas"}
    params = models.JSONField(default=dict, blank=True)
    acoes = models.JSONField(default=list, blank=True)  # [{"tipo": ..., ...}] (automacoes.catalogo.ACOES)
    # Quem recebe as tarefas quando o registro não tem responsável
    responsavel_padrao = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    execucoes = models.PositiveIntegerField(default=0)
    ultima_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-ativa", "nome"]
        indexes = [models.Index(fields=["empresa", "gatilho", "ativa"])]

    def __str__(self):
        return self.nome


class Execucao(models.Model):
    """Uma vez que a regra rodou. `chave` impede rodar duas vezes para o mesmo caso (ex.: a mesma parada)."""

    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    regra = models.ForeignKey(Regra, on_delete=models.CASCADE, related_name="historico")
    chave = models.CharField(max_length=120)
    ok = models.BooleanField(default=True)
    resumo = models.CharField(max_length=300, blank=True, default="")
    titulo = models.CharField(max_length=200, blank=True, default="")  # do registro (negócio, proposta...)
    link = models.CharField(max_length=200, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]
        constraints = [models.UniqueConstraint(fields=["regra", "chave"], name="execucao_unica")]
        indexes = [models.Index(fields=["empresa", "criado_em"])]


class Ajustes(models.Model):
    """Regras fixas de proteção da empresa."""

    empresa = models.OneToOneField(Empresa, primary_key=True, on_delete=models.CASCADE, related_name="ajustes_automacao")
    # Quem já é cliente não entra em cadência de prospecção (e só cliente entra nas de clientes)
    proteger_clientes = models.BooleanField(default=True)
    # Etiquetas que também marcam o contato como cliente (além de negócio ganho ou proposta aceita)
    etiquetas_cliente = models.JSONField(default=list, blank=True)
    atualizado_em = models.DateTimeField(auto_now=True)
