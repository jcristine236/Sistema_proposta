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
    # Em quantas empresas diferentes este e-mail / domínio aparece (e-mail de contador: ver leads/contador.py)
    email_qtd = models.PositiveIntegerField(default=0)
    dominio_qtd = models.PositiveIntegerField(default=0)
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


# ------------------------------------------------------------------ fontes de leads da empresa

def _pk():
    from nucleo.ids import novo_id

    return models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)


def _token():
    import secrets

    return secrets.token_urlsafe(18)


class FormularioCaptura(models.Model):
    """Formulário público (link, iframe no site ou POST de outro sistema) que vira lead."""

    CAMPOS = {"nome": "Nome", "email": "E-mail", "celular": "Celular / WhatsApp", "empresa": "Empresa",
              "cargo": "Cargo", "cnpj": "CNPJ", "cidade": "Cidade", "mensagem": "Mensagem"}

    id = _pk()
    empresa = models.ForeignKey("nucleo.Empresa", on_delete=models.CASCADE, related_name="formularios_captura")
    nome = models.CharField(max_length=80)  # interno: "Site - fale conosco"
    token = models.CharField(max_length=40, unique=True, default=_token)
    titulo = models.CharField(max_length=120, default="Fale com a gente")
    texto = models.CharField(max_length=400, blank=True, default="")
    botao = models.CharField(max_length=40, default="Enviar")
    campos = models.JSONField(default=list)  # chaves de CAMPOS, na ordem
    obrigatorios = models.JSONField(default=list)
    agradecimento = models.CharField(max_length=300, default="Recebemos seus dados. Em breve falamos com você.")
    etiqueta = models.ForeignKey("contatos.Etiqueta", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    responsavel = models.ForeignKey("nucleo.Usuario", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    cadencia_id = models.CharField(max_length=32, blank=True, default="")  # inscreve na cadência (módulo marketing)
    pedir_consentimento = models.BooleanField(default=True)
    ativo = models.BooleanField(default=True)
    recebidos = models.PositiveIntegerField(default=0)
    ultimo_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class TokenCaptura(models.Model):
    """Chave pessoal da extensão do navegador (captura do LinkedIn e de qualquer página)."""

    id = _pk()
    empresa = models.ForeignKey("nucleo.Empresa", on_delete=models.CASCADE, related_name="+")
    usuario = models.ForeignKey("nucleo.Usuario", on_delete=models.CASCADE, related_name="tokens_captura")
    prefixo = models.CharField(max_length=8)
    hash = models.CharField(max_length=64, unique=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    usado_em = models.DateTimeField(null=True, blank=True)
    capturas = models.PositiveIntegerField(default=0)


class ImportacaoPlanilha(models.Model):
    class Estado(models.TextChoices):
        MAPEANDO = "mapeando", "Aguardando as colunas"
        CONCLUIDA = "concluida", "Concluída"

    id = _pk()
    empresa = models.ForeignKey("nucleo.Empresa", on_delete=models.CASCADE, related_name="+")
    usuario = models.ForeignKey("nucleo.Usuario", null=True, on_delete=models.SET_NULL, related_name="+")
    arquivo = models.CharField(max_length=200)
    colunas = models.JSONField(default=list)
    linhas = models.JSONField(default=list)
    mapa = models.JSONField(default=dict)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.MAPEANDO)
    contagens = models.JSONField(default=dict)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]


class PaginaCaptura(models.Model):
    """Landing page pública (/lp/<slug>) com um formulário de captura: quem preenche vira lead."""

    ESTILOS = {"claro": "Claro", "escuro": "Escuro (cor da marca)", "destaque": "Destaque suave"}

    id = _pk()
    empresa = models.ForeignKey("nucleo.Empresa", on_delete=models.CASCADE, related_name="+")
    nome = models.CharField(max_length=80)  # interno: "Câmeras para condomínios - jan"
    slug = models.SlugField(max_length=80, unique=True)
    formulario = models.ForeignKey(FormularioCaptura, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="paginas")
    publicada = models.BooleanField(default=False)
    titulo = models.CharField(max_length=140, default="")
    subtitulo = models.CharField(max_length=300, blank=True, default="")
    destaques = models.JSONField(default=list, blank=True)  # até 6 frases curtas
    texto = models.TextField(blank=True, default="")
    imagem = models.CharField(max_length=120, blank=True, default="")  # /uploads/<arquivo>
    chamada = models.CharField(max_length=120, blank=True, default="")  # título do quadro do formulário
    prova_texto = models.CharField(max_length=400, blank=True, default="")  # depoimento
    prova_autor = models.CharField(max_length=120, blank=True, default="")
    estilo = models.CharField(max_length=10, default="escuro")
    visitas = models.PositiveIntegerField(default=0)
    conversoes = models.PositiveIntegerField(default=0)
    criado_por = models.ForeignKey("nucleo.Usuario", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-criado_em"]

    def __str__(self):
        return self.nome

    @property
    def taxa(self):
        return round(100 * self.conversoes / self.visitas, 1) if self.visitas else 0

    @property
    def origem(self) -> str:
        return f"Landing page: {self.nome}"[:60]
