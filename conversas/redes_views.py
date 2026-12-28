"""Facebook e Instagram: conexão das páginas (login da Meta ou app próprio), webhook e arquivos que a Meta
busca para enviar."""

import hmac
import json
import re

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt

from conversas import meta, social
from conversas.correio import pasta_arquivos
from conversas.models import ContaSocial
from integracoes import cofre
from nucleo.auth import exige_sessao
from nucleo.limite import permitir

URL = "/admin/conversas/redes"
CORPO_MAX = 3 * 1024 * 1024


def _url_webhook(request, conta=None) -> str:
    from leads.fontes import base_publica

    fim = f"/{conta.token_webhook}" if conta is not None and conta.app_proprio else ""
    return f"{base_publica(request)}/api/conversas/meta{fim}"


def _liberar_login(request):
    request.csp_extra = {"script-src": "https://connect.facebook.net",
                         "frame-src": "https://www.facebook.com https://web.facebook.com",
                         "connect-src": "https://www.facebook.com https://graph.facebook.com"}
    request.coop = "same-origin-allow-popups"


@exige_sessao("conversas", "gerenciar")
def configurar(request):
    empresa = request.empresa
    erro = ""
    if request.method == "POST":
        acao = request.POST.get("acao")
        conta = ContaSocial.objects.filter(empresa=empresa, id=request.POST.get("conta", "")).first()
        try:
            if acao == "login":
                if not social.plataforma_configurada():
                    raise meta.ErroMeta("Conexão pelo Facebook indisponível nesta plataforma.")
                if not permitir(f"redes-login:{empresa.pk}", 20, 3600):
                    raise meta.ErroMeta("Muitas tentativas. Tente daqui a pouco.")
                longo = social.token_longo((request.POST.get("token") or "").strip())
                cofre.guardar(empresa, social.COFRE_USUARIO, {"token": longo}, usuario=request.usuario)
                return redirect(f"{URL}/paginas")
            if acao == "opcoes" and conta:
                conta.messenger = bool(request.POST.get("messenger"))
                conta.instagram = bool(request.POST.get("instagram"))
                conta.criar_leads = bool(request.POST.get("criar_leads"))
                conta.comentarios = bool(request.POST.get("comentarios"))
                conta.save(update_fields=["messenger", "instagram", "criar_leads", "comentarios"])
                request.session["redes_ok"] = "Preferências salvas."
                return redirect(URL)
            if acao == "importar" and conta:
                from fila.tarefas import enfileirar

                enfileirar("conversas.importar_comentarios", empresa=empresa, chave=f"coment:{conta.id}",
                           conta_id=conta.id)
                request.session["redes_ok"] = "Buscando os comentários das últimas publicações: aparecem em instantes."
                return redirect(URL)
            if acao == "remover" and conta:
                social.desligar(conta)
                request.session["redes_ok"] = "Página desligada. As conversas continuam no CRM."
                return redirect(URL)
            if acao == "manual":
                page_id = re.sub(r"\D", "", request.POST.get("page_id") or "")
                tk = (request.POST.get("token") or "").strip()
                segredo = (request.POST.get("app_secret") or "").strip()
                if not (page_id and tk and segredo):
                    raise meta.ErroMeta("Preencha o ID da página, o token da página e a chave secreta do app.")
                info = social.pagina_info(tk, page_id)
                social.ligar_pagina(empresa, request.usuario, {**info, "token": tk}, app_proprio=True, segredo=segredo)
                request.session["redes_ok"] = "Página ligada com o app próprio. Cadastre o webhook mostrado abaixo."
                return redirect(URL)
        except meta.ErroMeta as e:
            erro = str(e)
    if social.plataforma_configurada():
        _liberar_login(request)
    contas = list(social.contas(empresa))
    for c in contas:
        c.webhook = _url_webhook(request, c)
    from conversas import provedores
    from conversas.models import ContaRede

    ligadas = {}
    for c in ContaRede.objects.filter(empresa=empresa):
        ligadas.setdefault(c.rede, []).append(c)
    outras = [{"p": p, "contas": ligadas.get(k, []), "ativa": p.configurado()} for k, p in provedores.todos().items()]
    return render(request, "conversas/redes_config.html", {
        "outras": outras, "erro": erro or request.session.pop("redes_erro", ""),
        "contas": contas, "ok": request.session.pop("redes_ok", ""),
        "plataforma": social.plataforma_configurada(), "meta_app_id": settings.META_APP_ID,
        "meta_versao": meta.versao(), "config_id": settings.META_SOCIAL_CONFIG_ID,
        "escopos": ",".join(social.ESCOPOS),
    })


@exige_sessao("conversas", "gerenciar")
def paginas(request):
    """Depois do login: escolher quais páginas (e Instagrams) ligar."""
    empresa = request.empresa
    tk = (cofre.ler(empresa, social.COFRE_USUARIO) or {}).get("token", "")
    if not tk:
        return redirect(URL)
    erro = ""
    try:
        lista = social.paginas(tk)
    except meta.ErroMeta as e:
        lista, erro = [], str(e)
    ligadas = set(social.contas(empresa).values_list("page_id", flat=True))
    if request.method == "POST":
        escolhidas = set(request.POST.getlist("pagina"))
        feitas, erros = 0, []
        for p in lista:
            if p["id"] in escolhidas:
                try:
                    social.ligar_pagina(empresa, request.usuario, p)
                    feitas += 1
                except meta.ErroMeta as e:
                    erros.append(f"{p['nome']}: {e}")
        cofre.apagar(empresa, social.COFRE_USUARIO)  # o acesso do usuário não fica guardado
        request.session["redes_ok"] = f"{feitas} página{'s' if feitas != 1 else ''} ligada{'s' if feitas != 1 else ''}." \
            + (" Problemas: " + "; ".join(erros) if erros else "")
        return redirect(URL)
    for p in lista:
        p["ligada"] = p["id"] in ligadas
        p.pop("token", None)  # nunca vai para a página
    return render(request, "conversas/redes_paginas.html", {"paginas": lista, "erro": erro})


@csrf_exempt
def webhook(request, token=None):
    """Eventos de "page" (Messenger) e "instagram" (Direct). GET: verificação; POST: assinado pelo app."""
    conta = None
    if token is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", token):
            raise Http404
        conta = ContaSocial.objects.filter(token_webhook=token, app_proprio=True).select_related("empresa").first()
        if conta is None:
            raise Http404
        verificar = conta.token_webhook
        segredo = (cofre.ler(conta.empresa, conta.cofre) or {}).get("app_secret", "")
    else:
        verificar, segredo = settings.META_WEBHOOK_VERIFY_TOKEN, settings.META_APP_SECRET
        if not (verificar and segredo):
            raise Http404
    if request.method == "GET":
        if (request.GET.get("hub.mode") == "subscribe"
                and hmac.compare_digest(request.GET.get("hub.verify_token", ""), verificar)):
            return HttpResponse(re.sub(r"[^0-9A-Za-z_-]", "", request.GET.get("hub.challenge", ""))[:100],
                                content_type="text/plain")
        return HttpResponse(status=403)
    if request.method != "POST":
        return HttpResponse(status=405)
    if not permitir(f"meta-social:{conta.pk if conta else 'plataforma'}", 6000, 60):
        return JsonResponse({"erro": "muitos eventos"}, status=429)
    bruto = request.read(CORPO_MAX + 1)
    if len(bruto) > CORPO_MAX:
        return JsonResponse({"erro": "grande demais"}, status=413)
    if not meta.assinatura_ok(bruto, request.headers.get("X-Hub-Signature-256", ""), segredo):
        return HttpResponse(status=403)
    try:
        payload = json.loads(bruto or b"{}")
    except ValueError:
        return JsonResponse({"erro": "JSON inválido"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"erro": "JSON inválido"}, status=400)
    return JsonResponse({"ok": True, "novas": social.receber(payload, so_conta=conta)})


def arquivo_publico(request, assinado):
    """Arquivo que o CRM está enviando pelo Facebook/Instagram: a Meta busca por aqui. Link assinado, 1 hora."""
    a = social.arquivo_do_link(assinado)
    if a is None:
        raise Http404
    caminho = pasta_arquivos() / a.arquivo
    if not caminho.exists():
        raise Http404
    r = FileResponse(open(caminho, "rb"), content_type=a.mime or "application/octet-stream",  # noqa: SIM115
                     filename=a.nome)
    r["X-Content-Type-Options"] = "nosniff"
    r["Content-Security-Policy"] = "sandbox"
    r["Cache-Control"] = "no-store"
    return r
