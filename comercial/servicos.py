"""Regras do Comercial: funis de partida, mover negócio entre etapas, valores e sinais do kanban."""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from agenda.models import Tarefa
from comercial.models import Etapa, Funil, MotivoPerda, MudancaEtapa, Negocio, Status, TipoEtapa
from contatos.servicos import registrar_atividade
from nucleo.eventos import publicar

# Paleta das etapas (mesma das etiquetas)
CORES = ["#64748b", "#2563eb", "#0891b2", "#7c3aed", "#db2777", "#ea580c", "#ca8a04", "#16a34a", "#dc2626", "#0d9488"]

# (nome, cor, probabilidade %, tipo, dias para esfriar)
FUNIS_PADRAO = {
    "Vendas e Negociações": [
        ("Novo lead", "#64748b", 10, "aberta", 3),
        ("Qualificação", "#2563eb", 20, "aberta", 5),
        ("Reunião / diagnóstico", "#0891b2", 40, "aberta", 7),
        ("Proposta enviada", "#7c3aed", 60, "aberta", 5),
        ("Negociação", "#ea580c", 80, "aberta", 5),
        ("Ganho", "#16a34a", 100, "ganho", None),
        ("Perdido", "#dc2626", 0, "perdido", None),
    ],
    "Prospecção": [
        ("Lista fria", "#64748b", 5, "aberta", 7),
        ("Primeiro contato", "#2563eb", 10, "aberta", 3),
        ("Conectado", "#0891b2", 20, "aberta", 5),
        ("Qualificado", "#16a34a", 30, "ganho", None),
        ("Descartado", "#dc2626", 0, "perdido", None),
    ],
    "Follow-up": [
        ("Aguardando retorno", "#ca8a04", 30, "aberta", 3),
        ("Retomado", "#2563eb", 50, "aberta", 5),
        ("Reativado", "#16a34a", 100, "ganho", None),
        ("Sem interesse", "#dc2626", 0, "perdido", None),
    ],
}
MOTIVOS_PADRAO = ["Preço", "Escolheu concorrente", "Sem orçamento", "Sem resposta", "Adiou a decisão", "Não era o perfil"]


# Etapas de fábrica que andam sozinhas com eventos das propostas
GATILHOS_PADRAO = {"Proposta enviada": "proposta_enviada"}


@transaction.atomic
def criar_funil(empresa, nome: str, modelo: str | None = None) -> Funil:
    ultimo = Funil.objects.filter(empresa=empresa).order_by("-ordem").first()
    funil = Funil.objects.create(empresa=empresa, nome=nome[:60], ordem=(ultimo.ordem + 1) if ultimo else 0)
    etapas = FUNIS_PADRAO.get(modelo) or [("Nova", CORES[0], 10, "aberta", None), ("Ganho", "#16a34a", 100, "ganho", None),
                                          ("Perdido", "#dc2626", 0, "perdido", None)]
    for i, (n, cor, prob, tipo, dias) in enumerate(etapas):
        Etapa.objects.create(funil=funil, nome=n, cor=cor, probabilidade=prob, tipo=tipo, dias_esfriar=dias, ordem=i,
                             gatilho=GATILHOS_PADRAO.get(n, ""))
    return funil


def garantir_inicio(empresa) -> list[Funil]:
    """Primeiro acesso: cria o funil "Vendas e Negociações" e os motivos de perda padrão."""
    funis = list(Funil.objects.filter(empresa=empresa, ativo=True))
    if not funis and not Funil.objects.filter(empresa=empresa).exists():
        funis = [criar_funil(empresa, "Vendas e Negociações", "Vendas e Negociações")]
    if not MotivoPerda.objects.filter(empresa=empresa).exists():
        MotivoPerda.objects.bulk_create([MotivoPerda(empresa=empresa, nome=m) for m in MOTIVOS_PADRAO])
    return funis


# ---- Campos exigidos por etapa ---------------------------------------------------------

# Campos fixos do negócio que uma etapa pode exigir
CAMPOS_FIXOS = {
    "valor": "Valor (mensal ou único)",
    "contato": "Empresa ou pessoa",
    "previsao_fechamento": "Previsão de fechamento",
    "origem": "Origem",
}


def faltando(negocio: Negocio, etapa: Etapa, defs=None) -> list[str]:
    """Rótulos dos campos exigidos pela etapa que o negócio ainda não tem."""
    rotulos = {c.chave: c.rotulo for c in (defs or [])}
    faltam = []
    for chave in etapa.exige or []:
        if chave == "valor":
            ok = negocio.valor_total > 0
        elif chave == "contato":
            ok = bool(negocio.contato_id or negocio.pessoa_id)
        elif chave in CAMPOS_FIXOS:
            ok = bool(getattr(negocio, chave))
        else:
            ok = (negocio.campos or {}).get(chave) not in (None, "", [])
            if chave not in rotulos:  # campo desativado ou de outro funil: não bloqueia
                continue
        if not ok:
            faltam.append(CAMPOS_FIXOS.get(chave) or rotulos.get(chave, chave))
    return faltam


class MovimentoInvalido(Exception):
    def __init__(self, mensagem, faltam=None, precisa_motivo=False):
        super().__init__(mensagem)
        self.faltam = faltam or []
        self.precisa_motivo = precisa_motivo


@transaction.atomic
def mover(negocio: Negocio, etapa: Etapa, usuario=None, *, motivo: str | None = None, detalhe: str | None = None,
          defs=None, posicao: int | None = None, origem_evento: str | None = None) -> bool:
    """Leva o negócio para `etapa` (de qualquer funil da empresa). Devolve True se mudou de etapa.

    Erros de regra levantam MovimentoInvalido (campos exigidos ou motivo de perda).
    """
    if etapa.funil.empresa_id != negocio.empresa_id:
        raise MovimentoInvalido("Etapa de outra empresa.")
    if posicao is not None:
        negocio.posicao = posicao
    if etapa.id == negocio.etapa_id:
        negocio.save(update_fields=["posicao"])
        return False
    faltam = faltando(negocio, etapa, defs)
    if faltam:
        raise MovimentoInvalido("Preencha antes de mover: " + ", ".join(faltam) + ".", faltam=faltam)
    if etapa.tipo == TipoEtapa.PERDIDO and not (motivo or "").strip():
        raise MovimentoInvalido("Informe o motivo da perda.", precisa_motivo=True)

    agora = timezone.now()
    anterior = negocio.etapa
    MudancaEtapa.objects.create(negocio=negocio, de_etapa=anterior, para_etapa=etapa, de_nome=anterior.nome,
                                para_nome=etapa.nome, usuario=usuario,
                                segundos_na_anterior=int((agora - negocio.etapa_desde).total_seconds()))
    negocio.funil_id = etapa.funil_id
    negocio.etapa = etapa
    negocio.etapa_desde = agora
    negocio.ultima_atividade_em = agora
    status_antes = negocio.status
    if etapa.tipo == TipoEtapa.GANHO:
        negocio.status, negocio.fechado_em, negocio.motivo_perda, negocio.detalhe_perda = Status.GANHO, agora, None, None
    elif etapa.tipo == TipoEtapa.PERDIDO:
        negocio.status, negocio.fechado_em = Status.PERDIDO, agora
        negocio.motivo_perda = motivo.strip()[:80]
        negocio.detalhe_perda = (detalhe or "").strip()[:300] or None
    else:
        negocio.status, negocio.fechado_em, negocio.motivo_perda, negocio.detalhe_perda = Status.ABERTO, None, None, None
    negocio.save()

    titulo = f"Negócio “{negocio.titulo}”: {anterior.nome} → {etapa.nome}"
    if negocio.status == Status.PERDIDO:
        titulo += f" (motivo: {negocio.motivo_perda})"
    registrar_atividade(negocio.empresa, titulo=titulo, tipo="negocio", modulo="comercial", autor=usuario,
                        contato_id=negocio.contato_id, pessoa_id=negocio.pessoa_id, registro_id=negocio.id,
                        link=f"/admin/comercial/negocios/{negocio.id}",
                        texto=f"Automático: {origem_evento}" if origem_evento else "")
    dados = {"negocio_id": negocio.id, "etapa_id": etapa.id, "contato_id": negocio.contato_id,
             "pessoa_id": negocio.pessoa_id, "responsavel_id": negocio.responsavel_id}
    publicar("comercial.etapa_mudou", negocio.empresa, **dados)
    if negocio.status != status_antes and negocio.status in (Status.GANHO, Status.PERDIDO):
        publicar(f"comercial.{negocio.status}", negocio.empresa, **dados)
    return True


def recalcular_valores(negocio: Negocio) -> None:
    """Com itens, valor mensal/único = soma dos itens."""
    itens = list(negocio.itens.all())
    if not itens:
        return
    negocio.valor_mensal = sum((i.total for i in itens if i.recorrencia == "MENSAL"), Decimal("0"))
    negocio.valor_unico = sum((i.total for i in itens if i.recorrencia == "UNICO"), Decimal("0"))
    negocio.save(update_fields=["valor_mensal", "valor_unico", "atualizado_em"])


def tocar(negocio_id: str) -> None:
    """Marca atividade recente (zera o "esfriando")."""
    Negocio.objects.filter(id=negocio_id).update(ultima_atividade_em=timezone.now())


# ---- Sinais do kanban ----------------------------------------------------------------

def com_sinais(qs):
    """Anota `tem_proxima` (tarefa aberta no futuro) e `atrasada` (tarefa aberta vencida)."""
    agora = timezone.now()
    abertas = Tarefa.objects.filter(modulo="comercial", registro_id=OuterRef("id"), concluida_em__isnull=True)
    return qs.annotate(tem_proxima=Exists(abertas.filter(prazo__gte=agora)),
                       atrasada=Exists(abertas.filter(prazo__lt=agora)),
                       hoje=Exists(abertas.filter(prazo__date=timezone.localdate())))


def esfriando(negocio: Negocio, agora=None) -> bool:
    dias = negocio.etapa.dias_esfriar
    if negocio.status != Status.ABERTO or not dias:
        return False
    return (agora or timezone.now()) - negocio.ultima_atividade_em > timedelta(days=dias)


def q_esfriando() -> Q:
    """Filtro SQL equivalente a `esfriando` (para o filtro rápido e o Meu dia)."""
    from django.db.models import DurationField, ExpressionWrapper, F

    limite = ExpressionWrapper(F("etapa__dias_esfriar") * timedelta(days=1), output_field=DurationField())
    return Q(status=Status.ABERTO, etapa__dias_esfriar__isnull=False) & Q(
        ultima_atividade_em__lt=timezone.now() - limite)
