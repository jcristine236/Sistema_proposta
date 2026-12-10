"""Barramento de eventos entre módulos.

Um módulo nunca importa models de outro. Quando algo acontece (ex.: proposta aceita), o
módulo dono publica um evento; os módulos interessados escutam e reagem nos próprios dados.

    # propostas
    publicar("propostas.aceita", empresa, proposta_id=p.id, contato_id=..., valor=...)

    # comercial/eventos.py
    @escutar("propostas.aceita", modulo="comercial")
    def ganhar_negocio(empresa, proposta_id, **dados): ...

Regras:
- o ouvinte só roda se o módulo dele estiver ligado na empresa;
- cada ouvinte roda num savepoint: se ele falhar, o erro vai pro log e não desfaz
  a ação de quem publicou nem impede os outros ouvintes;
- os dados do evento são IDs e valores simples (nada de objetos de model).
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

from django.db import transaction

from nucleo.modulos import ligado

log = logging.getLogger(__name__)


@dataclass
class Ouvinte:
    funcao: Callable
    modulo: str


OUVINTES: dict[str, list[Ouvinte]] = defaultdict(list)


def escutar(evento: str, modulo: str):
    """Decorador: registra `funcao(empresa, **dados)` como ouvinte de `evento`."""

    def decorador(funcao):
        if not any(o.funcao is funcao for o in OUVINTES[evento]):
            OUVINTES[evento].append(Ouvinte(funcao, modulo))
        return funcao

    return decorador


def publicar(evento: str, empresa, **dados) -> int:
    """Chama os ouvintes do evento. Devolve quantos rodaram sem erro."""
    ok = 0
    for ouvinte in list(OUVINTES.get(evento, ())):
        if not ligado(empresa, ouvinte.modulo):
            continue
        try:
            with transaction.atomic():
                ouvinte.funcao(empresa, **dados)
            ok += 1
        except Exception:
            log.exception("Ouvinte %s.%s falhou no evento %s", ouvinte.modulo,
                          getattr(ouvinte.funcao, "__name__", "?"), evento)
    return ok


# ---- Consultas entre módulos ---------------------------------------------------------
# Leitura de dados de outro módulo sem importar models dele. O módulo dono registra um
# fornecedor; quem consulta recebe [] se o módulo dono estiver desligado na empresa.
#
#     @fornecer("catalogo.produtos", modulo="propostas")
#     def produtos(empresa): return [{"id": ..., "nome": ..., "preco": ..., "recorrencia": ...}]
#
#     consultar("catalogo.produtos", empresa)

FORNECEDORES: dict[str, Ouvinte] = {}


def fornecer(nome: str, modulo: str):
    def decorador(funcao):
        FORNECEDORES[nome] = Ouvinte(funcao, modulo)
        return funcao

    return decorador


def consultar(nome: str, empresa, padrao=None, **parametros):
    f = FORNECEDORES.get(nome)
    if f is None or not ligado(empresa, f.modulo):
        return [] if padrao is None else padrao
    return f.funcao(empresa, **parametros)
