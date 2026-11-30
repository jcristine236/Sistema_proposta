from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone


def hoje():
    return timezone.localdate()


class Situacao(models.TextChoices):
    VENCIDA = "vencida", "Vencida"
    CRITICO = "critico", "Até 7 dias"
    ATENCAO = "atencao", "8 a 30 dias"
    OK = "ok", "Em dia"
    SEM_DATA = "sem_data", "Sem data"
    INATIVA = "inativa", "Inativa"


SITUACAO_ICONE = {
    "vencida": "bi-x-octagon-fill",
    "critico": "bi-exclamation-triangle-fill",
    "atencao": "bi-clock-fill",
    "ok": "bi-check-circle-fill",
    "sem_data": "bi-question-circle",
    "inativa": "bi-pause-circle",
}


def filtro_situacao(situacao, ref=None):
    """Q() que seleciona as licenças de uma situação (para usar no ORM)."""
    ref = ref or hoje()
    ativa = Q(ativo=True)
    return {
        "vencida": ativa & Q(vencimento__lt=ref),
        "critico": ativa & Q(vencimento__gte=ref, vencimento__lte=ref + timedelta(days=7)),
        "atencao": ativa & Q(vencimento__gt=ref + timedelta(days=7), vencimento__lte=ref + timedelta(days=30)),
        "ok": ativa & Q(vencimento__gt=ref + timedelta(days=30)),
        "sem_data": ativa & Q(vencimento__isnull=True),
        "inativa": Q(ativo=False),
    }[situacao]


class Periodicidade(models.TextChoices):
    MENSAL = "mensal", "Mensal"
    TRIMESTRAL = "trimestral", "Trimestral"
    SEMESTRAL = "semestral", "Semestral"
    ANUAL = "anual", "Anual"
    BIENAL = "bienal", "Bienal (2 anos)"
    TRIENAL = "trienal", "Trienal (3 anos)"
    VITALICIA = "vitalicia", "Vitalícia / perpétua"


MESES_PERIODICIDADE = {"mensal": 1, "trimestral": 3, "semestral": 6, "anual": 12, "bienal": 24, "trienal": 36}


class Cliente(models.Model):
    nome = models.CharField(max_length=150, unique=True)
    codigo = models.CharField("código", max_length=20, blank=True, help_text="Código interno (ex.: 1813)")
    documento = models.CharField("CNPJ / CPF", max_length=20, blank=True)
    contato = models.CharField("contato principal", max_length=120, blank=True)
    email = models.EmailField("e-mail", blank=True)
    telefone = models.CharField(max_length=30, blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("cliente_detalhe", args=[self.pk])

    @property
    def iniciais(self):
        partes = [p for p in self.nome.replace("(", " ").split() if p[:1].isalnum()]
        return "".join(p[0] for p in partes[:2]).upper() or "?"


class TipoLicenca(models.Model):
    nome = models.CharField(max_length=80, unique=True)
    descricao = models.CharField("descrição", max_length=200, blank=True)
    icone = models.CharField("ícone", max_length=40, default="bi-box",
                             help_text="Nome do ícone Bootstrap Icons, ex.: bi-shield-check")
    cor = models.CharField(max_length=7, default="#257de0", help_text="Cor em hexadecimal, ex.: #257de0")
    periodicidade_padrao = models.CharField("periodicidade padrão", max_length=12,
                                            choices=Periodicidade.choices, default=Periodicidade.ANUAL)
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "tipo de licença"
        verbose_name_plural = "tipos de licença"

    def __str__(self):
        return self.nome


class Licenca(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="licencas")
    tipo = models.ForeignKey(TipoLicenca, on_delete=models.PROTECT, related_name="licencas")
    produto = models.CharField(max_length=150, help_text="Ex.: Office Business Standard, ESET Endpoint")
    fornecedor = models.CharField("fornecedor / distribuidor", max_length=100, blank=True)
    numero_serie = models.CharField("nº de série / chave", max_length=255, blank=True)
    quantidade = models.PositiveIntegerField("quantidade", null=True, blank=True,
                                             help_text="Usuários, dispositivos ou contas")
    periodicidade = models.CharField(max_length=12, choices=Periodicidade.choices, blank=True)
    renovacao_automatica = models.BooleanField("renovação automática", default=False,
                                               help_text="Cobrada direto no cartão do cliente")
    valor = models.DecimalField("valor da renovação (R$)", max_digits=10, decimal_places=2, null=True, blank=True)
    vencimento = models.DateField(null=True, blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True, help_text="Desmarque para parar de controlar (cancelada)")
    origem_clickup_id = models.CharField(max_length=20, blank=True, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["vencimento", "cliente__nome"]
        verbose_name = "licença"

    def __str__(self):
        return f"{self.cliente} — {self.produto}"

    def get_absolute_url(self):
        return reverse("licenca_detalhe", args=[self.pk])

    @property
    def dias(self):
        return (self.vencimento - hoje()).days if self.vencimento else None

    @property
    def situacao(self):
        if not self.ativo:
            return "inativa"
        d = self.dias
        if d is None:
            return "sem_data"
        if d < 0:
            return "vencida"
        if d <= 7:
            return "critico"
        if d <= 30:
            return "atencao"
        return "ok"

    @property
    def situacao_label(self):
        return Situacao(self.situacao).label

    @property
    def situacao_icone(self):
        return SITUACAO_ICONE[self.situacao]

    def sugerir_proximo_vencimento(self):
        from .servicos import somar_meses
        # renovação em dia: conta a partir do vencimento; se já venceu, a partir de hoje
        base = max(self.vencimento, hoje()) if self.vencimento else hoje()
        meses = MESES_PERIODICIDADE.get(self.periodicidade or self.tipo.periodicidade_padrao, 12)
        return somar_meses(base, meses)


class Renovacao(models.Model):
    licenca = models.ForeignKey(Licenca, on_delete=models.CASCADE, related_name="renovacoes")
    vencimento_anterior = models.DateField(null=True, blank=True)
    vencimento_novo = models.DateField()
    valor = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    observacao = models.CharField("observação", max_length=255, blank=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    registrado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado_em"]
        verbose_name = "renovação"
        verbose_name_plural = "renovações"


class Notificacao(models.Model):
    licenca = models.ForeignKey(Licenca, on_delete=models.CASCADE, related_name="notificacoes")
    vencimento = models.DateField()
    marco = models.CharField(max_length=30)  # '30','15','7','3','0' ou 'vencida:AAAA-MM-DD'
    enviado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-enviado_em"]
        verbose_name = "aviso enviado"
        verbose_name_plural = "avisos enviados"
        constraints = [models.UniqueConstraint(fields=["licenca", "vencimento", "marco"], name="aviso_unico")]

    @property
    def descricao(self):
        if self.marco.startswith("vencida"):
            return "Vencida"
        return "No dia" if self.marco == "0" else f"{self.marco} dias antes"
