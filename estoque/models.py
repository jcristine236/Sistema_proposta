"""Módulo Licenças: chaves de cada cliente (a CADDI também é cliente), dispositivos e histórico de ativações."""
from django.conf import settings
from django.db import models
from django.db.models import Count, Q
from django.urls import reverse

from cadastros.models import Categoria, Cliente
from core.datas import hoje


class Modalidade(models.TextChoices):
    PERPETUA = "perpetua", "Perpétua"
    ANUAL = "anual", "Anual"
    MENSAL = "mensal", "Mensal"
    BIENAL = "bienal", "Bienal (2 anos)"
    TRIENAL = "trienal", "Trienal (3 anos)"


class Produto(models.Model):
    nome = models.CharField(max_length=120, unique=True, help_text="Ex.: Office 2021 Pro Plus, Windows 11 Pro")
    tipo = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name="produtos", verbose_name="categoria",
                             help_text="Usada para ícone, cor e agrupamento")
    fabricante = models.CharField(max_length=80, blank=True)
    modalidade_padrao = models.CharField("modalidade padrão", max_length=10, choices=Modalidade.choices,
                                         default=Modalidade.PERPETUA)
    estoque_minimo = models.PositiveSmallIntegerField("estoque mínimo", default=0,
                                                      help_text="Avisa no painel quando houver menos chaves disponíveis que isso")
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("estoque:chaves") + f"?produto={self.pk}"


class ChaveQuerySet(models.QuerySet):
    def com_uso(self):
        return self.annotate(em_uso=Count("ativacoes", filter=Q(ativacoes__desativada_em__isnull=True)))

    def situacao(self, s):
        ref = hoje()
        qs = self.com_uso()
        nao_venceu = Q(modalidade=Modalidade.PERPETUA) | Q(vencimento__isnull=True) | Q(vencimento__gte=ref)
        return {
            "invalida": qs.filter(invalida=True),
            "vencida": qs.filter(invalida=False).exclude(nao_venceu),
            "em_uso": qs.filter(nao_venceu, invalida=False, em_uso__gte=models.F("ativacoes_max")),
            "disponivel": qs.filter(nao_venceu, invalida=False, em_uso__lt=models.F("ativacoes_max")),
        }[s]


class Chave(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="chaves", verbose_name="cliente (dono)",
                                help_text="Quem é dono da licença. Licenças compradas para estoque ficam no cliente CADDI.")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name="chaves")
    chave = models.CharField("nº de série / chave", max_length=255, blank=True,
                             help_text="Deixe em branco para assinaturas sem chave (vinculadas a conta)")
    modalidade = models.CharField(max_length=10, choices=Modalidade.choices, default=Modalidade.PERPETUA)
    ativacoes_max = models.PositiveSmallIntegerField("ativações permitidas", default=1,
                                                     help_text="Quantos dispositivos a mesma chave pode ativar")
    conta = models.CharField("conta / e-mail vinculado", max_length=150, blank=True)
    data_compra = models.DateField("data da compra", null=True, blank=True)
    vencimento = models.DateField(null=True, blank=True, help_text="Somente para licenças não perpétuas")
    fornecedor = models.CharField(max_length=100, blank=True)
    nota_fiscal = models.CharField("nota fiscal / pedido", max_length=60, blank=True)
    valor = models.DecimalField("valor (R$)", max_digits=10, decimal_places=2, null=True, blank=True)
    avisar = models.BooleanField("enviar avisos de vencimento", default=True,
                                 help_text="Só vale para assinaturas. Desmarque se renova sozinha.")
    observacoes = models.TextField("observações", blank=True)
    invalida = models.BooleanField("inutilizada", default=False)
    invalida_em = models.DateField("inutilizada em", null=True, blank=True)
    motivo_invalida = models.CharField("motivo", max_length=200, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    objects = ChaveQuerySet.as_manager()

    class Meta:
        ordering = ["produto__nome", "-data_compra", "id"]
        verbose_name = "licença"
        verbose_name_plural = "licenças"
        constraints = [models.UniqueConstraint(fields=["chave"], condition=~Q(chave=""), name="chave_unica")]

    def __str__(self):
        return f"{self.produto} · {self.chave_curta} ({self.cliente})"

    def get_absolute_url(self):
        return reverse("estoque:chave", args=[self.pk])

    @property
    def chave_curta(self):
        if not self.chave:
            return f"#{self.pk} (sem chave)"
        return self.chave if len(self.chave) <= 20 else f"{self.chave[:11]}…{self.chave[-5:]}"

    @property
    def uso_atual(self):
        v = getattr(self, "em_uso", None)
        return v if v is not None else self.ativacoes.filter(desativada_em__isnull=True).count()

    @property
    def vencida(self):
        return self.modalidade != Modalidade.PERPETUA and self.vencimento is not None and self.vencimento < hoje()

    @property
    def dias_vencimento(self):
        if self.modalidade == Modalidade.PERPETUA or not self.vencimento:
            return None
        return (self.vencimento - hoje()).days

    @property
    def situacao(self):
        if self.invalida:
            return "invalida"
        if self.vencida:
            return "vencida"
        if self.uso_atual >= self.ativacoes_max:
            return "em_uso"
        return "disponivel"

    SITUACOES = {
        "disponivel": ("Disponível", "bi-box-seam"),
        "em_uso": ("Em uso", "bi-pc-display"),
        "vencida": ("Vencida", "bi-calendar-x"),
        "invalida": ("Inutilizada", "bi-slash-circle"),
    }

    @property
    def situacao_label(self):
        return self.SITUACOES[self.situacao][0]

    @property
    def situacao_icone(self):
        return self.SITUACOES[self.situacao][1]

    @property
    def situacao_rotulo(self):
        rot = self.situacao_label
        if self.ativacoes_max > 1 and not self.invalida:
            rot = f"{rot} · {self.uso_atual}/{self.ativacoes_max}"
        return rot

    @property
    def vagas(self):
        return max(self.ativacoes_max - self.uso_atual, 0)

    @property
    def pode_ativar(self):
        return self.situacao == "disponivel"


class Dispositivo(models.Model):
    class Tipo(models.TextChoices):
        DESKTOP = "desktop", "Desktop"
        NOTEBOOK = "notebook", "Notebook"
        SERVIDOR = "servidor", "Servidor"
        VM = "vm", "Máquina virtual"
        CELULAR = "celular", "Celular / tablet"
        OUTRO = "outro", "Outro"

    ICONES = {"desktop": "bi-pc-display", "notebook": "bi-laptop", "servidor": "bi-hdd-rack",
              "vm": "bi-boxes", "celular": "bi-phone", "outro": "bi-cpu"}

    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="dispositivos")
    nome = models.CharField("nome / hostname", max_length=100, help_text="Ex.: FINANCEIRO-01, NOTE-JOAO")
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.DESKTOP)
    usuario = models.CharField("usuário / responsável", max_length=100, blank=True)
    patrimonio = models.CharField("patrimônio", max_length=40, blank=True)
    serial_equipamento = models.CharField("nº de série do equipamento", max_length=80, blank=True)
    sistema_operacional = models.CharField("sistema operacional", max_length=60, blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True, help_text="Desmarque se o equipamento foi descartado/devolvido")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["cliente__nome", "nome"]
        constraints = [models.UniqueConstraint(fields=["cliente", "nome"], name="dispositivo_unico_por_cliente")]

    def __str__(self):
        return f"{self.nome} ({self.cliente})"

    def get_absolute_url(self):
        return reverse("estoque:dispositivo", args=[self.pk])

    @property
    def icone(self):
        return self.ICONES.get(self.tipo, "bi-cpu")


class Ativacao(models.Model):
    class Motivo(models.TextChoices):
        ERRO_LICENCA = "erro_licenca", "Erro de licença (trocada por outra)"
        TROCA_EQUIPAMENTO = "troca_equipamento", "Troca / descarte do equipamento"
        FORMATACAO = "formatacao", "Formatação / reinstalação"
        UPGRADE = "upgrade", "Upgrade de versão"
        CANCELAMENTO = "cancelamento", "Cancelado pelo cliente"
        VENCIMENTO = "vencimento", "Licença venceu"
        OUTRO = "outro", "Outro"

    chave = models.ForeignKey(Chave, on_delete=models.PROTECT, related_name="ativacoes")
    dispositivo = models.ForeignKey(Dispositivo, on_delete=models.PROTECT, related_name="ativacoes")
    ativada_em = models.DateField("ativada em", default=hoje)
    ativada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    observacao = models.CharField("observação", max_length=255, blank=True)
    desativada_em = models.DateField("desativada em", null=True, blank=True)
    desativada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+")
    motivo = models.CharField("motivo da desativação", max_length=20, choices=Motivo.choices, blank=True)
    observacao_desativacao = models.CharField("observação da desativação", max_length=255, blank=True)
    substituida_por = models.OneToOneField("self", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="substituiu")
    registrado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-ativada_em", "-id"]
        verbose_name = "ativação"
        verbose_name_plural = "ativações"

    def __str__(self):
        return f"{self.chave} → {self.dispositivo}"

    @property
    def ativa(self):
        return self.desativada_em is None

    @property
    def situacao(self):
        if self.ativa:
            return "ativa"
        return "substituida" if self.substituida_por_id else "desativada"

    @property
    def situacao_label(self):
        return {"ativa": "Ativa", "substituida": "Substituída", "desativada": "Desativada"}[self.situacao]

    @property
    def situacao_icone(self):
        return {"ativa": "bi-check-circle-fill", "substituida": "bi-arrow-left-right", "desativada": "bi-dash-circle"}[self.situacao]


class Transferencia(models.Model):
    """Mudança de dono de uma chave (ex.: estoque da CADDI → cliente que comprou)."""
    chave = models.ForeignKey(Chave, on_delete=models.PROTECT, related_name="transferencias")
    de = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="+", verbose_name="de")
    para = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="+", verbose_name="para")
    data = models.DateField(default=hoje)
    observacao = models.CharField("observação", max_length=255, blank=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+")
    registrado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-data", "-id"]
        verbose_name = "transferência"


class Notificacao(models.Model):
    """Avisos de vencimento já enviados para chaves CADDI (não perpétuas)."""
    chave = models.ForeignKey(Chave, on_delete=models.CASCADE, related_name="notificacoes")
    vencimento = models.DateField()
    marco = models.CharField(max_length=30)
    enviado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["chave", "vencimento", "marco"], name="aviso_chave_unico")]
