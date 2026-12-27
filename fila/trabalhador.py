"""Executa a fila: pega trabalhos vencidos, roda e registra o resultado."""

import logging
import os
import socket
import traceback
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from fila import tarefas as reg
from fila.models import Estado, Periodica, Trabalho

log = logging.getLogger("fila")
TRAVADO_APOS = timedelta(minutes=30)  # trabalho "executando" há mais tempo que isso: o processo morreu


def ident() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"[:80]


def agendar_periodicas(agora=None) -> int:
    """Enfileira as tarefas periódicas que venceram. Seguro com vários trabalhadores."""
    agora = agora or timezone.now()
    n = 0
    for nome, p in reg.periodicas().items():
        with transaction.atomic():
            atual, criado = Periodica.objects.select_for_update().get_or_create(nome=nome, defaults={"ultima": agora})
            if not criado and atual.ultima + p.a_cada > agora:
                continue
            atual.ultima = agora
            atual.save(update_fields=["ultima"])
            reg.enfileirar(nome, chave=f"periodica:{nome}")
            n += 1
    return n


def destravar(agora=None) -> int:
    """Devolve à fila trabalhos presos em 'executando' (o processo caiu no meio)."""
    agora = agora or timezone.now()
    return Trabalho.objects.filter(estado=Estado.EXECUTANDO, iniciado_em__lt=agora - TRAVADO_APOS).update(
        estado=Estado.PENDENTE, executar_em=agora, erro="O trabalhador parou no meio; reenfileirado.")


def pegar(agora=None) -> Trabalho | None:
    agora = agora or timezone.now()
    with transaction.atomic():
        t = (Trabalho.objects.select_for_update(skip_locked=True)
             .filter(estado=Estado.PENDENTE, executar_em__lte=agora)
             .order_by("prioridade", "executar_em").first())
        if t is None:
            return None
        t.estado, t.iniciado_em, t.trabalhador = Estado.EXECUTANDO, agora, ident()
        t.tentativas += 1
        t.save(update_fields=["estado", "iniciado_em", "trabalhador", "tentativas"])
        return t


def _modulo_ligado(t: Trabalho, modulo: str | None) -> bool:
    if not modulo or t.empresa_id is None:
        return True
    from nucleo.modulos import ligado

    return ligado(t.empresa, modulo)


def executar(t: Trabalho) -> None:
    r = reg.registro(t.nome)
    agora = timezone.now
    try:
        if r is None:
            raise reg.Desistir(f"tarefa não registrada: {t.nome}")
        if not _modulo_ligado(t, r.modulo):
            t.estado, t.erro, t.concluido_em = Estado.CANCELADO, f"Módulo {r.modulo} desligado na empresa.", agora()
        else:
            resultado = r.funcao(t, **(t.args or {}))
            t.estado, t.erro, t.concluido_em = Estado.FEITO, "", agora()
            t.resultado = resultado if isinstance(resultado, (dict, list, str, int, float, bool)) else None
    except reg.Desistir as e:
        t.estado, t.erro, t.concluido_em = Estado.FALHOU, str(e)[:2000], agora()
    except Exception:  # noqa: BLE001 — qualquer erro da tarefa vira nova tentativa
        log.exception("[fila] %s falhou (tentativa %s)", t.nome, t.tentativas)
        t.erro = traceback.format_exc()[-4000:]
        if t.tentativas >= t.max_tentativas:
            t.estado, t.concluido_em = Estado.FALHOU, agora()
        else:
            t.estado, t.executar_em = Estado.PENDENTE, agora() + reg.espera_apos_falha(t.tentativas)
    t.save(update_fields=["estado", "erro", "concluido_em", "resultado", "executar_em"])


def ciclo(limite: int = 50) -> int:
    """Uma passada: periódicas, destravar e até `limite` trabalhos. Devolve quantos rodou."""
    agendar_periodicas()
    destravar()
    feitos = 0
    while feitos < limite:
        t = pegar()
        if t is None:
            break
        executar(t)
        feitos += 1
    return feitos


def limpar(dias: int = 30) -> int:
    """Apaga trabalhos concluídos/cancelados antigos (falhas ficam para análise)."""
    corte = timezone.now() - timedelta(days=dias)
    n, _ = Trabalho.objects.filter(estado__in=[Estado.FEITO, Estado.CANCELADO], concluido_em__lt=corte).delete()
    return n


@reg.periodica("fila.limpar", a_cada=timedelta(hours=24))
def _limpar(trabalho):
    return {"apagados": limpar()}
