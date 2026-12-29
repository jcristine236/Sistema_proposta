"""Calendários externos: o feed iCal do CRM (sai para Google, Outlook e Apple), a leitura do calendário do
usuário (entra como "ocupado" no Meu dia) e o envio direto ao Outlook pelo Microsoft 365 da empresa."""

import logging
import secrets
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone

from django.db.models import Q
from django.utils import timezone

from agenda.models import Calendario, Compromisso, EventoExterno, Tarefa

log = logging.getLogger(__name__)

PROVEDORES = {
    "google": {
        "nome": "Google Agenda",
        "levar": ["Abra o Google Agenda no computador.", "Em “Outras agendas”, clique em + → “Do URL”.",
                  "Cole o endereço do CRM e clique em “Adicionar agenda”. O Google atualiza algumas vezes por dia."],
        "trazer": ["No Google Agenda, abra Configurações → a sua agenda → “Integrar agenda”.",
                   "Copie o “Endereço secreto no formato iCal” e cole aqui."],
    },
    "microsoft": {
        "nome": "Outlook / Microsoft 365",
        "levar": ["No Outlook na web, vá em Calendário → Adicionar calendário → “Assinar da Web”.",
                  "Cole o endereço do CRM, dê um nome e importe. O Outlook atualiza a cada poucas horas."],
        "trazer": ["No Outlook na web: Configurações → Calendário → Calendários compartilhados → “Publicar um "
                   "calendário”.", "Escolha “Pode exibir todos os detalhes”, publique e copie o link ICS."],
    },
    "apple": {
        "nome": "Apple (iCloud / Calendário do Mac e iPhone)",
        "levar": ["No Mac: app Calendário → Arquivo → Nova Assinatura de Calendário.",
                  "No iPhone: Ajustes → Calendário → Contas → Adicionar Conta → Outra → Adicionar Calendário "
                  "Assinado.", "Cole o endereço do CRM."],
        "trazer": ["Em icloud.com/calendar, clique no ícone de compartilhar ao lado da agenda.",
                   "Marque “Calendário público”, copie o link (webcal://...) e cole aqui."],
    },
    "outro": {
        "nome": "Outro (qualquer calendário com iCal)",
        "levar": ["Procure a opção “assinar calendário por URL” ou “adicionar por endereço” e cole o endereço do CRM."],
        "trazer": ["Procure o “endereço iCal / ICS” da sua agenda e cole aqui."],
    },
}


def novo_token() -> str:
    return secrets.token_urlsafe(32)


def do_usuario(empresa, usuario, criar: bool = False):
    c = Calendario.objects.filter(empresa=empresa, usuario=usuario).first()
    if c is None and criar:
        c = Calendario.objects.create(empresa=empresa, usuario=usuario, token=novo_token())
    return c


# ---- Saída: feed iCal ---------------------------------------------------------------------------

def feed(cal: Calendario, base_url: str = "") -> bytes:
    """Compromissos (do responsável ou como participante) e tarefas em aberto do usuário."""
    from icalendar import Calendar, Event

    agora = timezone.now()
    ics = Calendar()
    ics.add("prodid", "-//CRM//Agenda//PT-BR")
    ics.add("version", "2.0")
    ics.add("x-wr-calname", f"CRM · {cal.empresa.nome}")
    ics.add("refresh-interval;value=duration", "PT1H")
    comps = (Compromisso.objects.filter(Q(responsavel=cal.usuario) | Q(participantes=cal.usuario), empresa=cal.empresa,
                                        cancelado=False, inicio__gte=agora - timedelta(days=30),
                                        inicio__lte=agora + timedelta(days=365)).distinct()[:1000])
    for c in comps:
        e = Event()
        e.add("uid", f"compromisso-{c.id}@crm")
        e.add("summary", c.titulo)
        e.add("dtstart", c.inicio)
        e.add("dtend", c.inicio + timedelta(minutes=c.duracao_min or 60))
        e.add("dtstamp", agora)
        if c.local:
            e.add("location", c.local)
        descricao = "\n".join(x for x in (c.notas[:1000], c.link) if x)
        if descricao:
            e.add("description", descricao)
        ics.add_component(e)
    for t in Tarefa.objects.filter(empresa=cal.empresa, responsavel=cal.usuario, concluida_em__isnull=True,
                                   prazo__gte=agora - timedelta(days=30))[:1000]:
        e = Event()
        e.add("uid", f"tarefa-{t.id}@crm")
        e.add("summary", f"☐ {t.titulo}")
        if t.dia_todo:
            dia = timezone.localtime(t.prazo).date()
            e.add("dtstart", dia)
            e.add("dtend", dia + timedelta(days=1))
        else:
            e.add("dtstart", t.prazo)
            e.add("dtend", t.prazo + timedelta(minutes=30))
        e.add("dtstamp", agora)
        if base_url:
            e.add("url", f"{base_url}/admin/meu-dia")
        ics.add_component(e)
    return ics.to_ical()


# ---- Entrada: calendário do usuário --------------------------------------------------------------

def _url(texto: str) -> str:
    texto = (texto or "").strip()
    if texto.lower().startswith("webcal://"):
        texto = "https://" + texto[9:]
    return texto


def _quando(valor, fim=False):
    """(datetime aware, dia_todo)."""
    if isinstance(valor, datetime):
        return (valor if timezone.is_aware(valor) else timezone.make_aware(valor)), False
    if isinstance(valor, date):
        return timezone.make_aware(datetime.combine(valor, time.min)), True
    raise ValueError("data inválida")


def importar(cal: Calendario, url: str, limite: int = 2000) -> int:
    """Lê o calendário (próximos 60 dias, recorrências abertas) e troca os eventos guardados. Devolve quantos."""
    import recurring_ical_events
    from icalendar import Calendar

    from nucleo.rede import baixar

    bruto = baixar(_url(url), maximo=5_000_000, aceitar="text/calendar, text/plain, */*")
    ics = Calendar.from_ical(bruto)
    inicio = timezone.now() - timedelta(days=1)
    fim = timezone.now() + timedelta(days=60)
    novos = []
    for ev in recurring_ical_events.of(ics).between(inicio, fim):
        if len(novos) >= limite:
            break
        try:
            ini, dia_todo = _quando(ev.decoded("dtstart"))
            termino = _quando(ev.decoded("dtend"))[0] if ev.get("dtend") else ini + (
                timedelta(days=1) if dia_todo else timedelta(hours=1))
        except (KeyError, ValueError):
            continue
        if str(ev.get("transp", "")).upper() == "TRANSPARENT" or str(ev.get("status", "")).upper() == "CANCELLED":
            continue
        uid = str(ev.get("uid", ""))[:200]
        if uid.endswith("@crm"):  # o próprio feed do CRM assinado de volta: não duplica
            continue
        novos.append(EventoExterno(empresa=cal.empresa, usuario=cal.usuario, calendario=cal,
                                   uid=f"{uid}:{ini.isoformat()}"[:250], titulo=str(ev.get("summary", "Ocupado"))[:200] or "Ocupado",
                                   inicio=ini, fim=termino, dia_todo=dia_todo))
    EventoExterno.objects.filter(calendario=cal).delete()
    EventoExterno.objects.bulk_create(novos)
    cal.ultima_leitura_em, cal.eventos_lidos, cal.erro = timezone.now(), len(novos), ""
    cal.save(update_fields=["ultima_leitura_em", "eventos_lidos", "erro"])
    return len(novos)


def ocupados(empresa, usuario, inicio, fim):
    return list(EventoExterno.objects.filter(empresa=empresa, usuario=usuario, inicio__lt=fim, fim__gt=inicio))


# ---- Microsoft 365: direto no Outlook ------------------------------------------------------------

def _evento_graph(c: Compromisso) -> dict:
    fim = c.inicio + timedelta(minutes=c.duracao_min or 60)
    corpo = {"subject": c.titulo, "start": {"dateTime": c.inicio.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                                            "timeZone": "UTC"},
             "end": {"dateTime": fim.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"},
             "body": {"contentType": "text", "content": "\n".join(x for x in (c.notas[:2000], c.link) if x)}}
    if c.local:
        corpo["location"] = {"displayName": c.local[:200]}
    return corpo


def quer_m365(c: Compromisso) -> bool:
    from integracoes import microsoft

    cal = Calendario.objects.filter(empresa=c.empresa, usuario=c.responsavel, enviar_m365=True).first()
    return bool(cal) and microsoft.configurado(c.empresa)


def sincronizar_m365(c: Compromisso) -> None:
    """Cria, atualiza ou apaga o evento no Outlook do responsável. Erros sobem (a fila tenta de novo)."""
    from integracoes import microsoft

    caixa = c.responsavel.email.strip().lower()
    base = f"/users/{microsoft._caixa(caixa)}/events"
    if c.cancelado:
        if c.externo_id:
            microsoft.chamar(c.empresa, "DELETE", f"{base}/{c.externo_id}")
            Compromisso.objects.filter(pk=c.pk).update(externo_id="")
        return
    if c.externo_id:
        microsoft.chamar(c.empresa, "PATCH", f"{base}/{c.externo_id}", _evento_graph(c))
        return
    r = microsoft.chamar(c.empresa, "POST", base, _evento_graph(c)) or {}
    if r.get("id"):
        Compromisso.objects.filter(pk=c.pk).update(externo_id=r["id"][:250])
