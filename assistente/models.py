"""Assistente de IA: configuração por empresa, sugestões geradas e consumo do mês."""

from decimal import Decimal

from django.db import models

from contatos.models import Contato, Pessoa
from conversas.models import Conversa
from nucleo.ids import novo_id
from nucleo.models import Empresa, Usuario


class ModeloIA(models.TextChoices):
    PADRAO = "padrao", "Avançado (melhor qualidade)"
    INTERMEDIARIO = "intermediario", "Intermediário (metade do custo)"
    LEVE = "leve", "Leve (custo mínimo)"


class PlanoIA(models.Model):
    """Plano de IA vendido aos clientes (da plataforma, não de uma empresa): cota mensal, modelo e preço."""
    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    nome = models.CharField(max_length=60)
    sugestoes_mes = models.PositiveIntegerField(default=100)
    modelo = models.CharField(max_length=15, choices=ModeloIA.choices, default=ModeloIA.PADRAO)
    preco_mensal = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))  # 0 = embutido no plano do CRM
    pacote_sugestoes = models.PositiveIntegerField(default=100)  # tamanho do pacote extra
    pacote_preco = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    ativo = models.BooleanField(default=True)
    ordem = models.PositiveSmallIntegerField(default=0)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordem", "sugestoes_mes"]

    def __str__(self):
        return self.nome


class ConfigIA(models.Model):
    empresa = models.OneToOneField(Empresa, on_delete=models.CASCADE, primary_key=True, related_name="+")
    ativo = models.BooleanField(default=True)
    # Lead sem responder há quantos dias para a IA sugerir a retomada
    dias_sem_resposta = models.PositiveSmallIntegerField(default=3)
    # Quando o lead escreve e ninguém responde, já deixa uma resposta pronta
    sugerir_respostas = models.BooleanField(default=True)
    tom = models.CharField(max_length=200, blank=True,
                           default="Consultivo, próximo e direto, sem formalidade excessiva")
    sobre = models.TextField(blank=True, default="")  # o que a empresa vende, diferenciais, regras
    hora_inicio = models.PositiveSmallIntegerField(default=8)
    hora_fim = models.PositiveSmallIntegerField(default=18)
    limite_mes = models.PositiveIntegerField(default=300)  # sugestões por mês
    # Modo estrito: a IA só usa argumentos, textos, provas e condições do playbook
    modo_estrito = models.BooleanField(default=False)
    metodo = models.CharField(max_length=10, blank=True, default="")  # "", "spin" ou "bant"
    # Sequência de retomada: o 1º toque sai após `dias_sem_resposta`; os seguintes, estes dias após o anterior
    intervalos = models.CharField(max_length=40, blank=True, default="5,7")
    encerramento = models.BooleanField(default=True)  # o último toque é a mensagem de encerramento
    apos_sequencia = models.CharField(max_length=10, default="parar")  # "parar" ou "followup"
    # Negociação
    desconto_max = models.PositiveSmallIntegerField(default=15)  # % que o vendedor pode dar (0 = não falar em desconto)
    desconto_aprovacao = models.CharField(max_length=120, blank=True, default="o gestor")  # quem aprova acima disso
    desconto_por_ultimo = models.BooleanField(default=True)  # antes do desconto: valor e opção menor
    # "Vai ficar para depois"
    depois_dias = models.PositiveSmallIntegerField(default=30)  # data sugerida quando o lead não diz quando
    uma_pergunta = models.BooleanField(default=True)  # no máximo uma pergunta por mensagem
    # Plano contratado (definido pelo superadministrador). Sem plano: vale `limite_mes` (uso interno).
    plano = models.ForeignKey(PlanoIA, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    atualizado_em = models.DateTimeField(auto_now=True)


class TipoMaterial(models.TextChoices):
    PITCH = "pitch", "Apresentação / pitch"
    OBJECAO = "objecao", "Resposta a objeção"
    PROVA = "prova", "Case / prova"
    CONDICAO = "condicao", "Preço e condições"
    FOLLOWUP = "followup", "Modelo de follow-up"
    ETAPA = "etapa", "Roteiro da etapa"
    REGRA = "regra", "Regra (o que não dizer)"


class Material(models.Model):
    """Item do playbook comercial: a fonte que a IA segue (e cita) ao sugerir mensagens."""
    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    numero = models.PositiveIntegerField()  # nº curto que a IA cita e o time reconhece
    tipo = models.CharField(max_length=10, choices=TipoMaterial.choices, default=TipoMaterial.OBJECAO)
    titulo = models.CharField(max_length=120)
    quando = models.CharField(max_length=300, blank=True, default="")  # quando usar (gatilho)
    etapa = models.CharField(max_length=60, blank=True, default="")  # etapa do funil (vazio = qualquer)
    conteudo = models.TextField()
    ativo = models.BooleanField(default=True)
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["tipo", "numero"]
        constraints = [models.UniqueConstraint(fields=["empresa", "numero"], name="material_numero")]

    def __str__(self):
        return f"nº {self.numero} · {self.titulo}"


class Tipo(models.TextChoices):
    RESPOSTA = "resposta", "Resposta"
    RETOMADA = "retomada", "Retomada"


class Situacao(models.TextChoices):
    PENDENTE = "pendente", "Pendente"
    USADA = "usada", "Usada"
    AGENDADA = "agendada", "Lembrete criado"
    DESCARTADA = "descartada", "Descartada"
    VENCIDA = "vencida", "Substituída"


class Sugestao(models.Model):
    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    conversa = models.ForeignKey(Conversa, on_delete=models.CASCADE, related_name="+")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    responsavel = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pedido_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    situacao = models.CharField(max_length=12, choices=Situacao.choices, default=Situacao.PENDENTE)
    leitura = models.TextField(blank=True, default="")  # como a IA leu o momento do lead
    temperatura = models.CharField(max_length=8, blank=True, default="")  # quente / morno / frio
    proximo_passo = models.CharField(max_length=300, blank=True, default="")
    opcoes = models.JSONField(default=list)  # [{"titulo", "texto"}]
    canal = models.CharField(max_length=12, blank=True, default="")
    enviar_em = models.DateTimeField(null=True, blank=True)
    motivo_horario = models.CharField(max_length=300, blank=True, default="")
    dias_sem_resposta = models.PositiveSmallIntegerField(default=0)
    # Data da última mensagem que a IA leu: não gera de novo para a mesma situação
    base_em = models.DateTimeField(null=True, blank=True)
    tarefa_id = models.CharField(max_length=32, blank=True, default="")
    # O que faltou no playbook para esta situação (a IA avisa em vez de improvisar)
    sem_material = models.CharField(max_length=300, blank=True, default="")
    estrito = models.BooleanField(default=False)
    toque = models.PositiveSmallIntegerField(default=0)  # nº do toque na sequência de retomada (0 = resposta)
    # Medição: qual opção foi usada, quando a mensagem saiu de fato e se o lead respondeu depois
    opcao_usada = models.SmallIntegerField(null=True, blank=True)
    usada_em = models.DateTimeField(null=True, blank=True)
    enviada_em = models.DateTimeField(null=True, blank=True)
    respondeu_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["enviar_em", "-criado_em"]
        indexes = [models.Index(fields=["empresa", "situacao", "responsavel"]),
                   models.Index(fields=["empresa", "conversa", "tipo"])]

    @property
    def temperatura_nome(self):
        return {"quente": "Quente", "morno": "Morno", "frio": "Frio"}.get(self.temperatura, "")


class UsoIA(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    mes = models.CharField(max_length=7)  # 2026-12
    sugestoes = models.PositiveIntegerField(default=0)
    tokens_entrada = models.PositiveBigIntegerField(default=0)
    tokens_saida = models.PositiveBigIntegerField(default=0)
    tokens_cache_leitura = models.PositiveBigIntegerField(default=0)
    tokens_cache_escrita = models.PositiveBigIntegerField(default=0)
    custo_usd = models.DecimalField(max_digits=12, decimal_places=4, default=Decimal("0"))  # o que a IA nos custou
    falhas = models.PositiveIntegerField(default=0)  # chamadas cobradas que não viraram sugestão
    avisou_80 = models.BooleanField(default=False)
    avisou_100 = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "mes"], name="uso_ia_mes")]


class SituacaoPacote(models.TextChoices):
    PEDIDO = "pedido", "Pedido"
    LIBERADO = "liberado", "Liberado"
    RECUSADO = "recusado", "Recusado"


class PacoteIA(models.Model):
    """Sugestões extras de um mês: pedidas pelo cliente e liberadas pelo superadministrador (ou lançadas direto)."""
    id = models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    mes = models.CharField(max_length=7)
    sugestoes = models.PositiveIntegerField()
    preco = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    situacao = models.CharField(max_length=10, choices=SituacaoPacote.choices, default=SituacaoPacote.PEDIDO)
    pedido_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    liberado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    liberado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]


class FimSequencia(models.Model):
    """A sequência de retomada de uma conversa terminou sem resposta (para agir uma vez só)."""
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    conversa = models.ForeignKey(Conversa, on_delete=models.CASCADE, related_name="+")
    base_em = models.DateTimeField()  # última mensagem nossa quando a sequência terminou
    movido = models.BooleanField(default=False)  # negócio levado ao funil de Follow-up
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conversa", "base_em"], name="fim_sequencia_unico")]
