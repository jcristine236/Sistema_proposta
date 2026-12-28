"""Ritmo de envio por caixa nas cadências: limite por dia, intervalo aleatório entre e-mails e pausa
automática quando muitos e-mails voltam. Rajadas e devoluções são o que mais derruba a reputação."""

import random
from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from marketing.models import CaixaEnvio, ConfigEnvio, Envio, EstadoEnvio

LIMITE_DEVOLUCAO = 0.05  # acima de 5% de devolução nos últimos 30 dias, a caixa para
MINIMO_PARA_AVALIAR = 20


def reservar(empresa, caixa: str, cadencia, config: ConfigEnvio | None) -> datetime | None:
    """Próximo horário livre para esta caixa mandar um e-mail. None = caixa pausada."""
    from marketing.cadencias import ajustar

    limite = max((config.limite_diario_caixa if config else 40) or 40, 1)
    minimo = (config.intervalo_min_seg if config else 90) or 0
    maximo = max((config.intervalo_max_seg if config else 300) or 0, minimo)
    CaixaEnvio.objects.get_or_create(empresa=empresa, email=caixa)
    with transaction.atomic():
        c = CaixaEnvio.objects.select_for_update().get(empresa=empresa, email=caixa)
        if c.pausada_motivo:
            return None
        agora = timezone.now()
        slot = ajustar(max(agora, c.proximo_livre_em or agora), cadencia)
        dia = timezone.localtime(slot).date()
        if c.dia != dia:
            c.dia, c.enviados_no_dia = dia, 0
        if c.enviados_no_dia >= limite:
            amanha = timezone.make_aware(datetime.combine(dia + timedelta(days=1), time(cadencia.hora_inicio)))
            slot = ajustar(amanha, cadencia)
            c.dia, c.enviados_no_dia = timezone.localtime(slot).date(), 0
        c.enviados_no_dia += 1
        c.proximo_livre_em = slot + timedelta(seconds=random.randint(minimo, maximo))
        c.save(update_fields=["dia", "enviados_no_dia", "proximo_livre_em"])
    return slot


def saude(empresa, caixa: str) -> dict:
    desde = timezone.now() - timedelta(days=30)
    base = Envio.objects.filter(empresa=empresa, caixa=caixa, enviado_em__gte=desde)
    enviados = base.exclude(estado=EstadoEnvio.FILA).count()
    devolvidos = base.filter(estado=EstadoEnvio.DEVOLVIDO).count()
    respostas = base.filter(respondido_em__isnull=False).count()
    return {"enviados": enviados, "devolvidos": devolvidos, "respostas": respostas,
            "taxa_devolucao": round(100 * devolvidos / enviados, 1) if enviados else 0,
            "taxa_resposta": round(100 * respostas / enviados, 1) if enviados else 0}


def conferir(empresa, caixa: str) -> bool:
    """Pausa a caixa se a devolução passou do limite. Devolve True se pausou agora."""
    if not caixa:
        return False
    s = saude(empresa, caixa)
    if s["enviados"] >= MINIMO_PARA_AVALIAR and s["devolvidos"] / s["enviados"] > LIMITE_DEVOLUCAO:
        motivo = (f"{s['taxa_devolucao']}% dos e-mails voltaram nos últimos 30 dias. Limpe os e-mails ruins "
                  f"antes de retomar, para proteger o domínio.")
        return CaixaEnvio.objects.filter(empresa=empresa, email=caixa, pausada_motivo="").update(pausada_motivo=motivo) > 0
    return False
