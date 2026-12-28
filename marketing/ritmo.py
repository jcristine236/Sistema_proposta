"""Ritmo de envio por caixa nas cadências: limite por dia, intervalo aleatório entre e-mails e pausa
automática quando muitos e-mails voltam. Rajadas e devoluções são o que mais derruba a reputação."""

import random
from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from marketing.models import CaixaEnvio, ConfigEnvio, Envio, EstadoEnvio

LIMITE_DEVOLUCAO = 0.05  # acima de 5% de devolução nos últimos 30 dias, a caixa para
MINIMO_PARA_AVALIAR = 20

# Limites dos provedores (por caixa/conta). O sistema usa no máximo MARGEM deles.
MARGEM = 0.8
LIMITES = {
    "microsoft365": {"nome": "Microsoft 365 (Exchange Online)", "dia": 10000, "minuto": 30,
                     "nota": "10.000 destinatários por dia (janela de 24 h) e 30 e-mails por minuto, por caixa."},
    "ses": {"nome": "Amazon SES", "dia": 200, "segundo": 1,
            "nota": "Conta nova (sandbox): 200 por dia, 1 por segundo. Em produção, veja a cota em SES → Painel da conta."},
    "brevo": {"nome": "Brevo", "dia": 300, "segundo": None,
              "nota": "Plano gratuito: 300 por dia. Nos planos pagos vale o número de créditos do plano."},
    "sendgrid": {"nome": "SendGrid", "dia": 100, "segundo": None,
                 "nota": "Plano gratuito: 100 por dia. Informe a cota do seu plano."},
    "mailgun": {"nome": "Mailgun", "dia": 100, "segundo": None, "nota": "Plano gratuito: 100 por dia. Informe a cota do seu plano."},
    "outro": {"nome": "Outro servidor", "dia": None, "segundo": None, "nota": "Informe a cota do seu plano."},
}
# Prospecção (quem não conhece o remetente): aquecimento da caixa e teto recomendado
AQUECIMENTO_INICIO, AQUECIMENTO_POR_SEMANA, TETO_RECOMENDADO = 20, 10, 80


def teto_provedor_caixa(config) -> int:
    """Máximo por dia que o sistema aceita para uma caixa: o limite do provedor com margem."""
    base = LIMITES["microsoft365"]["dia"] if config and config.canal_cadencias == "microsoft365" else \
        (config.cota_diaria if config and config.cota_diaria else None)
    return int(base * MARGEM) if base else 2000


def aquecimento(empresa, caixa: str) -> tuple[int, int]:
    """(limite do dia pelo aquecimento, semana de uso da caixa nas cadências; 1 = primeira)."""
    primeiro = Envio.objects.filter(empresa=empresa, caixa=caixa, enviado_em__isnull=False) \
        .order_by("enviado_em").values_list("enviado_em", flat=True).first()
    semana = 1 if primeiro is None else (timezone.now() - primeiro).days // 7 + 1
    return AQUECIMENTO_INICIO + AQUECIMENTO_POR_SEMANA * (semana - 1), semana


def limite_do_dia(empresa, caixa: str, config) -> dict:
    """Quantos e-mails de cadência esta caixa pode mandar hoje, e por quê."""
    teto_usuario = max((config.limite_diario_caixa if config else 40) or 40, 1)
    teto_provedor = teto_provedor_caixa(config)
    if config is not None and not config.limite_automatico:
        valor = min(teto_usuario, teto_provedor)
        return {"valor": valor, "motivo": "limite fixo" + (" (cortado pelo limite do provedor)" if valor < teto_usuario else "")}
    por_aquecimento, semana = aquecimento(empresa, caixa)
    if config is not None and not config.aquecimento:
        valor = min(teto_usuario, teto_provedor)
        motivo = "teto definido, sem aquecimento" + (" (cortado pelo limite do provedor)" if valor < teto_usuario else "")
    else:
        valor, motivo = min(por_aquecimento, teto_usuario, teto_provedor), f"aquecimento, semana {semana}"
        if valor == teto_usuario and por_aquecimento > teto_usuario:
            motivo = "teto definido"
    s = saude(empresa, caixa)
    if s["enviados"] >= MINIMO_PARA_AVALIAR and s["taxa_devolucao"] > 2:
        valor, motivo = max(valor // 2, 5), f"reduzido pela metade: {s['taxa_devolucao']}% de devolução"
    return {"valor": valor, "motivo": motivo, "semana": semana, "teto_provedor": teto_provedor}


def campanhas_por_hora(config) -> int:
    """Ritmo das campanhas: o menor entre o informado e a cota por segundo do plano (com margem)."""
    por_hora = max(config.limite_por_hora if config else 300, 1)
    if config and config.cota_por_segundo:
        por_hora = min(por_hora, int(config.cota_por_segundo * 3600 * MARGEM))
    if config and config.cota_diaria:
        por_hora = min(por_hora, max(int(config.cota_diaria * MARGEM), 1))
    return max(por_hora, 1)


def campanhas_por_dia(config) -> int | None:
    return int(config.cota_diaria * MARGEM) if config and config.cota_diaria else None


def reservar(empresa, caixa: str, cadencia, config: ConfigEnvio | None) -> datetime | None:
    """Próximo horário livre para esta caixa mandar um e-mail. None = caixa pausada."""
    from marketing.cadencias import ajustar

    limite = limite_do_dia(empresa, caixa, config)["valor"]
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
