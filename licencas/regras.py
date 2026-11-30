"""Regras de situação e de quando notificar."""
from datetime import date

from . import config


def dias_para_vencer(vencimento: str | None, hoje: date) -> int | None:
    if not vencimento:
        return None
    return (date.fromisoformat(vencimento) - hoje).days


def situacao(vencimento: str | None, hoje: date, ativo: int = 1) -> str:
    if not ativo:
        return "INATIVA"
    d = dias_para_vencer(vencimento, hoje)
    if d is None:
        return "SEM DATA"
    if d < 0:
        return "VENCIDA"
    if d <= 7:
        return "CRÍTICO"
    if d <= 30:
        return "ATENÇÃO"
    return "OK"


def marco_atual(vencimento: str | None, hoje: date, marcos: list[int] | None = None) -> str | None:
    """Qual aviso vale hoje para esta licença (ou None se nenhum).

    - Entre 30 e 0 dias: o menor marco já alcançado (30, 15, 7, 3, 0). Assim, se o
      sistema ficou sem rodar alguns dias, envia só o aviso mais recente.
    - Depois do vencimento: um aviso por dia ('vencida:AAAA-MM-DD') até dar baixa.
    """
    marcos = marcos or config.MARCOS_DIAS
    d = dias_para_vencer(vencimento, hoje)
    if d is None or d > max(marcos):
        return None
    if d < 0:
        return f"vencida:{hoje.isoformat()}"
    return str(min(m for m in marcos if d <= m))
