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
    MESSENGER = "messenger", "Facebook"
    INSTAGRAM = "instagram", "Instagram"
    TELEGRAM = "telegram", "Telegram"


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
    APP_META = "app_meta", "Pelo app da Meta"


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
    """Número de WhatsApp da empresa ligado ao CRM: pelo QR code (Evolution API) ou pela API oficial da Meta.
    Chaves e tokens ficam no cofre."""

    empresa = models.OneToOneField(Empresa, primary_key=True, on_delete=models.CASCADE, related_name="+")
    class Provedor(models.TextChoices):
        QRCODE = "evolution", "WhatsApp pelo QR code"
        OFICIAL = "oficial", "API oficial do WhatsApp (Meta)"

    provedor = models.CharField(max_length=20, choices=Provedor.choices, default=Provedor.QRCODE)
    # QR code: vazio = servidor da plataforma (settings.EVOLUTION_URL); preenchido = servidor próprio
    url = models.CharField(max_length=300, blank=True, default="")
    instancia = models.CharField(max_length=60, blank=True, default="")
    # API oficial: conta (WABA) e número na Meta; o token fica no cofre
    waba_id = models.CharField(max_length=40, blank=True, default="")
    phone_number_id = models.CharField(max_length=40, blank=True, default="", db_index=True)
    nome_verificado = models.CharField(max_length=120, blank=True, default="")
    app_proprio = models.BooleanField(default=False)  # app da Meta do próprio cliente (cadastro manual)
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

    @property
    def oficial(self) -> bool:
        return self.provedor == self.Provedor.OFICIAL


class ContaSocial(models.Model):
    """Página do Facebook (Messenger) e, se tiver, o Instagram profissional ligado a ela. O token da página
    fica no cofre (provedor "meta.pagina.<page_id>")."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    page_id = models.CharField(max_length=40, unique=True)
    page_nome = models.CharField(max_length=200, blank=True, default="")
    ig_id = models.CharField(max_length=40, blank=True, default="", db_index=True)
    ig_usuario = models.CharField(max_length=100, blank=True, default="")
    messenger = models.BooleanField(default=True)  # recebe as mensagens da página
    instagram = models.BooleanField(default=True)  # recebe o Direct do Instagram
    comentarios = models.BooleanField(default=True)  # recebe os comentários das publicações
    criar_leads = models.BooleanField(default=True)
    app_proprio = models.BooleanField(default=False)
    token_webhook = models.CharField(max_length=64, unique=True)
    conectado_em = models.DateTimeField(auto_now_add=True)
    ultimo_evento_em = models.DateTimeField(null=True, blank=True)
    erro = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["page_nome"]

    @property
    def cofre(self) -> str:
        return f"meta.pagina.{self.page_id}"


NOMES_REDES = {
    "facebook": "Facebook", "instagram": "Instagram", "linkedin": "LinkedIn", "youtube": "YouTube",
    "google": "Google", "tiktok": "TikTok", "pinterest": "Pinterest", "x": "X (Twitter)", "threads": "Threads",
    "telegram": "Telegram",
}


class ContaRede(models.Model):
    """Conta ligada de uma rede além da Meta: página do LinkedIn, canal do YouTube, perfil da empresa no Google,
    perfil do TikTok, pasta do Pinterest, perfil do X, perfil do Threads ou bot do Telegram. O acesso fica no
    cofre em `credencial` (várias contas do mesmo login dividem a mesma)."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    rede = models.CharField(max_length=12)
    externo_id = models.CharField(max_length=200)
    nome = models.CharField(max_length=200, blank=True, default="")
    usuario = models.CharField(max_length=120, blank=True, default="")
    credencial = models.CharField(max_length=40)
    extra = models.JSONField(default=dict, blank=True)
    publicar = models.BooleanField(default=True)
    comentarios = models.BooleanField(default=True)
    mensagens = models.BooleanField(default=True)
    criar_leads = models.BooleanField(default=True)
    token_webhook = models.CharField(max_length=64, unique=True)
    conectado_em = models.DateTimeField(auto_now_add=True)
    ultimo_evento_em = models.DateTimeField(null=True, blank=True)
    erro = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["rede", "nome"]
        constraints = [models.UniqueConstraint(fields=["rede", "externo_id"], name="conta_rede_unica")]

    @property
    def rede_nome(self) -> str:
        return NOMES_REDES.get(self.rede, self.rede)


class PublicacaoRede(models.Model):
    """Publicação do Facebook ou do Instagram que recebeu comentários (texto e link para mostrar no CRM)."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    conta = models.ForeignKey(ContaSocial, null=True, on_delete=models.SET_NULL, related_name="publicacoes")
    conta_rede = models.ForeignKey(ContaRede, null=True, blank=True, on_delete=models.SET_NULL, related_name="publicacoes")
    rede = models.CharField(max_length=10)
    externo_id = models.CharField(max_length=300)
    texto = models.CharField(max_length=500, blank=True, default="")
    link = models.CharField(max_length=400, blank=True, default="")
    data = models.DateTimeField(null=True, blank=True)
    completa = models.BooleanField(default=False)  # texto e link já buscados na Meta

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "externo_id"], name="publicacao_unica")]

    @property
    def rede_nome(self) -> str:
        return NOMES_REDES.get(self.rede, self.rede)


class Comentario(models.Model):
    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    publicacao = models.ForeignKey(PublicacaoRede, on_delete=models.CASCADE, related_name="comentarios")
    rede = models.CharField(max_length=10)
    externo_id = models.CharField(max_length=300)
    pai = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="respostas")
    autor_externo = models.CharField(max_length=80, blank=True, default="")
    autor_nome = models.CharField(max_length=200, blank=True, default="")
    texto = models.TextField(blank=True, default="")
    nota = models.PositiveSmallIntegerField(null=True, blank=True)  # estrelas da avaliação no Google
    data = models.DateTimeField()
    nosso = models.BooleanField(default=False)  # escrito pela página/perfil da empresa
    autor = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    oculto = models.BooleanField(default=False)
    apagado = models.BooleanField(default=False)
    respondido = models.BooleanField(default=False)  # a empresa já respondeu (em público ou no privado)
    resolvido = models.BooleanField(default=False)  # tirado da fila sem resposta
    privada_em = models.DateTimeField(null=True, blank=True)
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["data"]
        constraints = [models.UniqueConstraint(fields=["empresa", "externo_id"], name="comentario_unico")]
        indexes = [models.Index(fields=["empresa", "respondido", "resolvido"])]

    @property
    def estrelas(self) -> str:
        return "★" * (self.nota or 0) + "☆" * (5 - (self.nota or 0)) if self.nota else ""

    @property
    def pendente(self) -> bool:
        return not (self.nosso or self.respondido or self.resolvido or self.apagado or self.pai_id)
