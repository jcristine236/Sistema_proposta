"""Contatos: empresas clientes, pessoas, etiquetas, campos personalizados, linha do tempo e anexos.

Contatos é parte da plataforma (todo módulo usa). Os outros módulos guardam só o id do
contato/pessoa e registram acontecimentos na linha do tempo por `contatos.servicos`.
"""

from django.db import models
from django.db.models import Q

from nucleo.ids import novo_id
from nucleo.models import Empresa, Usuario


def _pk():
    return models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)


def _ref():
    """Id solto de um registro de outro módulo (sem FK)."""
    return models.CharField(max_length=32, null=True, blank=True, db_index=True)


class Etiqueta(models.Model):
    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="etiquetas")
    nome = models.CharField(max_length=40)
    cor = models.CharField(max_length=7, default="#64748b")

    class Meta:
        ordering = ["nome"]
        constraints = [models.UniqueConstraint(fields=["empresa", "nome"], name="etiqueta_nome_unico")]

    def __str__(self):
        return self.nome


class Base(models.Model):
    """Campos comuns a empresas clientes e pessoas."""

    dono = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    origem = models.CharField(max_length=60, null=True, blank=True)  # indicação, site, Instagram...
    # Valores dos campos personalizados: {chave: valor}
    campos = models.JSONField(default=dict, blank=True)
    # LGPD: base legal do tratamento e consentimento para marketing
    base_legal = models.CharField(max_length=30, null=True, blank=True)
    aceita_marketing = models.BooleanField(default=False)
    consentimento_em = models.DateTimeField(null=True, blank=True)
    # Pontuação de interesse (0 a 100), recalculada pelo Marketing a partir de aberturas, cliques, respostas,
    # visitas à proposta e formulários dos últimos dias
    pontuacao = models.PositiveSmallIntegerField(default=0, db_index=True)
    pontuacao_em = models.DateTimeField(null=True, blank=True)
    # Lixeira: excluído fica 30 dias aqui antes de sumir de vez
    excluido_em = models.DateTimeField(null=True, blank=True, db_index=True)
    atualizado_em = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        abstract = True


class Contato(Base):
    """Empresa cliente (organização). Tabela herdada do módulo de propostas."""

    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="contatos")
    # Nome da empresa cliente (ex.: Grupo Mofarrej)
    organizacao = models.CharField(max_length=200)
    razao_social = models.CharField(max_length=200, null=True, blank=True)
    cnpj = models.CharField(max_length=20, null=True, blank=True)
    # Contato principal (legado das propostas; as pessoas ficam em Pessoa)
    responsavel = models.CharField(max_length=120, null=True, blank=True)
    email = models.CharField(max_length=160, null=True, blank=True)
    celular = models.CharField(max_length=20, null=True, blank=True)
    telefone = models.CharField(max_length=20, null=True, blank=True)
    site = models.CharField(max_length=200, null=True, blank=True)
    segmento = models.CharField(max_length=80, null=True, blank=True)
    # Dados para segmentar (ver contatos/firmografia.py): atividade, tipo, porte, tamanho, idade
    cnae = models.CharField(max_length=7, null=True, blank=True, db_index=True)
    natureza = models.CharField(max_length=4, null=True, blank=True)
    capital_social = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    porte = models.CharField(max_length=8, null=True, blank=True)
    funcionarios = models.CharField(max_length=10, null=True, blank=True)
    abertura = models.DateField(null=True, blank=True)
    linkedin = models.CharField(max_length=200, null=True, blank=True)
    # Prospecção: None = não é lead (cliente ou contato comum); senão novo|contato|qualificado|descartado
    situacao_lead = models.CharField(max_length=12, null=True, blank=True, db_index=True)
    motivo_descarte = models.CharField(max_length=120, null=True, blank=True)
    situacao_em = models.DateTimeField(null=True, blank=True)  # quando a situação de lead mudou
    cep = models.CharField(max_length=9, null=True, blank=True)
    endereco = models.CharField(max_length=200, null=True, blank=True)
    numero = models.CharField(max_length=20, null=True, blank=True)
    complemento = models.CharField(max_length=80, null=True, blank=True)
    bairro = models.CharField(max_length=80, null=True, blank=True)
    cidade = models.CharField(max_length=80, null=True, blank=True)
    uf = models.CharField(max_length=2, null=True, blank=True)
    etiquetas = models.ManyToManyField(Etiqueta, blank=True, related_name="contatos")
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "propostas_contato"
        indexes = [models.Index(fields=["empresa"], name="propostas_c_empresa_88c21f_idx")]

    def __str__(self):
        return self.organizacao


class Pessoa(Base):
    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="pessoas")
    organizacao = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="pessoas")
    nome = models.CharField(max_length=120)
    cargo = models.CharField(max_length=80, null=True, blank=True)
    email = models.CharField(max_length=160, null=True, blank=True)
    linkedin = models.CharField(max_length=200, null=True, blank=True)
    celular = models.CharField(max_length=20, null=True, blank=True)
    telefone = models.CharField(max_length=20, null=True, blank=True)
    aniversario = models.DateField(null=True, blank=True)
    # Endereço (opcional), igual ao da empresa
    cep = models.CharField(max_length=9, null=True, blank=True)
    endereco = models.CharField(max_length=200, null=True, blank=True)
    numero = models.CharField(max_length=20, null=True, blank=True)
    complemento = models.CharField(max_length=80, null=True, blank=True)
    bairro = models.CharField(max_length=80, null=True, blank=True)
    cidade = models.CharField(max_length=80, null=True, blank=True)
    uf = models.CharField(max_length=2, null=True, blank=True)
    etiquetas = models.ManyToManyField(Etiqueta, blank=True, related_name="pessoas")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome"]
        indexes = [models.Index(fields=["empresa", "nome"]), models.Index(fields=["empresa", "email"]),
                   models.Index(fields=["empresa", "celular"])]

    def __str__(self):
        return self.nome


class Entidade(models.TextChoices):
    PESSOA = "pessoa", "Pessoa"
    ORGANIZACAO = "organizacao", "Empresa cliente"
    NEGOCIO = "negocio", "Negócio"


class TipoCampo(models.TextChoices):
    TEXTO = "texto", "Texto"
    TEXTO_LONGO = "textoLongo", "Texto longo"
    NUMERO = "numero", "Número"
    MOEDA = "moeda", "Valor (R$)"
    DATA = "data", "Data"
    SELECT = "select", "Lista (uma opção)"
    MULTI = "multi", "Lista (várias opções)"
    BOOL = "bool", "Sim/não"
    URL = "url", "Link"
    EMAIL = "email", "E-mail"
    TELEFONE = "telefone", "Telefone"


class CampoPersonalizado(models.Model):
    """Campo criado pela empresa. Com `funil_id`, só aparece nos negócios daquele funil."""

    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="campos_personalizados")
    entidade = models.CharField(max_length=20, choices=Entidade.choices)
    funil_id = _ref()
    chave = models.SlugField(max_length=40)
    rotulo = models.CharField(max_length=80)
    tipo = models.CharField(max_length=20, choices=TipoCampo.choices, default=TipoCampo.TEXTO)
    opcoes = models.JSONField(default=list, blank=True)
    obrigatorio = models.BooleanField(default=False)
    ordem = models.IntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "rotulo"]
        constraints = [models.UniqueConstraint(fields=["empresa", "entidade", "chave"], name="campo_chave_unica")]

    def __str__(self):
        return self.rotulo


class Atividade(models.Model):
    """Linha do tempo de uma pessoa ou empresa cliente (notas e acontecimentos dos módulos)."""

    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.CASCADE, related_name="atividades")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.CASCADE, related_name="atividades")
    tipo = models.CharField(max_length=30, default="nota")  # nota, proposta, negocio, tarefa, whatsapp...
    modulo = models.CharField(max_length=30, default="contatos")
    # Registro do módulo a que o item pertence (ex.: id do negócio no Comercial)
    registro_id = _ref()
    titulo = models.CharField(max_length=200)
    texto = models.TextField(blank=True, default="")
    link = models.CharField(max_length=200, null=True, blank=True)
    autor = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]
        constraints = [models.CheckConstraint(condition=Q(contato__isnull=False) | Q(pessoa__isnull=False) | Q(registro_id__isnull=False),
                                              name="atividade_tem_alvo")]


class Anexo(models.Model):
    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.CASCADE, related_name="anexos")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.CASCADE, related_name="anexos")
    # Outros módulos (ex.: negócio do Comercial) anexam pelo id solto
    modulo = models.CharField(max_length=30, default="contatos")
    registro_id = _ref()
    arquivo = models.CharField(max_length=64, unique=True)
    nome = models.CharField(max_length=200)
    mime = models.CharField(max_length=100)
    tamanho = models.IntegerField()
    autor = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]


class Segmento(models.Model):
    """Filtro salvo de contatos (ex.: "Indústrias de SP, LTDA, 11-50 funcionários"), usado na lista,
    nas cadências e nas campanhas. Os filtros ficam em JSON (ver contatos/filtros.py)."""

    id = _pk()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="segmentos")
    nome = models.CharField(max_length=80)
    filtros = models.JSONField(default=dict)
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome"]
        constraints = [models.UniqueConstraint(fields=["empresa", "nome"], name="segmento_nome_unico")]

    def __str__(self):
        return self.nome
