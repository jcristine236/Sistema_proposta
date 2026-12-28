"""Ligação do WhatsApp da empresa: escolha entre QR code (Evolution API) e API oficial (Meta), conexão,
estado e webhooks dos dois provedores."""

import hmac
import json
import re
import secrets

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from conversas import evolution, meta
from conversas import whatsapp as wa
from conversas.models import ConfigWhatsapp
from integracoes import cofre
from nucleo.auth import exige_acao, exige_sessao
from nucleo.limite import permitir

MANTER = "•••••• (manter)"
CORPO_MAX = 30 * 1024 * 1024  # mídia chega em base64 (QR code)
CORPO_META_MAX = 3 * 1024 * 1024
URL = "/admin/conversas/whatsapp/config"


def _base(request) -> str:
    from leads.fontes import base_publica

    return base_publica(request)


def _url_webhook(request, cfg) -> str:
    return f"{_base(request)}/api/conversas/whatsapp/{cfg.token_webhook}"


def _url_webhook_meta(request, cfg=None) -> str:
    """App da plataforma: um endereço só. App próprio do cliente: endereço com o token da empresa."""
    if cfg is not None and cfg.app_proprio:
        return f"{_base(request)}/api/conversas/whatsapp-oficial/{cfg.token_webhook}"
    return f"{_base(request)}/api/conversas/whatsapp-oficial"


def _cfg(empresa, provedor: str) -> ConfigWhatsapp:
    cfg = wa.config(empresa) or ConfigWhatsapp(empresa=empresa, token_webhook=secrets.token_urlsafe(32))
    if cfg.provedor != provedor:
        cfg.provedor, cfg.estado, cfg.numero, cfg.conectado_em = provedor, "", "", None
    return cfg


def _ok(request, texto):
    request.session["wa_ok"] = texto
    return redirect(URL)


@exige_sessao("conversas", "gerenciar")
def configurar(request):
    empresa = request.empresa
    cfg = wa.config(empresa)
    erro = ""
    qr = None
    if request.method == "POST":
        acao = request.POST.get("acao")
        try:
            if acao == "opcoes" and cfg:
                cfg.criar_leads = bool(request.POST.get("criar_leads"))
                cfg.save(update_fields=["criar_leads"])
                return _ok(request, "Preferência salva.")
            if acao == "conectar_qr":
                qr, erro, cfg = _conectar_qr(request, cfg)
                if cfg and cfg.conectado:
                    return _ok(request, "O WhatsApp já está conectado.")
            elif acao == "servidor_proprio":
                _servidor_proprio(request)
                return _ok(request, "Servidor salvo. Agora clique em Conectar e escaneie o QR code.")
            elif acao == "oficial_manual":
                _oficial_manual(request)
                return _ok(request, "API oficial conectada.")
            elif acao == "atualizar" and cfg:
                _atualizar(request, cfg)
                return _ok(request, "Estado atualizado.")
            elif acao == "desconectar" and cfg:
                _desconectar(empresa, cfg)
                return _ok(request, "WhatsApp desconectado. As conversas continuam no CRM.")
        except (evolution.ErroWhatsapp, meta.ErroMeta) as e:
            erro = str(e)
    cfg = wa.config(empresa)
    if meta.plataforma_configurada() and not (cfg and cfg.conectado):
        # SDK da Meta e janela de login só nesta página
        request.csp_extra = {"script-src": "https://connect.facebook.net",
                             "frame-src": "https://www.facebook.com https://web.facebook.com",
                             "connect-src": "https://www.facebook.com https://graph.facebook.com"}
        request.coop = "same-origin-allow-popups"
    tem_chave = bool((cofre.ler(empresa, evolution.COFRE) or {}).get("chave"))
    return render(request, "conversas/whatsapp_config.html", {
        "cfg": cfg, "erro": erro, "ok": request.session.pop("wa_ok", ""), "qr": qr, "manter": MANTER,
        "tem_chave": tem_chave, "qr_disponivel": evolution.plataforma_configurada() or bool(cfg and cfg.url),
        "meta_plataforma": meta.plataforma_configurada(), "meta_app_id": settings.META_APP_ID,
        "meta_config_id": settings.META_WA_CONFIG_ID, "meta_versao": meta.versao(),
        "webhook_meta": _url_webhook_meta(request, cfg if cfg and cfg.oficial else None),
        "verify_token": cfg.token_webhook if cfg else "",
    })


def _conectar_qr(request, cfg):
    empresa = request.empresa
    if cfg and cfg.conectado and cfg.oficial:
        raise evolution.ErroWhatsapp("Desconecte a API oficial antes de trocar para o QR code.")
    cfg = _cfg(empresa, ConfigWhatsapp.Provedor.QRCODE)
    if not cfg.instancia:
        cfg.instancia = evolution.nome_instancia(empresa)
    cfg.save()
    d = evolution.dados(empresa, cfg)
    try:
        evolution.criar_instancia(d)
    except evolution.ErroWhatsapp as e:
        if e.status not in (400, 403, 409):  # já existe: segue
            raise
    evolution.definir_webhook(d, _url_webhook(request, cfg))
    r = evolution.conectar(d)
    qr = r.get("base64") or ""
    if not qr.startswith("data:image/"):
        qr = None
    cfg.estado = evolution.estado(d) or "connecting"
    cfg.save(update_fields=["estado"])
    erro = "" if qr or cfg.conectado else "O QR code não veio. Tente de novo em alguns segundos."
    return qr, erro, cfg


def _servidor_proprio(request):
    """Avançado: a empresa usa um servidor Evolution dela, em vez do da plataforma."""
    empresa = request.empresa
    url = (request.POST.get("url") or "").strip().rstrip("/")
    chave = (request.POST.get("chave") or "").strip()
    if not re.match(r"^https?://[^\s/]+", url):
        raise evolution.ErroWhatsapp("Informe o endereço do servidor (ex.: https://whats.suaempresa.com.br).")
    if chave and chave != MANTER:
        cofre.guardar(empresa, evolution.COFRE, {"chave": chave}, usuario=request.usuario)
    elif not (cofre.ler(empresa, evolution.COFRE) or {}).get("chave"):
        raise evolution.ErroWhatsapp("Informe a chave do servidor.")
    cfg = _cfg(empresa, ConfigWhatsapp.Provedor.QRCODE)
    cfg.url = url
    cfg.instancia = cfg.instancia or evolution.nome_instancia(empresa)
    cfg.save()


def _guardar_oficial(request, token, waba_id, phone_id, app_proprio, segredo=""):
    empresa = request.empresa
    info = meta.numero_info(token, phone_id)
    cfg = _cfg(empresa, ConfigWhatsapp.Provedor.OFICIAL)
    if ConfigWhatsapp.objects.filter(phone_number_id=phone_id).exclude(empresa=empresa).exists():
        raise meta.ErroMeta("Esse número já está ligado a outra empresa da plataforma.")
    dados = {"token": token}
    if segredo:
        dados["app_secret"] = segredo
    cofre.guardar(empresa, meta.COFRE, dados, usuario=request.usuario)
    cfg.waba_id, cfg.phone_number_id, cfg.app_proprio = waba_id, phone_id, app_proprio
    cfg.numero = re.sub(r"\D", "", info.get("display_phone_number") or "")[:20]
    cfg.nome_verificado = (info.get("verified_name") or "")[:120]
    cfg.estado = "open"
    from django.utils import timezone

    cfg.conectado_em = timezone.now()
    cfg.save()
    return cfg


@exige_acao("conversas", "gerenciar")
@require_POST
def oficial_cadastro(request):
    """Fim do cadastro incorporado da Meta: o navegador manda o código do login e os ids da conta/número."""
    if not meta.plataforma_configurada():
        return JsonResponse({"erro": "API oficial indisponível nesta plataforma."}, status=400)
    if not permitir(f"wa-cadastro:{request.empresa.pk}", 10, 3600):
        return JsonResponse({"erro": "Muitas tentativas. Tente daqui a pouco."}, status=429)
    codigo = (request.POST.get("code") or "").strip()
    waba_id = re.sub(r"\D", "", request.POST.get("waba_id") or "")
    phone_id = re.sub(r"\D", "", request.POST.get("phone_number_id") or "")
    if not (codigo and waba_id and phone_id):
        return JsonResponse({"erro": "O cadastro na Meta não terminou. Tente de novo."}, status=400)
    cfg = wa.config(request.empresa)
    if cfg and cfg.conectado and not cfg.oficial:
        return JsonResponse({"erro": "Desconecte o WhatsApp do QR code antes."}, status=400)
    aviso = ""
    try:
        token = meta.trocar_codigo(codigo)
        meta.assinar_app(token, waba_id)
        try:
            pin = meta.registrar_numero(token, phone_id)
            cofre.guardar(request.empresa, "whatsapp.meta.pin", {"pin": pin}, usuario=request.usuario)
        except meta.ErroMeta as e:
            aviso = f" Aviso ao ativar o número: {e}"  # já registrado em outro provedor, por ex.
        _guardar_oficial(request, token, waba_id, phone_id, app_proprio=False)
    except meta.ErroMeta as e:
        return JsonResponse({"erro": str(e)}, status=400)
    request.session["wa_ok"] = "API oficial do WhatsApp conectada." + aviso
    return JsonResponse({"ok": True})


def _oficial_manual(request):
    """Avançado: app da Meta do próprio cliente (token permanente de usuário do sistema)."""
    cfg = wa.config(request.empresa)
    if cfg and cfg.conectado and not cfg.oficial:
        raise meta.ErroMeta("Desconecte o WhatsApp do QR code antes.")
    phone_id = re.sub(r"\D", "", request.POST.get("phone_number_id") or "")
    waba_id = re.sub(r"\D", "", request.POST.get("waba_id") or "")
    token = (request.POST.get("token") or "").strip()
    segredo = (request.POST.get("app_secret") or "").strip()
    atual = cofre.ler(request.empresa, meta.COFRE) or {}
    if token == MANTER:
        token = atual.get("token", "")
    if segredo == MANTER:
        segredo = atual.get("app_secret", "")
    if not (phone_id and waba_id and token and segredo):
        raise meta.ErroMeta("Preencha o ID do número, o ID da conta, o token e a chave secreta do app.")
    _guardar_oficial(request, token, waba_id, phone_id, app_proprio=True, segredo=segredo)


def _atualizar(request, cfg):
    if cfg.oficial:
        d = meta.dados(request.empresa, cfg)
        info = meta.numero_info(d["token"], d["phone"])
        cfg.nome_verificado = (info.get("verified_name") or cfg.nome_verificado)[:120]
        cfg.estado = "open"
        cfg.save(update_fields=["nome_verificado", "estado"])
        return
    d = evolution.dados(request.empresa, cfg)
    evolution.definir_webhook(d, _url_webhook(request, cfg))
    cfg.estado = evolution.estado(d)
    cfg.save(update_fields=["estado"])


def _desconectar(empresa, cfg):
    if cfg.oficial:
        try:
            d = meta.dados(empresa, cfg)
            if not cfg.app_proprio and cfg.waba_id:
                meta.remover_app(d["token"], cfg.waba_id)
        except meta.ErroMeta:
            pass  # token já revogado: desliga do mesmo jeito
        cofre.apagar(empresa, meta.COFRE)
        cfg.phone_number_id = ""
    else:
        try:
            evolution.desconectar(evolution.dados(empresa, cfg))
        except evolution.ErroWhatsapp as e:
            if e.status not in (400, 404):
                raise
    cfg.estado = "close"
    cfg.save()


@exige_acao("conversas", "gerenciar")
def estado(request):
    cfg = wa.config(request.empresa)
    return JsonResponse({"estado": cfg.estado if cfg else "", "numero": cfg.numero if cfg else ""})


def _ler_json(request, maximo):
    bruto = request.read(maximo + 1)
    if len(bruto) > maximo:
        return bruto, None, JsonResponse({"erro": "grande demais"}, status=413)
    try:
        payload = json.loads(bruto or b"{}")
    except ValueError:
        return bruto, None, JsonResponse({"erro": "JSON inválido"}, status=400)
    if not isinstance(payload, dict):
        return bruto, None, JsonResponse({"erro": "JSON inválido"}, status=400)
    return bruto, payload, None


@csrf_exempt
@require_POST
def webhook(request, token):
    """Eventos da Evolution API (QR code). O token secreto no endereço identifica a empresa."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", token or ""):
        raise Http404
    cfg = ConfigWhatsapp.objects.filter(token_webhook=token).select_related("empresa").first()
    if cfg is None or not hmac.compare_digest(cfg.token_webhook, token) or cfg.oficial:
        raise Http404
    if not permitir(f"wa-webhook:{cfg.pk}", 3000, 60):
        return JsonResponse({"erro": "muitos eventos"}, status=429)
    _, payload, erro = _ler_json(request, CORPO_MAX)
    if erro:
        return erro
    n = wa.receber(cfg, payload)
    return JsonResponse({"ok": True, "novas": n})


@csrf_exempt
def webhook_meta(request, token=None):
    """Eventos da API oficial. GET: verificação do endereço pela Meta. POST: assinado com a chave
    secreta do app (da plataforma ou, com app próprio, a do cliente)."""
    cfg = None
    if token is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", token):
            raise Http404
        cfg = ConfigWhatsapp.objects.filter(token_webhook=token, app_proprio=True).select_related("empresa").first()
        if cfg is None:
            raise Http404
        verificar = cfg.token_webhook
        segredo = (cofre.ler(cfg.empresa, meta.COFRE) or {}).get("app_secret", "")
    else:
        verificar, segredo = settings.META_WEBHOOK_VERIFY_TOKEN, settings.META_APP_SECRET
        if not (verificar and segredo):
            raise Http404
    if request.method == "GET":
        if (request.GET.get("hub.mode") == "subscribe"
                and hmac.compare_digest(request.GET.get("hub.verify_token", ""), verificar)):
            desafio = re.sub(r"[^0-9A-Za-z_-]", "", request.GET.get("hub.challenge", ""))[:100]
            return HttpResponse(desafio, content_type="text/plain")
        return HttpResponse(status=403)
    if request.method != "POST":
        return HttpResponse(status=405)
    if not permitir(f"wa-meta:{cfg.pk if cfg else 'plataforma'}", 6000, 60):
        return JsonResponse({"erro": "muitos eventos"}, status=429)
    bruto, payload, erro = _ler_json(request, CORPO_META_MAX)
    if erro:
        return erro
    if not meta.assinatura_ok(bruto, request.headers.get("X-Hub-Signature-256", ""), segredo):
        return HttpResponse(status=403)
    n = wa.receber_meta(payload, so_cfg=cfg)
    return JsonResponse({"ok": True, "novas": n})
