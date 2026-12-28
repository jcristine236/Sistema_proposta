"""Ligação do WhatsApp da empresa (Evolution API): configuração, QR code, estado e webhook."""

import hmac
import json
import re
import secrets

from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from conversas import evolution
from conversas import whatsapp as wa
from conversas.models import ConfigWhatsapp
from integracoes import cofre
from nucleo.auth import exige_acao, exige_sessao
from nucleo.limite import permitir

MANTER = "•••••• (manter)"
CORPO_MAX = 30 * 1024 * 1024  # mídia chega em base64


def _url_webhook(request, cfg) -> str:
    from leads.fontes import base_publica

    return f"{base_publica(request)}/api/conversas/whatsapp/{cfg.token_webhook}"


@exige_sessao("conversas", "gerenciar")
def configurar(request):
    empresa = request.empresa
    cfg = wa.config(empresa)
    tem_chave = bool((cofre.ler(empresa, evolution.COFRE) or {}).get("chave"))
    erro = ok = ""
    qr = None
    if request.method == "POST":
        acao = request.POST.get("acao")
        try:
            if acao == "salvar":
                url = (request.POST.get("url") or "").strip().rstrip("/")
                chave = (request.POST.get("chave") or "").strip()
                instancia = re.sub(r"[^A-Za-z0-9_-]", "", request.POST.get("instancia") or "")[:60] \
                    or f"crm-{empresa.slug}"
                if not re.match(r"^https?://[^\s/]+", url):
                    raise evolution.ErroWhatsapp("Informe o endereço da Evolution API (ex.: https://whats.suaempresa.com.br).")
                if chave and chave != MANTER:
                    cofre.guardar(empresa, evolution.COFRE, {"chave": chave}, usuario=request.usuario)
                    tem_chave = True
                if not tem_chave:
                    raise evolution.ErroWhatsapp("Informe a chave da API (AUTHENTICATION_API_KEY da Evolution).")
                if cfg is None:
                    cfg = ConfigWhatsapp(empresa=empresa, token_webhook=secrets.token_urlsafe(32))
                cfg.url, cfg.instancia = url, instancia
                cfg.criar_leads = bool(request.POST.get("criar_leads"))
                cfg.save()
                ok = "Configuração salva. Agora clique em Conectar e escaneie o QR code com o celular do número da empresa."
            elif acao == "conectar" and cfg:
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
                if cfg.estado == "open":
                    ok = "O WhatsApp já está conectado."
                elif not qr:
                    erro = "A Evolution API não devolveu o QR code. Tente de novo em alguns segundos."
            elif acao == "atualizar" and cfg:
                d = evolution.dados(empresa, cfg)
                evolution.definir_webhook(d, _url_webhook(request, cfg))
                cfg.estado = evolution.estado(d)
                cfg.save(update_fields=["estado"])
                ok = "Estado atualizado e webhook cadastrado de novo."
            elif acao == "desconectar" and cfg:
                evolution.desconectar(evolution.dados(empresa, cfg))
                cfg.estado = "close"
                cfg.save(update_fields=["estado"])
                ok = "WhatsApp desconectado. As conversas continuam no CRM."
        except evolution.ErroWhatsapp as e:
            erro = str(e)
    return render(request, "conversas/whatsapp_config.html", {
        "cfg": cfg, "tem_chave": tem_chave, "manter": MANTER, "erro": erro, "ok": ok, "qr": qr,
        "webhook": _url_webhook(request, cfg) if cfg else "",
    })


@exige_acao("conversas", "gerenciar")
def estado(request):
    cfg = wa.config(request.empresa)
    return JsonResponse({"estado": cfg.estado if cfg else "", "numero": cfg.numero if cfg else ""})


@csrf_exempt
@require_POST
def webhook(request, token):
    """Eventos da Evolution API. O token secreto no endereço identifica a empresa."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", token or ""):
        raise Http404
    cfg = ConfigWhatsapp.objects.filter(token_webhook=token).select_related("empresa").first()
    if cfg is None or not hmac.compare_digest(cfg.token_webhook, token):
        raise Http404
    if not permitir(f"wa-webhook:{cfg.pk}", 3000, 60):
        return JsonResponse({"erro": "muitos eventos"}, status=429)
    bruto = request.read(CORPO_MAX + 1)
    if len(bruto) > CORPO_MAX:
        return JsonResponse({"erro": "grande demais"}, status=413)
    try:
        payload = json.loads(bruto or b"{}")
    except ValueError:
        return JsonResponse({"erro": "JSON inválido"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"erro": "JSON inválido"}, status=400)
    n = wa.receber(cfg, payload)
    return JsonResponse({"ok": True, "novas": n})
