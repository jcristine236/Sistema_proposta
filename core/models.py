from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class Configuracao(models.Model):
    """Configurações do portal editáveis pela tela (uma linha só)."""
    destinatarios = models.TextField("destinatários dos avisos", blank=True,
                                     help_text="E-mails internos, um por linha ou separados por vírgula. "
                                               "Vazio = usa o NOTIFICAR_PARA do arquivo .env.")
    marcos = models.CharField("dias de aviso", max_length=60, blank=True, default="30,15,7,3,0",
                              help_text="Dias antes do vencimento, separados por vírgula. Depois de vencer, avisa todo dia.")
    cliente_empresa = models.ForeignKey("cadastros.Cliente", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="cliente que representa a CADDI",
                                        help_text="Usado como dono padrão das licenças compradas para estoque.")
    app_url = models.CharField("endereço do portal", max_length=200, blank=True,
                               help_text="Usado nos links dos e-mails, ex.: http://servidor:8000. Vazio = APP_URL do .env.")

    class Meta:
        verbose_name = "configuração"
        permissions = [("gerenciar_portal", "Pode alterar configurações, avisos e ver a auditoria")]

    @classmethod
    def atual(cls) -> "Configuracao":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def lista_destinatarios(self) -> list[str]:
        bruto = self.destinatarios.replace(";", ",").replace("\n", ",")
        lista = [x.strip() for x in bruto.split(",") if x.strip()]
        return lista or list(settings.LICENCAS_NOTIFICAR_PARA)

    def lista_marcos(self) -> list[int]:
        try:
            vals = sorted({int(x) for x in self.marcos.replace(";", ",").split(",") if x.strip()}, reverse=True)
        except ValueError:
            vals = []
        return [v for v in vals if v >= 0] or list(settings.LICENCAS_MARCOS_DIAS)

    def empresa(self):
        """Cliente que representa a CADDI (dono do estoque). Usa o configurado ou o cliente chamado "CADDI"."""
        if self.cliente_empresa_id:
            return self.cliente_empresa
        from django.apps import apps
        return apps.get_model("cadastros", "Cliente").objects.filter(nome__iexact="CADDI").first()

    def url_portal(self) -> str:
        return (self.app_url or settings.LICENCAS_APP_URL).rstrip("/")


class Auditoria(models.Model):
    """Quem fez o quê, quando. Registros nunca são editados nem apagados pelo sistema."""
    data = models.DateTimeField(auto_now_add=True, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    acao = models.CharField("ação", max_length=30)
    content_type = models.ForeignKey(ContentType, null=True, blank=True, on_delete=models.SET_NULL)
    object_id = models.CharField(max_length=40, blank=True)
    objeto = models.CharField(max_length=255)
    cliente = models.ForeignKey("cadastros.Cliente", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="auditoria")
    descricao = models.CharField("descrição", max_length=500, blank=True)
    alteracoes = models.JSONField(default=dict, blank=True)   # {"campo": ["antes", "depois"]}

    class Meta:
        ordering = ["-data", "-id"]
        verbose_name = "registro de auditoria"
        verbose_name_plural = "auditoria"
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return f"{self.data:%d/%m/%Y %H:%M} · {self.acao} · {self.objeto}"


class EnvioAviso(models.Model):
    class Status(models.TextChoices):
        OK = "ok", "Enviado"
        FALHA = "falha", "Falhou"
        NADA = "nada", "Nada a enviar"

    data = models.DateTimeField(auto_now_add=True)
    tipo = models.CharField(max_length=20, default="diario")  # diario, manual, teste
    status = models.CharField(max_length=10, choices=Status.choices)
    quantidade = models.PositiveIntegerField(default=0)
    assunto = models.CharField(max_length=200, blank=True)
    destinatarios = models.CharField(max_length=500, blank=True)
    erro = models.TextField(blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-data"]
        verbose_name = "envio de avisos"
        verbose_name_plural = "envios de avisos"


def caminho_anexo(instance, nome):
    return f"anexos/{instance.content_type.app_label}/{instance.object_id}/{nome}"


class Anexo(models.Model):
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.CharField(max_length=40)
    alvo = GenericForeignKey("content_type", "object_id")
    cliente = models.ForeignKey("cadastros.Cliente", null=True, blank=True, on_delete=models.SET_NULL, related_name="anexos")
    arquivo = models.FileField(upload_to=caminho_anexo, max_length=300)
    nome = models.CharField(max_length=200)
    descricao = models.CharField("descrição", max_length=200, blank=True)
    tamanho = models.PositiveIntegerField(default=0)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    enviado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-enviado_em"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return self.nome

    @property
    def icone(self):
        ext = self.nome.rsplit(".", 1)[-1].lower() if "." in self.nome else ""
        return {"pdf": "bi-file-earmark-pdf", "png": "bi-file-earmark-image", "jpg": "bi-file-earmark-image",
                "jpeg": "bi-file-earmark-image", "xlsx": "bi-file-earmark-spreadsheet", "xls": "bi-file-earmark-spreadsheet",
                "csv": "bi-file-earmark-spreadsheet", "docx": "bi-file-earmark-word", "doc": "bi-file-earmark-word",
                "zip": "bi-file-earmark-zip", "txt": "bi-file-earmark-text"}.get(ext, "bi-file-earmark")
