"""Entradas públicas de leads: formulário (link ou iframe no site), envio por outro sistema
(Zapier, Make, RD, Lead Ads...) e a API da extensão do navegador."""

import json
import re

from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from leads import captura as cp
from leads.models import FormularioCaptura, TokenCaptura
from nucleo.eventos import consultar
from nucleo.limite import ip_cliente, permitir

# Nomes de campo aceitos de outros sistemas → nossos
APELIDOS = {
    "nome": ("nome", "name", "full_name", "nome_completo", "first_name"),
    "email": ("email", "e-mail", "mail", "email_address"),
    "celular": ("celular", "whatsapp", "telefone", "phone", "phone_number", "mobile", "fone"),
    "empresa": ("empresa", "company", "company_name", "organizacao", "organization"),
    "cargo": ("cargo", "job_title", "title", "funcao"),
    "cnpj": ("cnpj",),
    "cidade": ("cidade", "city"),
    "mensagem": ("mensagem", "message", "comentario", "observacao", "obs"),
}


def _valor(dados, chave: str) -> str:
    for nome in APELIDOS.get(chave, (chave,)):
        v = dados.get(nome)
        if isinstance(v, list):
            v = v[0] if v else ""
        if v not in (None, ""):
            return re.sub(r"\s+", " ", str(v)).strip()[:400]
    return ""


def _receber(fm: FormularioCaptura, dados, consentiu: bool, origem_extra: str = "", origem: str = "") -> tuple[bool, str]:
    """Valida e registra. Devolve (ok, problema)."""
    v = {k: _valor(dados, k) for k in FormularioCaptura.CAMPOS}
    for k in fm.obrigatorios:
        if not v.get(k):
            return False, f"Preencha o campo {FormularioCaptura.CAMPOS[k].lower()}."
    if not (v["nome"] or v["email"] or v["celular"]):
        return False, "Informe pelo menos nome, e-mail ou celular."
    from propostas.regras.documentos import email_valido

    if v["email"] and not email_valido(v["email"]):
        return False, "E-mail inválido."
    empresa = fm.empresa
    r = cp.registrar(empresa, cp.Dados(
        origem=(origem or f"Formulário: {fm.nome}")[:60], organizacao=v["empresa"], cnpj=v["cnpj"], cidade=v["cidade"],
        nome=v["nome"], email=v["email"], celular=v["celular"], cargo=v["cargo"],
        nota=" ".join(x for x in (v["mensagem"], origem_extra) if x), aceita_marketing=consentiu),
        usuario=fm.responsavel, etiqueta=fm.etiqueta)
    if r.contato and r.novo_contato and fm.responsavel:
        r.contato.dono = fm.responsavel
        r.contato.save(update_fields=["dono"])
    if fm.cadencia_id and (r.pessoa or r.contato):
        consultar("marketing.inscrever", empresa, padrao=(False, ""), cadencia_id=fm.cadencia_id,
                  pessoa=r.pessoa, contato=None if r.pessoa else r.contato, responsavel=fm.responsavel)
    FormularioCaptura.objects.filter(id=fm.id).update(recebidos=fm.recebidos + 1, ultimo_em=timezone.now())
    return True, ""


@csrf_exempt  # vai num iframe no site do cliente: o cookie de CSRF não chega. Protegido por isca e limite por IP.
def formulario(request, token):
    fm = FormularioCaptura.objects.filter(token=token, ativo=True).select_related("empresa").first()
    if fm is None:
        raise Http404
    valores = {k: request.POST.get(k, "")[:400] for k in fm.campos} if request.method == "POST" else {}
    ctx = {"fm": fm, "empresa": fm.empresa,
           "campos": [(k, FormularioCaptura.CAMPOS[k], k in fm.obrigatorios, valores.get(k, "")) for k in fm.campos]}
    if request.method == "POST":
        f = request.POST
        if f.get("site_url"):  # isca para robôs: campo escondido
            ctx["enviado"] = True
            return render(request, "leads/publico_form.html", ctx)
        if not permitir(f"form:{fm.id}:{ip_cliente(request)}", 8, 3600):
            ctx["erro"] = "Muitos envios seguidos. Tente de novo mais tarde."
            return render(request, "leads/publico_form.html", ctx, status=429)
        ok, problema = _receber(fm, f, consentiu=bool(f.get("consentimento")))
        if not ok:
            ctx["erro"] = problema
            return render(request, "leads/publico_form.html", ctx, status=400)
        ctx["enviado"] = True
    return render(request, "leads/publico_form.html", ctx)


def _cors(resposta, origem="*"):
    resposta["Access-Control-Allow-Origin"] = origem
    resposta["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
    resposta["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    resposta["Access-Control-Max-Age"] = "600"
    return resposta


def _json(request) -> dict:
    if "json" in (request.content_type or ""):
        try:
            d = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return {}
        return d if isinstance(d, dict) else {}
    return {k: request.POST.get(k) for k in request.POST}


@csrf_exempt
def api_formulario(request, token):
    """POST de outro sistema (JSON ou formulário). Mesmos campos do formulário, com apelidos em inglês."""
    if request.method == "OPTIONS":
        return _cors(JsonResponse({}))
    if request.method != "POST":
        return _cors(JsonResponse({"erro": "Use POST."}, status=405))
    fm = FormularioCaptura.objects.filter(token=token, ativo=True).select_related("empresa").first()
    if fm is None:
        return _cors(JsonResponse({"erro": "Formulário não encontrado."}, status=404))
    if not permitir(f"formapi:{fm.id}", 600, 3600):
        return _cors(JsonResponse({"erro": "Limite de envios por hora atingido."}, status=429))
    dados = _json(request)
    consentiu = str(dados.get("consentimento") or dados.get("aceita_marketing") or "").lower() in ("1", "true", "sim", "on")
    ok, problema = _receber(fm, dados, consentiu=consentiu, origem_extra=str(dados.get("pagina") or "")[:200])
    if not ok:
        return _cors(JsonResponse({"erro": problema}, status=400))
    return _cors(JsonResponse({"ok": True}))


# ------------------------------------------------------------------ extensão

def _origem_extensao(request) -> str:
    o = request.META.get("HTTP_ORIGIN", "")
    return o if o.startswith(("chrome-extension://", "moz-extension://", "safari-web-extension://")) else ""


def _token(request):
    from leads.fontes import hash_token

    cab = request.META.get("HTTP_AUTHORIZATION", "")
    if not cab.startswith("Bearer "):
        return None
    return TokenCaptura.objects.filter(hash=hash_token(cab[7:].strip())).select_related("usuario", "empresa").first()


def _resposta_ext(request, dados, status=200):
    r = JsonResponse(dados, status=status)
    o = _origem_extensao(request)
    return _cors(r, o) if o else r


@csrf_exempt
def api_eu(request):
    if request.method == "OPTIONS":
        return _resposta_ext(request, {})
    t = _token(request)
    if t is None or not t.usuario.ativo:
        return _resposta_ext(request, {"erro": "Chave inválida. Gere outra no CRM em Leads → LinkedIn e páginas."}, 401)
    return _resposta_ext(request, {"usuario": t.usuario.nome, "empresa": t.empresa.nome})


@csrf_exempt
def api_captura(request):
    if request.method == "OPTIONS":
        return _resposta_ext(request, {})
    if request.method != "POST":
        return _resposta_ext(request, {"erro": "Use POST."}, 405)
    t = _token(request)
    if t is None or not t.usuario.ativo:
        return _resposta_ext(request, {"erro": "Chave inválida. Gere outra no CRM em Leads → LinkedIn e páginas."}, 401)
    from nucleo.permissoes import pode

    if not pode(t.usuario, "leads", "criar"):
        return _resposta_ext(request, {"erro": "Seu usuário não pode criar leads."}, 403)
    if not permitir(f"captura:{t.id}", 300, 3600):
        return _resposta_ext(request, {"erro": "Muitas capturas nesta hora. Espere um pouco."}, 429)
    d = _json(request)
    s = {k: str(d.get(k) or "")[:400] for k in ("organizacao", "cnpj", "email_empresa", "telefone", "site", "cidade", "uf",
                                                 "segmento", "linkedin_empresa", "funcionarios", "nome", "email",
                                                 "celular", "cargo", "linkedin", "nota", "url")}
    if not (s["organizacao"] or s["nome"] or s["email"] or s["linkedin"] or s["linkedin_empresa"]):
        return _resposta_ext(request, {"erro": "Nada para salvar: preencha pelo menos o nome ou a empresa."}, 400)
    url = s.pop("url")
    if "linkedin.com" in url.lower() and not re.search(r"linkedin\.com/(in|company)/", url, re.I):
        return _resposta_ext(request, {"erro": "Esta página do LinkedIn não é um perfil. Abra o perfil da pessoa ou a "
                                               "página da empresa e tente de novo."}, 400)
    origem = "LinkedIn (extensão)" if "linkedin.com" in url else "Página web (extensão)"
    if url:
        s["nota"] = " ".join(x for x in (s["nota"], f"Capturado de {url}") if x)
    r = cp.registrar(t.empresa, cp.Dados(origem=origem, **s), usuario=t.usuario)
    TokenCaptura.objects.filter(id=t.id).update(usado_em=timezone.now(), capturas=t.capturas + 1)
    alvo = r.contato or (r.pessoa.organizacao if r.pessoa else None)
    link = f"/admin/contatos/empresas/{alvo.id}" if alvo else (f"/admin/contatos/pessoas/{r.pessoa.id}" if r.pessoa else "")
    return _resposta_ext(request, {"ok": True, "novo": r.novo, "avisos": r.avisos,
                                   "link": request.build_absolute_uri(link) if link else ""})
