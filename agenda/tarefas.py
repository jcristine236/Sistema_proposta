"""Trabalhos em segundo plano dos calendários externos."""

from datetime import timedelta

from fila.tarefas import Desistir, enfileirar, periodica, tarefa


@tarefa("agenda.outlook", modulo="agenda", max_tentativas=4)
def enviar_outlook(trabalho, compromisso_id):
    from agenda.calendario import sincronizar_m365
    from agenda.models import Compromisso

    c = Compromisso.objects.select_related("empresa", "responsavel").filter(
        empresa=trabalho.empresa, pk=compromisso_id).first()
    if c is None or c.responsavel_id is None:
        return {"enviado": False}
    sincronizar_m365(c)
    return {"enviado": True}


@tarefa("agenda.ler_calendario", modulo="agenda", max_tentativas=2)
def ler_calendario(trabalho, calendario_id):
    import urllib.error

    from agenda.calendario import importar
    from agenda.models import Calendario
    from integracoes import cofre
    from nucleo.rede import Bloqueado

    cal = Calendario.objects.select_related("empresa", "usuario").filter(
        empresa=trabalho.empresa, pk=calendario_id, importar=True).first()
    if cal is None:
        return {"eventos": 0}
    url = (cofre.ler(cal.empresa, cal.chave_cofre) or {}).get("url", "")
    if not url:
        raise Desistir("Sem endereço do calendário")
    try:
        return {"eventos": importar(cal, url)}
    except (Bloqueado, urllib.error.URLError, OSError, ValueError) as e:
        cal.erro = f"Não foi possível ler o calendário: {str(e)[:200] or type(e).__name__}"
        cal.save(update_fields=["erro"])
        raise Desistir(cal.erro)


@periodica("agenda.ler_calendarios", a_cada=timedelta(minutes=30), modulo=None)
def ler_calendarios(trabalho):
    from agenda.models import Calendario
    from nucleo.modulos import ligado

    n = 0
    for cal in Calendario.objects.filter(importar=True, usuario__ativo=True).select_related("empresa"):
        if ligado(cal.empresa, "agenda"):
            enfileirar("agenda.ler_calendario", empresa=cal.empresa, chave=f"ler-cal:{cal.id}", calendario_id=cal.id)
            n += 1
    return {"calendarios": n}


def depois_de_mudar(c) -> None:
    """Chame depois de criar, alterar ou cancelar um compromisso: manda para o Outlook, se o dono pediu."""
    from agenda.calendario import quer_m365

    if c.responsavel_id and (c.externo_id or quer_m365(c)):
        enfileirar("agenda.outlook", empresa=c.empresa, chave=f"outlook:{c.pk}", compromisso_id=c.pk)
