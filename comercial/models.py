"""Comercial: funis com etapas coloridas, negócios, histórico de etapas, motivos de perda e itens."""

from decimal import Decimal

from django.db import models

from contatos.models import Contato, Etiqueta, Pessoa
from nucleo.ids import novo_id
from nucleo.models import Empresa, Usuario


def _pk():
    return models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)


class Funil(models.Model):
    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="funis")
    nome = models.CharField(max_length=60)
    ordem = models.IntegerField(default=0)
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordem", "nome"]

    def __str__(self):
        return self.nome


class TipoEtapa(models.TextChoices):
    ABERTA = "aberta", "Em andamento"
    GANHO = "ganho", "Ganho"
    PERDIDO = "perdido", "Perdido"


class Gatilho(models.TextChoices):
    """Evento de outro módulo que traz o negócio para a etapa (só avança, nunca volta)."""
    NENHUM = "", "Só manualmente"
    PROPOSTA_ENVIADA = "proposta_enviada", "Quando uma proposta for enviada"
    PROPOSTA_ABERTA = "proposta_aberta", "Quando o cliente abrir a proposta"


class Etapa(models.Model):
    id = _pk()
    funil = models.ForeignKey(Funil, on_delete=models.CASCADE, related_name="etapas")
    nome = models.CharField(max_length=60)
    cor = models.CharField(max_length=7, default="#64748b")
    ordem = models.IntegerField(default=0)
    probabilidade = models.PositiveSmallIntegerField(default=0)  # 0 a 100 (%)
    tipo = models.CharField(max_length=10, choices=TipoEtapa.choices, default=TipoEtapa.ABERTA)
    # Negócio "esfria" depois de X dias sem atividade nesta etapa (vazio = nunca)
    dias_esfriar = models.PositiveSmallIntegerField(null=True, blank=True)
    # Chaves de campos (fixos ou personalizados) exigidos para entrar nesta etapa
    exige = models.JSONField(default=list, blank=True)
    gatilho = models.CharField(max_length=20, choices=Gatilho.choices, default="", blank=True)

    class Meta:
        ordering = ["ordem"]

    def __str__(self):
        return self.nome


class MotivoPerda(models.Model):
    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="motivos_perda")
    nome = models.CharField(max_length=80)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]
        constraints = [models.UniqueConstraint(fields=["empresa", "nome"], name="motivo_perda_unico")]

    def __str__(self):
        return self.nome


class Status(models.TextChoices):
    ABERTO = "aberto", "Em andamento"
    GANHO = "ganho", "Ganho"
    PERDIDO = "perdido", "Perdido"


class Negocio(models.Model):
    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="negocios")
    funil = models.ForeignKey(Funil, on_delete=models.PROTECT, related_name="negocios")
    etapa = models.ForeignKey(Etapa, on_delete=models.PROTECT, related_name="negocios")
    titulo = models.CharField(max_length=200)
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    valor_mensal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    valor_unico = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    # Com itens, os valores são a soma deles
    responsavel = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="negocios")
    origem = models.CharField(max_length=60, null=True, blank=True)
    previsao_fechamento = models.DateField(null=True, blank=True)
    etiquetas = models.ManyToManyField(Etiqueta, blank=True, related_name="negocios")
    campos = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ABERTO)
    motivo_perda = models.CharField(max_length=80, null=True, blank=True)
    detalhe_perda = models.CharField(max_length=300, null=True, blank=True)
    fechado_em = models.DateTimeField(null=True, blank=True)
    # Proposta vinculada (módulo Propostas, id solto)
    proposta_id = models.CharField(max_length=32, null=True, blank=True, db_index=True)
    posicao = models.IntegerField(default=0)  # ordem dentro da coluna do kanban
    etapa_desde = models.DateTimeField(auto_now_add=True)
    ultima_atividade_em = models.DateTimeField(auto_now_add=True)
    excluido_em = models.DateTimeField(null=True, blank=True, db_index=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["posicao", "-criado_em"]
        indexes = [models.Index(fields=["empresa", "funil", "status"]), models.Index(fields=["empresa", "responsavel"])]

    def __str__(self):
        return self.titulo

    @property
    def valor_total(self):
        return self.valor_mensal + self.valor_unico


class MudancaEtapa(models.Model):
    """Histórico de etapas (tempo em cada etapa, conversão)."""

    id = _pk()
    negocio = models.ForeignKey(Negocio, on_delete=models.CASCADE, related_name="mudancas")
    de_etapa = models.ForeignKey(Etapa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    para_etapa = models.ForeignKey(Etapa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # Nomes guardados para o histórico sobreviver a etapas excluídas
    de_nome = models.CharField(max_length=60, blank=True, default="")
    para_nome = models.CharField(max_length=60, blank=True, default="")
    segundos_na_anterior = models.BigIntegerField(null=True, blank=True)
    usuario = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["em"]


class Recorrencia(models.TextChoices):
    MENSAL = "MENSAL", "Mensal"
    UNICO = "UNICO", "Único"


class ItemNegocio(models.Model):
    """Produto/serviço no negócio. `produto_id` aponta para o catálogo (se o módulo existir)."""

    id = _pk()
    negocio = models.ForeignKey(Negocio, on_delete=models.CASCADE, related_name="itens")
    produto_id = models.CharField(max_length=32, null=True, blank=True)
    nome = models.CharField(max_length=120)
    quantidade = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1"))
    preco = models.DecimalField(max_digits=12, decimal_places=2)
    desconto_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    recorrencia = models.CharField(max_length=10, choices=Recorrencia.choices, default=Recorrencia.MENSAL)
    ordem = models.IntegerField(default=0)

    class Meta:
        ordering = ["ordem"]

    @property
    def total(self) -> Decimal:
        bruto = self.quantidade * self.preco
        return (bruto * (Decimal("100") - self.desconto_pct) / Decimal("100")).quantize(Decimal("0.01"))
