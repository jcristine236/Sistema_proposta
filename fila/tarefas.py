"""API da fila: registrar tarefas e enfileirar trabalho.

    from fila.tarefas import tarefa, periodica, enfileirar

    @tarefa("email.enviar_campanha")
    def enviar(trabalho, campanha_id):
        ...

    enfileirar("email.enviar_campanha", empresa=empresa, campanha_id=c.id)

    @periodica("cadencias.avancar", a_cada=timedelta(minutes=1))
    def avancar(trabalho):
        ...

Regras:
- A função recebe o `Trabalho` e os argumentos (JSON) como palavras-chave.
- Deve poder rodar de novo sem estrago (idempotente): uma falha reenfileira com espera crescente.
- Erro definitivo (dado inválido, registro apagado): levante `Desistir` para não tentar de novo.
- Tarefas de módulos só rodam se o módulo estiver ligado na empresa do trabalho.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

log = logging.getLogger("fila")


class Desistir(Exception):
    """Erro que não adianta tentar de novo."""


@dataclass
class Registro:
    nome: str
    funcao: object
    modulo: str | None
    max_tentativas: int
    prioridade: int


@dataclass
class RegistroPeriodico:
    nome: str
    a_cada: timedelta


_TAREFAS: dict[str, Registro] = {}
_PERIODICAS: dict[str, RegistroPeriodico] = {}


def tarefa(nome: str, modulo: str | None = None, max_tentativas: int = 5, prioridade: int = 100):
    def registrar(funcao):
        _TAREFAS[nome] = Registro(nome, funcao, modulo, max_tentativas, prioridade)
        return funcao

    return registrar


def periodica(nome: str, a_cada: timedelta, modulo: str | None = None, prioridade: int = 50):
    """Tarefa sem argumentos que roda sozinha a cada intervalo (sem empresa: percorre as que precisa)."""

    def registrar(funcao):
        tarefa(nome, modulo=modulo, max_tentativas=1, prioridade=prioridade)(funcao)
        _PERIODICAS[nome] = RegistroPeriodico(nome, a_cada)
        return funcao

    return registrar


def registro(nome: str) -> Registro | None:
    return _TAREFAS.get(nome)


def periodicas() -> dict[str, RegistroPeriodico]:
    return _PERIODICAS


def enfileirar(nome: str, empresa=None, executar_em: datetime | None = None, chave: str | None = None,
               prioridade: int | None = None, **args):
    """Põe um trabalho na fila. Com `chave`, não duplica um trabalho igual ainda pendente
    (devolve o que já está na fila). Dentro de uma transação, só vale se ela for confirmada."""
    from fila.models import Trabalho

    reg = _TAREFAS.get(nome)
    if reg is None:
        raise ValueError(f"tarefa não registrada: {nome}")
    dados = {"nome": nome, "args": args, "empresa": empresa, "chave": chave,
             "executar_em": executar_em or timezone.now(), "max_tentativas": reg.max_tentativas,
             "prioridade": reg.prioridade if prioridade is None else prioridade}
    if chave:
        try:
            with transaction.atomic():
                return Trabalho.objects.create(**dados)
        except IntegrityError:
            return Trabalho.objects.filter(chave=chave, estado__in=["pendente", "executando"]).first()
    return Trabalho.objects.create(**dados)


def espera_apos_falha(tentativa: int) -> timedelta:
    """1, 4, 16, 64 minutos... até 6 horas."""
    return timedelta(minutes=min(4 ** max(tentativa - 1, 0), 360))
