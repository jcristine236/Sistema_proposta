"""Marketing: modelos de e-mail, campanhas, envios rastreados, descadastros e cadências.

Contatos e pessoas vêm de `contatos` (plataforma). Negócios e propostas só por eventos."""

from django.db import models
from django.db.models import Q

from contatos.models import Contato, Pessoa
from nucleo.models import Empresa, Usuario, novo_id


def _id():
    return models.CharField(primary_key=True, max_length=32, default=novo_id, editable=False)


class ConfigEnvio(models.Model):
    """Remetente da empresa. Servidor e senha ficam no cofre (provedor "email.smtp")."""

    empresa = models.OneToOneField(Empresa, primary_key=True, on_delete=models.CASCADE, related_name="config_envio")
    nome_remetente = models.CharField(max_length=80)
    email_remetente = models.CharField(max_length=160)
    responder_para = models.CharField(max_length=160, blank=True, default="")
    # Endereço físico no rodapé (exigido por boas práticas e pelos provedores)
    endereco = models.CharField(max_length=250, blank=True, default="")
    provedor = models.CharField(max_length=20, default="smtp")  # smtp | teste
    limite_por_hora = models.PositiveIntegerField(default=300)
    # Cadências: "microsoft365" = sai da caixa de cada vendedor (Microsoft Graph); "smtp" = servidor acima
    canal_cadencias = models.CharField(max_length=20, default="smtp")
    # Ritmo de cada caixa nas cadências (reputação do domínio): máximo por dia e intervalo entre envios
    limite_diario_caixa = models.PositiveIntegerField(default=40)
    intervalo_min_seg = models.PositiveIntegerField(default=90)
    intervalo_max_seg = models.PositiveIntegerField(default=300)
    # Segredo dos avisos do provedor (devoluções/reclamações): vai no endereço do webhook
    token_avisos = models.CharField(max_length=64, blank=True, default="")
    # Limite automático das cadências: aquece a caixa e respeita o limite do provedor com margem
    limite_automatico = models.BooleanField(default=True)
    # Aquecimento: caixas novas (ou que nunca mandaram prospecção) começam devagar. Opcional.
    aquecimento = models.BooleanField(default=True)
    # Cota do plano do provedor das campanhas (SMTP): por dia e por segundo. Vazio = sem cota informada
    cota_diaria = models.PositiveIntegerField(null=True, blank=True)
    cota_por_segundo = models.PositiveIntegerField(null=True, blank=True)
    # Microsoft 365: validade do segredo do aplicativo e resultado da última validação
    ms_segredo_expira = models.DateField(null=True, blank=True)
    ms_validacao = models.JSONField(default=dict, blank=True)
    # Verificação prévia dos e-mails (evita devolução)
    verificar_smtp = models.BooleanField(default=False)  # consulta o servidor do destinatário (porta 25)
    bloquear_arriscados = models.BooleanField(default=False)  # setor/aceita-tudo/incerto não recebem
    atualizado_em = models.DateTimeField(auto_now=True)


class ModeloEmail(models.Model):
    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="modelos_email")
    nome = models.CharField(max_length=120)
    assunto = models.CharField(max_length=200)
    pre_cabecalho = models.CharField(max_length=200, blank=True, default="")  # texto ao lado do assunto
    blocos = models.JSONField(default=list)
    ativo = models.BooleanField(default=True)
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class StatusCampanha(models.TextChoices):
    RASCUNHO = "rascunho", "Rascunho"
    AGENDADA = "agendada", "Agendada"
    ENVIANDO = "enviando", "Enviando"
    ENVIADA = "enviada", "Enviada"
    CANCELADA = "cancelada", "Cancelada"


class Campanha(models.Model):
    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="campanhas")
    nome = models.CharField(max_length=120)
    modelo = models.ForeignKey(ModeloEmail, null=True, blank=True, on_delete=models.SET_NULL, related_name="campanhas")
    # Cópia do modelo no envio (mudar o modelo depois não muda o que foi enviado)
    assunto = models.CharField(max_length=200, blank=True, default="")
    pre_cabecalho = models.CharField(max_length=200, blank=True, default="")
    blocos = models.JSONField(default=list, blank=True)
    # Quem recebe: {"etiquetas": [...], "uf": "", "cidade": "", "segmento": "", "origem": "", "quem": "pessoas|empresas|todos"}
    publico = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=StatusCampanha.choices, default=StatusCampanha.RASCUNHO)
    agendada_para = models.DateTimeField(null=True, blank=True)
    iniciada_em = models.DateTimeField(null=True, blank=True)
    concluida_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    # Teste A/B do assunto: uma amostra recebe A ou B; depois de `ab_horas`, o resto recebe o vencedor
    assunto_b = models.CharField(max_length=200, blank=True, default="")
    ab_amostra = models.PositiveSmallIntegerField(default=0)  # % do público na amostra (0 = sem teste)
    ab_horas = models.PositiveSmallIntegerField(default=4)
    ab_criterio = models.CharField(max_length=10, default="aberturas")  # aberturas | cliques
    ab_vencedor = models.CharField(max_length=1, blank=True, default="")  # a | b
    ab_decidido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]

    @property
    def tem_ab(self) -> bool:
        return bool(self.ab_amostra and self.assunto_b)


class EstadoEnvio(models.TextChoices):
    FILA = "fila", "Na fila"
    ENVIADO = "enviado", "Enviado"
    FALHOU = "falhou", "Falhou"
    SUPRIMIDO = "suprimido", "Não enviado (descadastrado)"
    INVALIDO = "invalido", "Não enviado (e-mail inválido)"
    DEVOLVIDO = "devolvido", "Devolvido"


class Envio(models.Model):
    """Um e-mail para uma pessoa. O `token` identifica o envio no rastreio e no descadastro."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    campanha = models.ForeignKey(Campanha, null=True, blank=True, on_delete=models.CASCADE, related_name="envios")
    inscricao = models.ForeignKey("Inscricao", null=True, blank=True, on_delete=models.SET_NULL, related_name="envios")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    email = models.CharField(max_length=160)
    nome = models.CharField(max_length=200, blank=True, default="")
    assunto = models.CharField(max_length=250, blank=True, default="")
    # Para cadências e envios avulsos (campanha usa os blocos dela)
    blocos = models.JSONField(null=True, blank=True)
    remetente = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    token = models.CharField(max_length=40, unique=True)
    estado = models.CharField(max_length=12, choices=EstadoEnvio.choices, default=EstadoEnvio.FILA)
    enviar_em = models.DateTimeField(null=True, blank=True)
    enviado_em = models.DateTimeField(null=True, blank=True)
    aberto_em = models.DateTimeField(null=True, blank=True)
    aberturas = models.PositiveIntegerField(default=0)
    clicado_em = models.DateTimeField(null=True, blank=True)
    cliques = models.PositiveIntegerField(default=0)
    erro = models.TextField(blank=True, default="")
    # Identidade da mensagem: liga respostas e devoluções ao envio
    message_id = models.CharField(max_length=250, blank=True, default="", db_index=True)
    conversa_id = models.CharField(max_length=250, blank=True, default="", db_index=True)
    graph_id = models.CharField(max_length=250, blank=True, default="")  # id imutável no Microsoft 365
    caixa = models.CharField(max_length=160, blank=True, default="")  # de onde saiu
    respondido_em = models.DateTimeField(null=True, blank=True)
    # Acompanhamento de cadência: sai como resposta deste envio (mesma conversa)
    em_resposta_a = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # E-mail escrito por um vendedor para uma pessoa (Conversas), fora de campanha e cadência
    avulso = models.BooleanField(default=False)
    variante = models.CharField(max_length=1, blank=True, default="")  # a | b na amostra do teste A/B
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]
        indexes = [models.Index(fields=["empresa", "estado"]), models.Index(fields=["empresa", "enviado_em"]),
                   models.Index(fields=["empresa", "caixa", "enviado_em"])]
        constraints = [models.UniqueConstraint(fields=["campanha", "email"], condition=Q(campanha__isnull=False),
                                               name="envio_unico_por_campanha")]


class Supressao(models.Model):
    """E-mails que não recebem mais marketing da empresa (descadastro, devolução, reclamação)."""

    class Motivo(models.TextChoices):
        DESCADASTRO = "descadastro", "Pediu para sair"
        DEVOLUCAO = "devolucao", "E-mail devolvido"
        RECLAMACAO = "reclamacao", "Marcou como spam"
        MANUAL = "manual", "Incluído manualmente"

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    email = models.CharField(max_length=160)
    motivo = models.CharField(max_length=12, choices=Motivo.choices)
    envio = models.ForeignKey(Envio, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "email"], name="supressao_unica")]


class Cadencia(models.Model):
    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="cadencias")
    nome = models.CharField(max_length=120)
    descricao = models.CharField(max_length=250, blank=True, default="")
    ativa = models.BooleanField(default=True)
    # Só em dias úteis, entre estas horas (horário de Brasília)
    dias_uteis = models.BooleanField(default=True)
    hora_inicio = models.PositiveSmallIntegerField(default=8)
    hora_fim = models.PositiveSmallIntegerField(default=18)
    # Sai sozinho quando: {"proposta_aceita": true, "negocio_ganho": true, "negocio_perdido": true, "respondeu": true}
    sair_quando = models.JSONField(default=dict, blank=True)
    # "pessoal": parece escrito à mão (sem cabeçalho, logo, pixel nem links rastreados), com assinatura do
    # vendedor. "marketing": o layout com a marca das campanhas.
    estilo = models.CharField(max_length=10, default="pessoal")
    # Para quem é: prospeccao (cliente fica de fora), clientes (só quem já é cliente) ou todos
    publico = models.CharField(max_length=12, default="prospeccao")
    rastrear_aberturas = models.BooleanField(default=False)
    rastrear_cliques = models.BooleanField(default=False)
    texto_saida = models.CharField(max_length=200, blank=True,
                                   default="Se preferir que eu não escreva mais, é só responder com \"sair\".")
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome"]


class TipoPasso(models.TextChoices):
    EMAIL = "email", "Enviar e-mail"
    TAREFA = "tarefa", "Criar tarefa"


class Passo(models.Model):
    id = _id()
    cadencia = models.ForeignKey(Cadencia, on_delete=models.CASCADE, related_name="passos")
    ordem = models.PositiveSmallIntegerField(default=0)
    tipo = models.CharField(max_length=10, choices=TipoPasso.choices, default=TipoPasso.EMAIL)
    espera_dias = models.PositiveSmallIntegerField(default=0)  # depois do passo anterior
    modelo = models.ForeignKey(ModeloEmail, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    tarefa_tipo = models.CharField(max_length=20, blank=True, default="ligacao")
    tarefa_titulo = models.CharField(max_length=200, blank=True, default="")
    # E-mail de acompanhamento como resposta na mesma conversa ("RE: assunto anterior")
    mesma_conversa = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem"]


class EstadoInscricao(models.TextChoices):
    ATIVA = "ativa", "Em andamento"
    PAUSADA = "pausada", "Pausada"
    CONCLUIDA = "concluida", "Concluída"
    SAIU = "saiu", "Saiu"


class Inscricao(models.Model):
    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    cadencia = models.ForeignKey(Cadencia, on_delete=models.CASCADE, related_name="inscricoes")
    contato = models.ForeignKey(Contato, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    pessoa = models.ForeignKey(Pessoa, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    email = models.CharField(max_length=160, blank=True, default="")
    nome = models.CharField(max_length=200, blank=True, default="")
    responsavel = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    passo_atual = models.PositiveSmallIntegerField(default=0)  # índice do próximo passo a executar
    proximo_em = models.DateTimeField(null=True, blank=True, db_index=True)
    estado = models.CharField(max_length=10, choices=EstadoInscricao.choices, default=EstadoInscricao.ATIVA)
    motivo_saida = models.CharField(max_length=120, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-criado_em"]
        constraints = [
            models.UniqueConstraint(fields=["cadencia", "pessoa"], condition=Q(estado__in=["ativa", "pausada"], pessoa__isnull=False),
                                    name="inscricao_ativa_pessoa"),
            models.UniqueConstraint(fields=["cadencia", "contato"], condition=Q(estado__in=["ativa", "pausada"], pessoa__isnull=True),
                                    name="inscricao_ativa_contato"),
        ]


class CaixaEnvio(models.Model):
    """Ritmo e saúde de cada caixa que envia cadências (uma por vendedor no Microsoft 365)."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    email = models.CharField(max_length=160)
    proximo_livre_em = models.DateTimeField(null=True, blank=True)
    dia = models.DateField(null=True, blank=True)
    enviados_no_dia = models.PositiveIntegerField(default=0)
    # Preenchido quando a taxa de devolução passa do limite: a caixa para até alguém retomar
    pausada_motivo = models.CharField(max_length=200, blank=True, default="")
    ultima_leitura_em = models.DateTimeField(null=True, blank=True)
    erro_leitura = models.CharField(max_length=300, blank=True, default="")
    # O dono pediu para trazer ao CRM os e-mails trocados com contatos (Conversas)
    sincronizar = models.BooleanField(default=False)
    ultima_leitura_enviados_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["email"]
        constraints = [models.UniqueConstraint(fields=["empresa", "email"], name="caixa_envio_unica")]


class Assinatura(models.Model):
    """Assinatura do vendedor nos e-mails das cadências (o Graph não aplica a do Outlook)."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="+")
    texto = models.TextField(blank=True, default="")
    # "texto" = só texto (entrega melhor em prospecção); "visual" = montada do editor (foto, logo, banner, redes)
    modo = models.CharField(max_length=10, default="texto")
    dados = models.JSONField(default=dict, blank=True)  # campos do editor visual (o HTML é gerado na hora)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "usuario"], name="assinatura_unica")]


class MensagemRecebida(models.Model):
    """Mensagens lidas da caixa de entrada (respostas, automáticas, devoluções): evita processar duas vezes
    e mostra o que o sistema entendeu de cada uma."""

    class Tipo(models.TextChoices):
        RESPOSTA = "resposta", "Resposta"
        SAIDA = "saida", "Pediu para sair"
        AUTOMATICA = "automatica", "Resposta automática"
        DEVOLUCAO = "devolucao", "Devolução"
        DEVOLUCAO_TEMP = "devolucao_temp", "Devolução temporária"
        OUTRA = "outra", "Não relacionada"

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    caixa = models.CharField(max_length=160)
    chave = models.CharField(max_length=300)  # id da mensagem na origem
    tipo = models.CharField(max_length=15, choices=Tipo.choices)
    de = models.CharField(max_length=200, blank=True, default="")
    assunto = models.CharField(max_length=250, blank=True, default="")
    envio = models.ForeignKey(Envio, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    recebida_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]
        constraints = [models.UniqueConstraint(fields=["empresa", "chave"], name="mensagem_recebida_unica")]


class VerificacaoEmail(models.Model):
    """Resultado da verificação prévia de um e-mail (antes de enviar), guardado para não repetir."""

    class Situacao(models.TextChoices):
        VALIDO = "valido", "Válido"
        ARRISCADO = "arriscado", "Arriscado"
        INVALIDO = "invalido", "Inválido"
        DESCONHECIDO = "desconhecido", "Não confirmado"

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    email = models.CharField(max_length=160)
    situacao = models.CharField(max_length=12, choices=Situacao.choices)
    motivo = models.CharField(max_length=200, blank=True, default="")
    sugestao = models.CharField(max_length=160, blank=True, default="")
    fonte = models.CharField(max_length=20, blank=True, default="")  # basica | smtp | zerobounce | neverbounce
    profunda = models.BooleanField(default=False)
    verificado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "email"], name="verificacao_email_unica")]


# ------------------------------------------------------------------ redes sociais (posts agendados)

class SituacaoPost(models.TextChoices):
    RASCUNHO = "rascunho", "Rascunho"
    AGENDADO = "agendado", "Agendado"
    PUBLICANDO = "publicando", "Publicando"
    PUBLICADO = "publicado", "Publicado"
    PARCIAL = "parcial", "Publicado em parte"
    FALHOU = "falhou", "Falhou"


class Post(models.Model):
    """Post para o Facebook e/ou Instagram, publicado na hora marcada pela fila."""

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    texto = models.TextField(blank=True, default="")
    agendado_para = models.DateTimeField(null=True, blank=True)
    situacao = models.CharField(max_length=12, choices=SituacaoPost.choices, default=SituacaoPost.RASCUNHO)
    autor = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    publicado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["agendado_para"]
        indexes = [models.Index(fields=["empresa", "agendado_para"])]

    @property
    def editavel(self) -> bool:
        return self.situacao in (SituacaoPost.RASCUNHO, SituacaoPost.AGENDADO, SituacaoPost.FALHOU)


class PostMidia(models.Model):
    id = _id()
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="midias")
    arquivo = models.CharField(max_length=64, unique=True)  # nome aleatório em UPLOAD_DIR/marketing-posts
    nome = models.CharField(max_length=200)
    mime = models.CharField(max_length=100)
    tamanho = models.IntegerField(default=0)
    ordem = models.IntegerField(default=0)

    class Meta:
        ordering = ["ordem"]

    @property
    def video(self) -> bool:
        return self.mime.startswith("video/")


class PostDestino(models.Model):
    """Uma rede de uma página: o mesmo post vai para o Facebook e o Instagram como publicações separadas."""

    id = _id()
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="destinos")
    conta = models.ForeignKey("conversas.ContaSocial", null=True, on_delete=models.SET_NULL, related_name="+")
    conta_rede = models.ForeignKey("conversas.ContaRede", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    rede = models.CharField(max_length=10)  # facebook | instagram | linkedin | youtube | ...
    nome = models.CharField(max_length=200, blank=True, default="")  # página ou @ (fica se a conta sair)
    situacao = models.CharField(max_length=12, blank=True, default="")  # "", processando, publicado, falhou
    etapa = models.JSONField(default=dict, blank=True)  # contêiner do Instagram em processamento
    publicado_id = models.CharField(max_length=300, blank=True, default="")
    link = models.CharField(max_length=300, blank=True, default="")
    erro = models.CharField(max_length=300, blank=True, default="")
    publicado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["rede", "nome"]

    @property
    def rede_nome(self) -> str:
        from conversas.models import NOMES_REDES

        return NOMES_REDES.get(self.rede, self.rede)

    @property
    def chave(self) -> str:
        return f"r{self.conta_rede_id}" if self.conta_rede_id else f"{self.conta_id}:{self.rede}"


class Pauta(models.Model):
    """Ideia de conteúdo no calendário editorial (antes de virar post ou campanha)."""

    class Canal(models.TextChoices):
        REDES = "redes", "Redes sociais"
        EMAIL = "email", "E-mail"
        BLOG = "blog", "Blog / site"
        VIDEO = "video", "Vídeo"
        EVENTO = "evento", "Evento / live"
        OUTRO = "outro", "Outro"

    class Situacao(models.TextChoices):
        IDEIA = "ideia", "Ideia"
        PRODUCAO = "producao", "Em produção"
        PRONTA = "pronta", "Pronta"
        PUBLICADA = "publicada", "Publicada"

    id = _id()
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="+")
    dia = models.DateField()
    titulo = models.CharField(max_length=160)
    canal = models.CharField(max_length=10, choices=Canal.choices, default=Canal.REDES)
    situacao = models.CharField(max_length=10, choices=Situacao.choices, default=Situacao.IDEIA)
    responsavel = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    notas = models.TextField(blank=True, default="")
    criado_por = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["dia", "criado_em"]
        indexes = [models.Index(fields=["empresa", "dia"])]


class AjustesPontuacao(models.Model):
    """Pesos da pontuação de leads da empresa (padrão em marketing.pontuacao.PESOS)."""

    empresa = models.OneToOneField(Empresa, primary_key=True, on_delete=models.CASCADE, related_name="+")
    pesos = models.JSONField(default=dict, blank=True)
    janela_dias = models.PositiveSmallIntegerField(default=30)
    quente = models.PositiveSmallIntegerField(default=50)
    morno = models.PositiveSmallIntegerField(default=20)
    atualizado_em = models.DateTimeField(auto_now=True)
