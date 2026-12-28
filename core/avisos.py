"""E-mail diário de vencimentos. Os itens vêm das fontes registradas pelos módulos (core.registro)."""
from datetime import date

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string

from . import registro
from .datas import hoje
from .models import Configuracao, EnvioAviso

FAIXAS = [
    ("Vencidas — aguardando baixa", "#dc3c3d", lambda d: d < 0),
    ("Vencem hoje", "#dc3c3d", lambda d: d == 0),
    ("Vencem em até 3 dias", "#f18a59", lambda d: 1 <= d <= 3),
    ("Vencem em até 7 dias", "#f18a59", lambda d: 4 <= d <= 7),
    ("Vencem em até 15 dias", "#fbb315", lambda d: 8 <= d <= 15),
    ("Vencem em até 30 dias", "#257de0", lambda d: 16 <= d),
]


def pendentes(ref: date, marcos: list[int]) -> dict[str, list]:
    return {f.chave: f.pendentes(ref, marcos) for f in registro.fontes_aviso()}


def montar_email(itens: list, ref: date, url: str) -> tuple[str, str, str]:
    vencidas = sum(1 for i in itens if i.dias < 0)
    a_vencer = len(itens) - vencidas
    partes = []
    if a_vencer:
        partes.append(f"{a_vencer} a vencer")
    if vencidas:
        partes.append(f"{vencidas} vencido(s)")
    assunto = f"[Portal CADDI] {' e '.join(partes)} — {ref:%d/%m/%Y}"
    grupos = []
    for titulo, cor, cond in FAIXAS:
        g = sorted((i for i in itens if cond(i.dias)), key=lambda i: (i.dias, i.cliente))
        if g:
            grupos.append({"titulo": titulo, "cor": cor, "itens": g})
    ctx = {"grupos": grupos, "ref": ref, "app_url": url, "total": len(itens)}
    return assunto, render_to_string("core/email/avisos.txt", ctx), render_to_string("core/email/avisos.html", ctx)


def enviar(assunto: str, texto: str, html: str | None, para: list[str]) -> None:
    if not para:
        raise RuntimeError("Nenhum destinatário configurado (Configurações › Avisos por e-mail).")
    msg = EmailMultiAlternatives(assunto, texto, settings.DEFAULT_FROM_EMAIL, para)
    if html:
        msg.attach_alternative(html, "text/html")
    msg.send()


def previa(ref: date | None = None):
    """(itens, assunto, html) do e-mail de hoje, sem enviar nem registrar."""
    cfg = Configuracao.atual()
    ref = ref or hoje()
    por_fonte = pendentes(ref, cfg.lista_marcos())
    itens = [i for lst in por_fonte.values() for i in lst]
    if not itens:
        return itens, None, None
    assunto, _, html = montar_email(itens, ref, cfg.url_portal())
    return itens, assunto, html


def executar(ref: date | None = None, tipo: str = "diario", usuario=None) -> EnvioAviso:
    """Envia o e-mail do dia, registra o envio (sucesso ou falha) e marca os itens como avisados."""
    cfg = Configuracao.atual()
    ref = ref or hoje()
    para = cfg.lista_destinatarios()
    por_fonte = pendentes(ref, cfg.lista_marcos())
    itens = [i for lst in por_fonte.values() for i in lst]
    usuario = usuario if getattr(usuario, "is_authenticated", False) else None
    if not itens:
        return EnvioAviso.objects.create(tipo=tipo, status=EnvioAviso.Status.NADA, usuario=usuario,
                                         destinatarios=", ".join(para))
    assunto, texto, html = montar_email(itens, ref, cfg.url_portal())
    try:
        enviar(assunto, texto, html, para)
    except Exception as e:  # noqa: BLE001 — qualquer falha de SMTP precisa ficar registrada
        return EnvioAviso.objects.create(tipo=tipo, status=EnvioAviso.Status.FALHA, quantidade=len(itens),
                                         assunto=assunto, destinatarios=", ".join(para), erro=str(e)[:2000],
                                         usuario=usuario)
    with transaction.atomic():
        for f in registro.fontes_aviso():
            f.registrar(por_fonte.get(f.chave, []))
    return EnvioAviso.objects.create(tipo=tipo, status=EnvioAviso.Status.OK, quantidade=len(itens), assunto=assunto,
                                     destinatarios=", ".join(para), usuario=usuario)


def enviar_teste(usuario=None) -> EnvioAviso:
    para = Configuracao.atual().lista_destinatarios()
    try:
        enviar("[Portal CADDI] Teste de configuração",
               "Se você recebeu este e-mail, o envio de avisos do Portal CADDI está funcionando.", None, para)
    except Exception as e:  # noqa: BLE001
        return EnvioAviso.objects.create(tipo="teste", status=EnvioAviso.Status.FALHA, destinatarios=", ".join(para),
                                         erro=str(e)[:2000], usuario=usuario)
    return EnvioAviso.objects.create(tipo="teste", status=EnvioAviso.Status.OK, assunto="Teste de configuração",
                                     destinatarios=", ".join(para), usuario=usuario)
