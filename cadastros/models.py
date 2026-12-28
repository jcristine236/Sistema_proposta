"""Cadastros compartilhados por todos os módulos do portal."""
from django.db import models
from django.urls import reverse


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
        db_table = "licencas_cliente"   # tabela criada pela versão 1; mantida para não mover dados
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("cadastros:cliente", args=[self.pk])

    @property
    def iniciais(self):
        partes = [p for p in self.nome.replace("(", " ").split() if p[:1].isalnum()]
        return "".join(p[0] for p in partes[:2]).upper() or "?"


class Contato(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="contatos")
    nome = models.CharField(max_length=120)
    cargo = models.CharField("cargo / área", max_length=80, blank=True)
    email = models.EmailField("e-mail", blank=True)
    telefone = models.CharField(max_length=30, blank=True)
    principal = models.BooleanField("contato principal", default=False)
    observacoes = models.CharField("observações", max_length=255, blank=True)

    class Meta:
        ordering = ["-principal", "nome"]

    def __str__(self):
        return f"{self.nome} ({self.cliente})"

    def get_absolute_url(self):
        return reverse("cadastros:cliente", args=[self.cliente_id]) + "?aba=resumo"


class Categoria(models.Model):
    """Categoria de vencimentos e licenças (Microsoft 365, Antivírus, Domínio…)."""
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
        db_table = "licencas_tipolicenca"   # tabela da versão 1
        ordering = ["ordem", "nome"]
        verbose_name = "categoria"

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("cadastros:categorias")
