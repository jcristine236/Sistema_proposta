"""Datas e regras de prazo compartilhadas por todos os módulos."""
import calendar
from datetime import date

from django.utils import timezone

MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def hoje() -> date:
    return timezone.localdate()


def somar_meses(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    a, m = d.year + m // 12, m % 12 + 1
    return date(a, m, min(d.day, calendar.monthrange(a, m)[1]))


def marco_atual(vencimento: date | None, ref: date, marcos: list[int]) -> str | None:
    """Qual aviso vale hoje para um vencimento (ou None).

    - Entre o maior marco e 0 dias: o menor marco já alcançado (ex.: 30, 15, 7, 3, 0). Se o
      agendamento falhar alguns dias, vai só o aviso mais recente.
    - Depois do vencimento: um aviso por dia ('vencida:AAAA-MM-DD') até dar baixa.
    """
    if not vencimento or not marcos:
        return None
    d = (vencimento - ref).days
    if d > max(marcos):
        return None
    if d < 0:
        return f"vencida:{ref.isoformat()}"
    return str(min(m for m in marcos if d <= m))


def texto_dias(dias: int | None) -> str:
    if dias is None:
        return "—"
    if dias < 0:
        return f"{-dias} dia{'s' if dias != -1 else ''} atrás"
    if dias == 0:
        return "hoje"
    return f"em {dias} dia{'s' if dias != 1 else ''}"
