"""Base aberta do CNPJ (Receita Federal) para busca de leads.

Estas tabelas são da plataforma, não de uma empresa: a mesma base atende todas. O que cada empresa
faz com um resultado (adicionar aos contatos) vai para o cadastro dela em `contatos`.
Os nomes das colunas seguem o layout dos dados abertos da Receita.
"""

from django.db import models


class Cnae(models.Model):
    codigo = models.CharField(primary_key=True, max_length=7)
    descricao = models.CharField(max_length=250)

    def __str__(self):
        return f"{self.codigo} {self.descricao}"


class Municipio(models.Model):
    codigo = models.CharField(primary_key=True, max_length=4)  # código da Receita (SIAFI), não do IBGE
    nome = models.CharField(max_length=80)
    uf = models.CharField(max_length=2, blank=True, default="", db_index=True)


class Qualificacao(models.Model):
    codigo = models.CharField(primary_key=True, max_length=2)
    descricao = models.CharField(max_length=120)


class Porte(models.TextChoices):
    NAO_INFORMADO = "00", "Não informado"
    MICRO = "01", "Microempresa"
    EPP = "03", "Pequeno porte"
    DEMAIS = "05", "Demais"


class EmpresaRF(models.Model):
    """Dados da empresa (raiz do CNPJ, 8 dígitos)."""

    basico = models.CharField(primary_key=True, max_length=8)
    razao_social = models.CharField(max_length=200)
    natureza = models.CharField(max_length=4, blank=True, default="")
    capital = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    porte = models.CharField(max_length=2, choices=Porte.choices, default=Porte.NAO_INFORMADO)
    simples = models.BooleanField(null=True)
    mei = models.BooleanField(null=True)
    competencia = models.CharField(max_length=7, db_index=True)


class EstabelecimentoRF(models.Model):
    """Matriz ou filial (CNPJ completo, 14 dígitos)."""

    cnpj = models.CharField(primary_key=True, max_length=14)
    # Sem chave estrangeira de verdade: os arquivos chegam em qualquer ordem
    empresa = models.ForeignKey(EmpresaRF, db_column="basico", db_constraint=False, on_delete=models.DO_NOTHING,
                                related_name="estabelecimentos")
    matriz = models.BooleanField(default=True)
    nome_fantasia = models.CharField(max_length=200, blank=True, default="")
    situacao = models.CharField(max_length=2)
    inicio = models.DateField(null=True)
    cnae = models.CharField(max_length=7)
    cnaes_secundarios = models.TextField(blank=True, default="")  # "6202300,6204000"
    tipo_logradouro = models.CharField(max_length=40, blank=True, default="")
    logradouro = models.CharField(max_length=200, blank=True, default="")
    numero = models.CharField(max_length=20, blank=True, default="")
    complemento = models.CharField(max_length=160, blank=True, default="")
    bairro = models.CharField(max_length=80, blank=True, default="")
    cep = models.CharField(max_length=8, blank=True, default="")
    uf = models.CharField(max_length=2)
    municipio = models.CharField(max_length=4)
    telefone1 = models.CharField(max_length=14, blank=True, default="")
    telefone2 = models.CharField(max_length=14, blank=True, default="")
    email = models.CharField(max_length=160, blank=True, default="")
    competencia = models.CharField(max_length=7, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["uf", "cnae"]), models.Index(fields=["uf", "municipio"]),
                   models.Index(fields=["cnae"])]


class SocioRF(models.Model):
    class Tipo(models.TextChoices):
        PJ = "1", "Empresa"
        PF = "2", "Pessoa"
        ESTRANGEIRO = "3", "Estrangeiro"

    empresa = models.ForeignKey(EmpresaRF, db_column="basico", db_constraint=False, on_delete=models.DO_NOTHING,
                                related_name="socios")
    tipo = models.CharField(max_length=1, choices=Tipo.choices)
    nome = models.CharField(max_length=200)
    qualificacao = models.CharField(max_length=2, blank=True, default="")
    entrada = models.DateField(null=True)
    competencia = models.CharField(max_length=7, db_index=True)


class Importacao(models.Model):
    class Estado(models.TextChoices):
        EXECUTANDO = "executando", "Executando"
        CONCLUIDA = "concluida", "Concluída"
        FALHOU = "falhou", "Falhou"

    competencia = models.CharField(max_length=7)
    filtros = models.JSONField(default=dict)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.EXECUTANDO)
    contagens = models.JSONField(default=dict)
    erro = models.TextField(blank=True, default="")
    iniciada_em = models.DateTimeField(auto_now_add=True)
    concluida_em = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-iniciada_em"]
