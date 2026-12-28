"""Tarefas do assistente: a varredura que acha leads parados (e leads esperando resposta) e a geração."""

import logging
from datetime import timedelta

from fila.tarefas import enfileirar, periodica, tarefa

log = logging.getLogger(__name__)


@periodica("assistente.varrer", a_cada=timedelta(minutes=15), modulo="assistente")
def varrer(trabalho=None):
    from assistente import ia, servicos
    from nucleo.models import Empresa
    from nucleo.modulos import ligado

    servicos.vencer_superadas()
    servicos.medir()
    if not ia.configurada():
        return
    for empresa in Empresa.objects.all():
        if not ligado(empresa, "assistente") or servicos.disponivel(empresa):
            continue
        for conversa, tipo in servicos.candidatas(empresa):
            enfileirar("assistente.sugerir", empresa=empresa, chave=f"ia:{conversa.id}:{tipo}:{int(conversa.ultima_em.timestamp())}",
                       conversa_id=conversa.id, tipo=tipo)


@tarefa("assistente.sugerir", modulo="assistente", max_tentativas=2, prioridade=120)
def sugerir(trabalho, conversa_id, tipo):
    from assistente import ia, servicos
    from conversas.models import Conversa

    c = Conversa.objects.filter(empresa=trabalho.empresa, id=conversa_id).select_related(
        "contato", "pessoa", "pessoa__organizacao", "responsavel").first()
    if c is None:
        return
    try:
        servicos.gerar(c, tipo)
    except ia.ErroIA as e:
        log.info("Assistente: sem sugestão para %s: %s", conversa_id, e)
