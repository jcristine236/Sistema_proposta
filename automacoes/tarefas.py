"""Varredura de hora em hora dos gatilhos de tempo (prazos, negócios parados, propostas sem resposta)."""

import logging
from datetime import timedelta

from fila.tarefas import periodica

log = logging.getLogger(__name__)


@periodica("automacoes.varrer", a_cada=timedelta(hours=1), modulo=None)
def varrer(trabalho=None):
    from automacoes.motor import varrer_empresa
    from automacoes.models import Regra
    from nucleo.models import Empresa
    from nucleo.modulos import ligado

    ids = Regra.objects.filter(ativa=True).values_list("empresa_id", flat=True).distinct()
    for empresa in Empresa.objects.filter(id__in=ids, ativo=True):
        if not ligado(empresa, "automacoes"):
            continue
        try:
            varrer_empresa(empresa)
        except Exception:
            log.exception("Varredura de automações falhou na empresa %s", empresa.pk)
