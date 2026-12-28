"""Avisos do provedor de envio (devoluções, reclamações de spam, descadastros), por webhook.

Endereço (mostrado na tela de Envio de e-mail):
    https://<domínio das propostas>/webhooks/<ses|brevo>?empresa=<slug>&t=<token da empresa>

Amazon SES: crie um tópico SNS, assine com HTTPS nesse endereço e ligue no SES as notificações de
Bounce e Complaint para o tópico (de preferência com "incluir cabeçalhos originais").
Brevo: Transacional → Configurações → Webhooks, eventos: hard bounce, soft bounce, bloqueado,
e-mail inválido, spam, descadastro.
"""

import json
import logging
import re
import urllib.request
from datetime import timedelta
from urllib.parse import urlparse

from django.utils import timezone

from integracoes.webhooks import receptor, token_confere
from marketing.envio import normalizar, suprimir
from marketing.models import ConfigEnvio, Envio, EstadoEnvio, Supressao

log = logging.getLogger("marketing")
_SNS_HOST = re.compile(r"^sns\.[a-z0-9-]+\.amazonaws\.com(\.cn)?$")


def _autenticar(request):
    from nucleo.models import Empresa

    empresa = Empresa.objects.filter(slug=request.GET.get("empresa") or "").first()
    if empresa is None:
        return False
    config = ConfigEnvio.objects.filter(empresa=empresa).first()
    if config is None or not token_confere(request.GET.get("t", ""), config.token_avisos):
        return False
    return empresa


def registrar(empresa, email_destino: str, motivo: str, message_id: str = "", detalhe: str = "") -> None:
    """Liga o aviso ao envio mais recente e trata (devolução/reclamação/descadastro)."""
    from marketing.caixa_entrada import devolver

    email_destino = normalizar(email_destino)
    if not email_destino:
        return
    base = Envio.objects.filter(empresa=empresa).exclude(estado=EstadoEnvio.FILA)
    envio = None
    if message_id:
        mid = message_id if message_id.startswith("<") else f"<{message_id}>"
        envio = base.filter(message_id=mid).first()
    if envio is None:
        envio = base.filter(email=email_destino, enviado_em__gte=timezone.now() - timedelta(days=30)) \
            .order_by("-enviado_em").first()
    if motivo == "temporaria":
        return  # caixa cheia etc.: o provedor tenta de novo; não bloqueia o contato
    supr = {"devolucao": Supressao.Motivo.DEVOLUCAO, "reclamacao": Supressao.Motivo.RECLAMACAO,
            "descadastro": Supressao.Motivo.DESCADASTRO}[motivo]
    if envio is not None and motivo in ("devolucao", "reclamacao"):
        devolver(empresa, envio, detalhe=detalhe, motivo=supr)
    else:
        suprimir(empresa, email_destino, supr, envio=envio)
        from marketing.cadencias import sair_por_evento

        sair_por_evento(empresa, "descadastro", email=email_destino)


@receptor("ses")
class Ses:
    def autenticar(self, request):
        return _autenticar(request)

    def processar(self, webhook):
        corpo = json.loads(webhook.corpo or "{}")
        tipo = corpo.get("Type")
        if tipo == "SubscriptionConfirmation":
            url = corpo.get("SubscribeURL") or ""
            partes = urlparse(url)
            if partes.scheme == "https" and _SNS_HOST.match(partes.hostname or ""):
                with urllib.request.urlopen(url, timeout=20):  # noqa: S310 (host da AWS conferido acima)
                    pass
            return
        mensagem = json.loads(corpo.get("Message") or "{}") if tipo == "Notification" else corpo
        mail = mensagem.get("mail") or {}
        message_id = next((h.get("value", "") for h in (mail.get("headers") or [])
                           if h.get("name", "").lower() == "message-id"), "")
        empresa = webhook.empresa
        if mensagem.get("notificationType") == "Bounce" or mensagem.get("eventType") == "Bounce":
            b = mensagem.get("bounce") or {}
            motivo = "devolucao" if b.get("bounceType") == "Permanent" else "temporaria"
            for r in b.get("bouncedRecipients") or []:
                registrar(empresa, r.get("emailAddress", ""), motivo, message_id, r.get("diagnosticCode", "")[:300])
        elif mensagem.get("notificationType") == "Complaint" or mensagem.get("eventType") == "Complaint":
            for r in (mensagem.get("complaint") or {}).get("complainedRecipients") or []:
                registrar(empresa, r.get("emailAddress", ""), "reclamacao", message_id, "Marcou como spam")


@receptor("brevo")
class Brevo:
    EVENTOS = {"hard_bounce": "devolucao", "invalid_email": "devolucao", "blocked": "devolucao", "spam": "reclamacao",
               "complaint": "reclamacao", "unsubscribed": "descadastro", "soft_bounce": "temporaria"}

    def autenticar(self, request):
        return _autenticar(request)

    def processar(self, webhook):
        corpo = json.loads(webhook.corpo or "{}")
        for ev in corpo if isinstance(corpo, list) else [corpo]:
            motivo = self.EVENTOS.get(str(ev.get("event", "")).lower())
            if motivo:
                registrar(webhook.empresa, ev.get("email", ""), motivo, ev.get("message-id", ""),
                          str(ev.get("reason", ""))[:300])
