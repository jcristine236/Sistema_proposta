"""Regras de aviso e envio do e-mail diário."""
import calendar
from datetime import date

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string

from .models import Licenca, Notificacao, hoje


def somar_meses(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    a, m = d.year + m // 12, m % 12 + 1
    return date(a, m, min(d.day, calendar.monthrange(a, m)[1]))


def marco_atual(vencimento: date | None, ref: date, marcos: list[int] | None = None) -> str | None:
    """Qual aviso vale hoje para um vencimento (ou None).

    - Entre 30 e 0 dias: o menor marco já alcançado (30, 15, 7, 3, 0). Se o agendamento
      falhar alguns dias, envia só o aviso mais recente.
    - Depois do vencimento: um aviso por dia ('vencida:AAAA-MM-DD') até dar baixa.
    """
    marcos = marcos or settings.LICENCAS_MARCOS_DIAS
    if not vencimento:
        return None
    d = (vencimento - ref).days
    if d > max(marcos):
        return None
    if d < 0:
        return f"vencida:{ref.isoformat()}"
    return str(min(m for m in marcos if d <= m))


def avisos_pendentes(ref: date | None = None) -> list[Licenca]:
    ref = ref or hoje()
    out = []
    qs = (Licenca.objects.filter(ativo=True, vencimento__isnull=False)
          .select_related("cliente", "tipo").order_by("vencimento", "cliente__nome"))
    enviados = set(Notificacao.objects.filter(licenca__in=qs).values_list("licenca_id", "vencimento", "marco"))
    for lic in qs:
        marco = marco_atual(lic.vencimento, ref)
        if marco and (lic.id, lic.vencimento, marco) not in enviados:
            lic.marco = marco
            lic.dias_ref = (lic.vencimento - ref).days
            out.append(lic)
    return out


GRUPOS = [
    ("Vencidas — aguardando baixa", "#dc3c3d", lambda d: d < 0),
    ("Vencem hoje", "#dc3c3d", lambda d: d == 0),
    ("Vencem em até 3 dias", "#f18a59", lambda d: 1 <= d <= 3),
    ("Vencem em até 7 dias", "#f18a59", lambda d: 4 <= d <= 7),
    ("Vencem em até 15 dias", "#fbb315", lambda d: 8 <= d <= 15),
    ("Vencem em até 30 dias", "#257de0", lambda d: 16 <= d <= 30),
]


def montar_email(itens: list[Licenca], ref: date, chaves=None) -> tuple[str, str, str]:
    chaves = chaves or []
    vencidas = sum(1 for i in itens if i.dias_ref < 0) + sum(1 for c in chaves if c.dias_ref < 0)
    a_vencer = len(itens) + len(chaves) - vencidas
    partes = []
    if a_vencer:
        partes.append(f"{a_vencer} a vencer")
    if vencidas:
        partes.append(f"{vencidas} vencida(s)")
    assunto = f"[Licenças] {' e '.join(partes)} — {ref:%d/%m/%Y}"
    grupos = []
    for titulo, cor, cond in GRUPOS:
        g = [i for i in itens if cond(i.dias_ref)]
        if g:
            grupos.append({"titulo": titulo, "cor": cor, "itens": g})
    ctx = {"grupos": grupos, "ref": ref, "app_url": settings.LICENCAS_APP_URL, "total": len(itens) + len(chaves),
           "chaves": chaves}
    return (assunto, render_to_string("licencas/email/aviso.txt", ctx),
            render_to_string("licencas/email/aviso.html", ctx))


def enviar(assunto: str, texto: str, html: str | None = None) -> None:
    para = settings.LICENCAS_NOTIFICAR_PARA
    if not para:
        raise RuntimeError("Configure NOTIFICAR_PARA no arquivo .env")
    msg = EmailMultiAlternatives(assunto, texto, settings.DEFAULT_FROM_EMAIL, para)
    if html:
        msg.attach_alternative(html, "text/html")
    msg.send()


def executar_avisos(ref: date | None = None, simular: bool = False) -> tuple[int, str | None, str | None]:
    """Envia o e-mail do dia. Retorna (qtde de licenças, assunto, html)."""
    from estoque import servicos as estoque_servicos  # import tardio: estoque depende de licencas

    ref = ref or hoje()
    itens = avisos_pendentes(ref)
    chaves = estoque_servicos.avisos_pendentes(ref)
    total = len(itens) + len(chaves)
    if not total:
        return 0, None, None
    assunto, texto, html = montar_email(itens, ref, chaves)
    if simular:
        return total, assunto, html
    enviar(assunto, texto, html)
    with transaction.atomic():
        Notificacao.objects.bulk_create(
            [Notificacao(licenca=i, vencimento=i.vencimento, marco=i.marco) for i in itens],
            ignore_conflicts=True,
        )
        estoque_servicos.registrar_avisos(chaves)
    return total, assunto, html
