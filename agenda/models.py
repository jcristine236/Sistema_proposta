"""Tarefas e compromissos: ligados a uma pessoa/empresa cliente e, opcionalmente, a um registro
de módulo (ex.: negócio do Comercial, pelo id solto)."""

from django.db import models

from contatos.models import Contato, Pessoa
from nucleo.ids import novo_id
from nucleo.models import Empresa, Usuario


def _pk():
    return models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)


class TipoTarefa(models.TextChoices):
    LIGAR = "ligar", "Ligar"
    WHATSAPP = "whatsapp", "WhatsApp"
    EMAIL = "email", "E-mail"
    VISITA = "visita", "Visita"
    PROPOSTA = "proposta", "Proposta"
    OUTRO = "outro", "Outro"


class Vinculo(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    modulo = models.CharField(max_length=30, null=True, blank=True)
    registro_id = models.CharField(max_length=32, null=True, blank=True, db_index=True)
    responsavel = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="+")
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Tarefa(Vinculo):
    id = _pk()
    titulo = models.CharField(max_length=200)
    tipo = models.CharField(max_length=20, choices=TipoTarefa.choices, default=TipoTarefa.LIGAR)
    prazo = models.DateTimeField()
    # Tarefa com hora marcada; sem hora vale o dia inteiro
    dia_todo = models.BooleanField(default=False)
    notas = models.TextField(blank=True, default="")
    concluida_em = models.DateTimeField(null=True, blank=True)
    resultado = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["prazo"]
        indexes = [models.Index(fields=["empresa", "responsavel", "concluida_em", "prazo"])]

    def __str__(self):
        return self.titulo


class TipoCompromisso(models.TextChoices):
    REUNIAO = "reuniao", "Reunião presencial"
    ONLINE = "online", "Reunião online"
    LIGACAO = "ligacao", "Ligação"


class Compromisso(Vinculo):
    id = _pk()
    titulo = models.CharField(max_length=200)
    tipo = models.CharField(max_length=20, choices=TipoCompromisso.choices, default=TipoCompromisso.REUNIAO)
    inicio = models.DateTimeField()
    duracao_min = models.PositiveIntegerField(default=60)
    local = models.CharField(max_length=200, blank=True, default="")
    link = models.CharField(max_length=300, blank=True, default="")
    participantes = models.ManyToManyField(Usuario, blank=True, related_name="compromissos")
    notas = models.TextField(blank=True, default="")
    cancelado = models.BooleanField(default=False)
    # Id do evento no Outlook do responsável (Microsoft 365), quando foi enviado para lá
    externo_id = models.CharField(max_length=250, blank=True, default="")

    class Meta:
        ordering = ["inicio"]
        indexes = [models.Index(fields=["empresa", "responsavel", "inicio"])]

    def __str__(self):
        return self.titulo


class Calendario(models.Model):
    """Ligação do calendário do usuário (Google, Outlook/Microsoft 365, Apple, outro).

    - Saída: o endereço secreto `token` (/cal/<token>.ics) leva os compromissos e tarefas do CRM para o calendário.
    - Entrada: o endereço iCal secreto do calendário dele (guardado no cofre) traz os horários ocupados para o CRM.
    - Microsoft 365 com a integração da empresa: compromissos novos vão direto para o Outlook dele.
    """

    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="+")
    provedor = models.CharField(max_length=20, default="google")  # google | microsoft | apple | outro
    token = models.CharField(max_length=64, unique=True)
    importar = models.BooleanField(default=False)
    enviar_m365 = models.BooleanField(default=False)
    ultima_leitura_em = models.DateTimeField(null=True, blank=True)
    eventos_lidos = models.PositiveIntegerField(default=0)
    erro = models.CharField(max_length=300, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "usuario"], name="calendario_unico")]

    @property
    def chave_cofre(self) -> str:
        return f"calendario-ics:{self.id}"


class EventoExterno(models.Model):
    """Horário ocupado lido do calendário do usuário (só para ver no Meu dia; não vira compromisso)."""

    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="+")
    calendario = models.ForeignKey(Calendario, on_delete=models.CASCADE, related_name="eventos")
    uid = models.CharField(max_length=250)
    titulo = models.CharField(max_length=200)
    inicio = models.DateTimeField()
    fim = models.DateTimeField()
    dia_todo = models.BooleanField(default=False)

    class Meta:
        ordering = ["inicio"]
        indexes = [models.Index(fields=["empresa", "usuario", "inicio"])]
