"""Assistente de IA: configuração por empresa, sugestões geradas e consumo do mês."""

from django.db import models

from contatos.models import Contato, Pessoa
from conversas.models import Conversa
from nucleo.ids import novo_id
from nucleo.models import Empresa, Usuario


class ConfigIA(models.Model):
    empresa = models.OneToOneField(Empresa, on_delete=models.CASCADE, primary_key=True, related_name="+")
    ativo = models.BooleanField(default=True)
    # Lead sem responder há quantos dias para a IA sugerir a retomada
    dias_sem_resposta = models.PositiveSmallIntegerField(default=3)
    # Quando o lead escreve e ninguém responde, já deixa uma resposta pronta
    sugerir_respostas = models.BooleanField(default=True)
    tom = models.CharField(max_length=200, blank=True,
                           default="Consultivo, próximo e direto, sem formalidade excessiva")
    sobre = models.TextField(blank=True, default="")  # o que a empresa vende, diferenciais, regras
    hora_inicio = models.PositiveSmallIntegerField(default=8)
    hora_fim = models.PositiveSmallIntegerField(default=18)
    limite_mes = models.PositiveIntegerField(default=300)  # sugestões por mês
    atualizado_em = models.DateTimeField(auto_now=True)


class Tipo(models.TextChoices):
    RESPOSTA = "resposta", "Resposta"
    RETOMADA = "retomada", "Retomada"


class Situacao(models.TextChoices):
    PENDENTE = "pendente", "Pendente"
    USADA = "usada", "Usada"
    AGENDADA = "agendada", "Lembrete criado"
    DESCARTADA = "descartada", "Descartada"
    VENCIDA = "vencida", "Substituída"


class Sugestao(models.Model):
    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    conversa = models.ForeignKey(Conversa, on_delete=models.CASCADE, related_name="+")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    responsavel = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pedido_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    situacao = models.CharField(max_length=12, choices=Situacao.choices, default=Situacao.PENDENTE)
    leitura = models.TextField(blank=True, default="")  # como a IA leu o momento do lead
    temperatura = models.CharField(max_length=8, blank=True, default="")  # quente / morno / frio
    proximo_passo = models.CharField(max_length=300, blank=True, default="")
    opcoes = models.JSONField(default=list)  # [{"titulo", "texto"}]
    canal = models.CharField(max_length=12, blank=True, default="")
    enviar_em = models.DateTimeField(null=True, blank=True)
    motivo_horario = models.CharField(max_length=300, blank=True, default="")
    dias_sem_resposta = models.PositiveSmallIntegerField(default=0)
    # Data da última mensagem que a IA leu: não gera de novo para a mesma situação
    base_em = models.DateTimeField(null=True, blank=True)
    tarefa_id = models.CharField(max_length=32, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["enviar_em", "-criado_em"]
        indexes = [models.Index(fields=["empresa", "situacao", "responsavel"]),
                   models.Index(fields=["empresa", "conversa", "tipo"])]

    @property
    def temperatura_nome(self):
        return {"quente": "Quente", "morno": "Morno", "frio": "Frio"}.get(self.temperatura, "")


class UsoIA(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    mes = models.CharField(max_length=7)  # 2026-12
    sugestoes = models.PositiveIntegerField(default=0)
    tokens_entrada = models.PositiveBigIntegerField(default=0)
    tokens_saida = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "mes"], name="uso_ia_mes")]
