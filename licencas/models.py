"""Módulo Vencimentos: assinaturas, domínios, hospedagens e outros itens com data de renovação."""
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse

from cadastros.models import MESES_PERIODICIDADE, Categoria, Cliente, Periodicidade
from core.datas import hoje, somar_meses


class Situacao(models.TextChoices):
    VENCIDA = "vencida", "Vencido"
    CRITICO = "critico", "Até 7 dias"
    ATENCAO = "atencao", "8 a 30 dias"
    OK = "ok", "Em dia"
    SEM_DATA = "sem_data", "Sem data"
    INATIVA = "inativa", "Inativo"


SITUACAO_ICONE = {
    "vencida": "bi-x-octagon-fill",
    "critico": "bi-exclamation-triangle-fill",
    "atencao": "bi-clock-fill",
    "ok": "bi-check-circle-fill",
    "sem_data": "bi-question-circle",
    "inativa": "bi-pause-circle",
}


def filtro_situacao(situacao, ref=None):
    """Q() que seleciona os vencimentos de uma situação (para usar no ORM)."""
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


class Consulta(models.TextChoices):
    NENHUMA = "", "Nenhuma (manual)"
    DOMINIO = "dominio", "Domínio — data de expiração (RDAP / WHOIS)"
    SSL = "ssl", "Certificado SSL de um site — validade"


class Licenca(models.Model):
    """Um item com vencimento de um cliente (nome interno mantido da versão 1)."""
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="licencas")
    tipo = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name="licencas", verbose_name="categoria")
    produto = models.CharField("item / produto", max_length=150,
                               help_text="Ex.: Office Business Standard, domínio empresa.com.br, hospedagem")
    fornecedor = models.CharField("fornecedor / distribuidor", max_length=100, blank=True)
    numero_serie = models.CharField("nº de série / chave / conta", max_length=255, blank=True)
    quantidade = models.PositiveIntegerField("quantidade", null=True, blank=True,
                                             help_text="Usuários, dispositivos ou contas")
    periodicidade = models.CharField(max_length=12, choices=Periodicidade.choices, blank=True)
    renovacao_automatica = models.BooleanField("renovação automática", default=False,
                                               help_text="Cobrada direto no cartão do cliente")
    avisar = models.BooleanField("enviar avisos por e-mail", default=True,
                                 help_text="Desmarque para itens que renovam sozinhos e não precisam de ação")
    valor = models.DecimalField("valor da renovação (R$)", max_digits=10, decimal_places=2, null=True, blank=True)
    vencimento = models.DateField(null=True, blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True, help_text="Desmarque para parar de controlar (cancelado)")
    # consulta automática do vencimento (domínio via RDAP, certificado SSL de site…)
    consulta_tipo = models.CharField("consulta automática", max_length=10, choices=Consulta.choices, blank=True,
                                     help_text="O portal busca a data sozinho todo dia e dá baixa quando detectar a renovação.")
    consulta_alvo = models.CharField("domínio / endereço", max_length=255, blank=True,
                                     help_text="Ex.: empresa.com.br (domínio) ou www.empresa.com.br (site com SSL)")
    consulta_em = models.DateTimeField("última consulta", null=True, blank=True, editable=False)
    consulta_ok = models.BooleanField(null=True, editable=False)
    consulta_vencimento = models.DateField("vencimento encontrado", null=True, blank=True, editable=False)
    consulta_detalhe = models.JSONField(default=dict, blank=True, editable=False)
    origem_clickup_id = models.CharField(max_length=20, blank=True, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["vencimento", "cliente__nome"]
        verbose_name = "vencimento"
        verbose_name_plural = "vencimentos"

    def __str__(self):
        return f"{self.cliente} — {self.produto}"

    def get_absolute_url(self):
        return reverse("licencas:detalhe", args=[self.pk])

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
        # renovação em dia: conta a partir do vencimento; se já venceu, a partir de hoje
        base = max(self.vencimento, hoje()) if self.vencimento else hoje()
        meses = MESES_PERIODICIDADE.get(self.periodicidade or self.tipo.periodicidade_padrao, 12)
        return somar_meses(base, meses)

    @property
    def consulta_diverge(self):
        """A data encontrada na consulta não bate com a cadastrada."""
        return bool(self.consulta_ok and self.consulta_vencimento and self.consulta_vencimento != self.vencimento)

    @property
    def tem_historico(self):
        return self.renovacoes.exists() or self.notificacoes.exists()


class Renovacao(models.Model):
    class Tipo(models.TextChoices):
        RENOVACAO = "renovacao", "Renovação"
        CORRECAO = "correcao", "Correção de data"

    licenca = models.ForeignKey(Licenca, on_delete=models.PROTECT, related_name="renovacoes")
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.RENOVACAO)
    vencimento_anterior = models.DateField(null=True, blank=True)
    vencimento_novo = models.DateField(null=True, blank=True)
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
            return "Vencido"
        return "No dia" if self.marco == "0" else f"{self.marco} dias antes"
