"""Conversas: cada conversa reúne as mensagens trocadas com um contato num canal (hoje, e-mail)."""

from django.db import models

from contatos.models import Contato, Pessoa
from nucleo.ids import novo_id
from nucleo.models import Empresa, Usuario


def _id():
    return models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)


class Canal(models.TextChoices):
    EMAIL = "email", "E-mail"
    WHATSAPP = "whatsapp", "WhatsApp"


class Conversa(models.Model):
    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    canal = models.CharField(max_length=12, choices=Canal.choices, default=Canal.EMAIL)
    # Caixa do nosso lado (e-mail do vendedor ou da empresa) e chave da conversa nela
    # (conversationId do Microsoft 365, ou o Message-ID da primeira mensagem)
    caixa = models.CharField(max_length=160)
    chave = models.CharField(max_length=300)
    assunto = models.CharField(max_length=250, blank=True, default="")
    email = models.CharField(max_length=160, blank=True, default="")  # endereço do contato
    nome = models.CharField(max_length=200, blank=True, default="")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    responsavel = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    previa = models.CharField(max_length=200, blank=True, default="")
    ultima_em = models.DateTimeField(null=True, blank=True)
    ultima_direcao = models.CharField(max_length=8, blank=True, default="")
    nao_lida = models.BooleanField(default=False)
    arquivada = models.BooleanField(default=False)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-ultima_em"]
        indexes = [models.Index(fields=["empresa", "ultima_em"]), models.Index(fields=["empresa", "responsavel"])]
        constraints = [models.UniqueConstraint(fields=["empresa", "canal", "caixa", "chave"], name="conversa_unica")]


class Direcao(models.TextChoices):
    ENTRADA = "entrada", "Recebida"
    SAIDA = "saida", "Enviada"


class Origem(models.TextChoices):
    CRM = "crm", "Enviado pelo CRM"
    OUTLOOK = "outlook", "Enviado pelo Outlook"
    CADENCIA = "cadencia", "Cadência"
    CAMPANHA = "campanha", "Campanha"
    RECEBIDA = "recebida", "Recebida"
    WHATSAPP_WEB = "wa_web", "Pelo WhatsApp Web"
    CELULAR = "celular", "Pelo celular"


class Mensagem(models.Model):
    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    conversa = models.ForeignKey(Conversa, on_delete=models.CASCADE, related_name="mensagens")
    direcao = models.CharField(max_length=8, choices=Direcao.choices)
    origem = models.CharField(max_length=10, choices=Origem.choices)
    de = models.CharField(max_length=200, blank=True, default="")
    para = models.CharField(max_length=600, blank=True, default="")
    assunto = models.CharField(max_length=250, blank=True, default="")
    texto = models.TextField(blank=True, default="")  # só texto: nada de HTML vindo de fora
    data = models.DateTimeField()
    # Identidade na origem: evita guardar duas vezes e permite responder na mesma conversa
    chave = models.CharField(max_length=300)
    message_id = models.CharField(max_length=300, blank=True, default="", db_index=True)
    graph_id = models.CharField(max_length=300, blank=True, default="")
    anexos = models.BooleanField(default=False)
    # Ex.: "1 arquivo acima de 25 MB ficou só no Outlook"; "baixando" enquanto a fila traz os arquivos
    anexos_obs = models.CharField(max_length=200, blank=True, default="")
    # WhatsApp: enviada, entregue, lida ou falhou
    situacao = models.CharField(max_length=10, blank=True, default="")
    envio = models.ForeignKey("marketing.Envio", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    autor = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["data"]
        constraints = [models.UniqueConstraint(fields=["empresa", "chave"], name="mensagem_unica")]


class Arquivo(models.Model):
    """Anexo de uma mensagem, guardado na pasta privada (UPLOAD_DIR/conversas)."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    mensagem = models.ForeignKey(Mensagem, on_delete=models.CASCADE, related_name="arquivos")
    arquivo = models.CharField(max_length=64, unique=True)
    nome = models.CharField(max_length=200)
    mime = models.CharField(max_length=100)
    tamanho = models.IntegerField()
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["criado_em"]


class ConfigWhatsapp(models.Model):
    """Número de WhatsApp da empresa ligado ao CRM (Evolution API). A chave da API fica no cofre."""

    empresa = models.OneToOneField(Empresa, primary_key=True, on_delete=models.CASCADE, related_name="+")
    provedor = models.CharField(max_length=20, default="evolution")
    url = models.CharField(max_length=300)
    instancia = models.CharField(max_length=60)
    token_webhook = models.CharField(max_length=64, unique=True)
    estado = models.CharField(max_length=20, blank=True, default="")  # open | close | connecting
    numero = models.CharField(max_length=20, blank=True, default="")
    conectado_em = models.DateTimeField(null=True, blank=True)
    ultimo_evento_em = models.DateTimeField(null=True, blank=True)
    criar_leads = models.BooleanField(default=True)  # número desconhecido vira lead
    atualizado_em = models.DateTimeField(auto_now=True)

    @property
    def conectado(self) -> bool:
        return self.estado == "open"
