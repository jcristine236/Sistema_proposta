"""Cliente da API oficial do WhatsApp (WhatsApp Cloud API, da Meta).

Duas formas de ligar:
- Cadastro incorporado (padrão do SaaS): o cliente clica em "Conectar com o Facebook", escolhe a conta e o
  número, e o app da plataforma (META_APP_ID) recebe um token da conta dele.
- App próprio (avançado): o cliente informa o ID do número, da conta e um token permanente do app dele.
"""

import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

COFRE = "whatsapp.meta"
GRAPH = "https://graph.facebook.com"
HOSTS_MIDIA = (".fbsbx.com", ".facebook.com", ".whatsapp.net", ".fbcdn.net")
JANELA_HORAS = 24


class ErroMeta(Exception):
    def __init__(self, mensagem: str, status: int = 0, codigo: int = 0, temporario: bool = False):
        super().__init__(mensagem)
        self.status, self.codigo, self.temporario = status, codigo, temporario


# erros da Cloud API explicados em português (https://developers.facebook.com/docs/whatsapp/cloud-api/support/error-codes)
EXPLICA = {
    131047: "passaram mais de 24 horas desde a última mensagem do cliente: use um modelo aprovado",
    131026: "o número não tem WhatsApp ou não pode receber a mensagem",
    131051: "tipo de mensagem não aceito",
    131052: "não foi possível baixar a mídia",
    131056: "muitas mensagens para o mesmo número em pouco tempo",
    130429: "limite de envio da Meta atingido; tente em instantes",
    131048: "envio limitado pela Meta por qualidade baixa do número",
    132000: "a quantidade de variáveis não bate com o modelo",
    132001: "o modelo não existe nesse idioma ou não está aprovado",
    190: "o token de acesso expirou ou foi revogado; conecte de novo",
    100: "parâmetro inválido",
}


def versao() -> str:
    return settings.META_GRAPH_VERSION or "v23.0"


def plataforma_configurada() -> bool:
    """O app da plataforma está pronto para o cadastro incorporado."""
    return bool(settings.META_APP_ID and settings.META_APP_SECRET and settings.META_WA_CONFIG_ID)


def dados(empresa, cfg) -> dict:
    from integracoes import cofre

    seg = cofre.ler(empresa, COFRE) or {}
    if not (cfg and cfg.phone_number_id and seg.get("token")):
        raise ErroMeta("API oficial do WhatsApp não conectada.")
    return {"token": seg["token"], "phone": cfg.phone_number_id, "waba": cfg.waba_id}


def _explicar(r: dict, status: int) -> ErroMeta:
    e = (r or {}).get("error") or {}
    codigo = int(e.get("code") or 0)
    sub = int(e.get("error_subcode") or 0)
    texto = EXPLICA.get(codigo) or EXPLICA.get(sub) or e.get("error_user_msg") or e.get("message") or "erro"
    temporario = status in (429, 500, 502, 503, 504) or codigo in (130429, 131056, 1, 2, 4)
    return ErroMeta(f"Meta {status or ''}: {texto}"[:300], status, codigo, temporario)


def _abrir(req, timeout):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (host fixo da Meta)
            return r.status, r.read(30_000_000), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        corpo = e.read(8000)
        try:
            r = json.loads(corpo)
        except ValueError:
            r = {"error": {"message": corpo[:200].decode("utf-8", "replace")}}
        raise _explicar(r, e.code) from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ErroMeta(f"Sem conexão com a Meta ({e})"[:300], temporario=True) from e


def _req(token: str, metodo: str, caminho: str, corpo=None, params=None, timeout=30) -> dict:
    url = f"{GRAPH}/{versao()}/{caminho.lstrip('/')}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    cab = {"Accept": "application/json"}
    if token:
        cab["Authorization"] = f"Bearer {token}"
    dados_ = None
    if corpo is not None:
        dados_ = json.dumps(corpo).encode()
        cab["Content-Type"] = "application/json"
    _, bruto, _ = _abrir(urllib.request.Request(url, data=dados_, method=metodo, headers=cab), timeout)
    try:
        return json.loads(bruto or b"{}")
    except ValueError as e:
        raise ErroMeta("Resposta inválida da Meta.") from e


def _id(r: dict) -> str:
    return ((r.get("messages") or [{}])[0].get("id")) or ""


# ------------------------------------------------------------------ conexão

def trocar_codigo(codigo: str) -> str:
    """Cadastro incorporado: troca o código do login pelo token da conta do cliente."""
    r = _req("", "GET", "oauth/access_token", params={
        "client_id": settings.META_APP_ID, "client_secret": settings.META_APP_SECRET, "code": codigo})
    token = r.get("access_token") or ""
    if not token:
        raise ErroMeta("A Meta não devolveu o token de acesso.")
    return token


def assinar_app(token: str, waba_id: str) -> None:
    """Faz a conta do cliente mandar os eventos (mensagens, status) para o webhook do app."""
    _req(token, "POST", f"{waba_id}/subscribed_apps")


def registrar_numero(token: str, phone_id: str) -> str:
    """Ativa o número na Cloud API. Devolve o PIN da verificação em duas etapas criado aqui."""
    pin = f"{secrets.randbelow(10**6):06d}"
    _req(token, "POST", f"{phone_id}/register", {"messaging_product": "whatsapp", "pin": pin})
    return pin


def numero_info(token: str, phone_id: str) -> dict:
    return _req(token, "GET", phone_id, params={"fields": "display_phone_number,verified_name,quality_rating"})


def remover_app(token: str, waba_id: str) -> None:
    _req(token, "DELETE", f"{waba_id}/subscribed_apps")


# ------------------------------------------------------------------ envio

def enviar_texto(d: dict, numero: str, texto: str) -> str:
    return _id(_req(d["token"], "POST", f"{d['phone']}/messages", {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": numero, "type": "text",
        "text": {"body": texto, "preview_url": False}}))


def _tipo(mime: str) -> str:
    if mime in ("image/jpeg", "image/png"):
        return "image"
    if mime in ("video/mp4", "video/3gpp"):
        return "video"
    if mime in ("audio/aac", "audio/mp4", "audio/mpeg", "audio/amr", "audio/ogg"):
        return "audio"
    return "document"


def subir_midia(d: dict, arquivo: dict) -> str:
    limite = "----crm" + secrets.token_hex(12)
    mime = arquivo.get("mime") or "application/octet-stream"
    nome = re.sub(r'["\r\n]', "", arquivo["nome"])[:120]
    partes = []
    for campo, valor in (("messaging_product", "whatsapp"), ("type", mime)):
        partes.append(f'--{limite}\r\nContent-Disposition: form-data; name="{campo}"\r\n\r\n{valor}\r\n'.encode())
    partes.append(f'--{limite}\r\nContent-Disposition: form-data; name="file"; filename="{nome}"\r\n'
                  f"Content-Type: {mime}\r\n\r\n".encode() + arquivo["conteudo"] + b"\r\n")
    partes.append(f"--{limite}--\r\n".encode())
    req = urllib.request.Request(f"{GRAPH}/{versao()}/{d['phone']}/media", data=b"".join(partes), method="POST",
                                 headers={"Authorization": f"Bearer {d['token']}",
                                          "Content-Type": f"multipart/form-data; boundary={limite}"})
    _, bruto, _ = _abrir(req, 120)
    mid = json.loads(bruto or b"{}").get("id") or ""
    if not mid:
        raise ErroMeta("A Meta não aceitou o arquivo.")
    return mid


def enviar_midia(d: dict, numero: str, arquivo: dict, legenda: str = "") -> str:
    tipo = _tipo(arquivo.get("mime") or "")
    corpo = {"id": subir_midia(d, arquivo)}
    if tipo == "document":
        corpo["filename"] = arquivo["nome"][:120]
    if legenda and tipo != "audio":
        corpo["caption"] = legenda[:1000]
    return _id(_req(d["token"], "POST", f"{d['phone']}/messages", {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": numero, "type": tipo, tipo: corpo}))


# ------------------------------------------------------------------ modelos (templates)

VARIAVEL = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


def _modelo_util(t: dict) -> dict | None:
    """Modelos que o CRM sabe preencher: corpo com variáveis de texto, cabeçalho sem mídia/variável e
    botões sem variável."""
    corpo = ""
    for c in t.get("components") or []:
        tipo = (c.get("type") or "").upper()
        if tipo == "BODY":
            corpo = c.get("text") or ""
        elif tipo == "HEADER" and ((c.get("format") or "TEXT").upper() != "TEXT" or VARIAVEL.search(c.get("text") or "")):
            return None
        elif tipo == "BUTTONS" and any(VARIAVEL.search(b.get("url") or "") for b in c.get("buttons") or []):
            return None
    if not corpo:
        return None
    variaveis = list(dict.fromkeys(VARIAVEL.findall(corpo)))
    return {"nome": t.get("name", ""), "idioma": t.get("language", "pt_BR"), "categoria": t.get("category", ""),
            "corpo": corpo, "variaveis": variaveis, "nomeadas": (t.get("parameter_format") or "").upper() == "NAMED"}


def modelos(d: dict) -> list[dict]:
    if not d.get("waba"):
        return []
    r = _req(d["token"], "GET", f"{d['waba']}/message_templates", params={
        "fields": "name,language,status,category,components,parameter_format", "status": "APPROVED", "limit": 200})
    saida = [m for m in (_modelo_util(t) for t in r.get("data") or [] if t.get("status") == "APPROVED") if m]
    return sorted(saida, key=lambda m: (m["nome"], m["idioma"]))


def preencher_modelo(corpo: str, variaveis: list, valores: list) -> str:
    mapa = dict(zip(variaveis, valores, strict=False))
    return VARIAVEL.sub(lambda m: mapa.get(m.group(1), m.group(0)), corpo)


def enviar_modelo(d: dict, numero: str, modelo: dict, valores: list) -> str:
    comp = []
    if modelo["variaveis"]:
        params = []
        for nome, valor in zip(modelo["variaveis"], valores, strict=False):
            p = {"type": "text", "text": (valor or "-")[:1000]}
            if modelo.get("nomeadas"):
                p["parameter_name"] = nome
            params.append(p)
        comp.append({"type": "body", "parameters": params})
    return _id(_req(d["token"], "POST", f"{d['phone']}/messages", {
        "messaging_product": "whatsapp", "to": numero, "type": "template",
        "template": {"name": modelo["nome"], "language": {"code": modelo["idioma"]}, "components": comp}}))


# ------------------------------------------------------------------ mídia recebida

def baixar_midia(d: dict, midia_id: str, limite: int) -> tuple[bytes, str]:
    info = _req(d["token"], "GET", midia_id)
    url, mime = info.get("url") or "", (info.get("mime_type") or "application/octet-stream").split(";")[0]
    if int(info.get("file_size") or 0) > limite:
        raise ValueError("grande demais")
    host = urllib.parse.urlsplit(url).hostname or ""
    if not url.startswith("https://") or not host.endswith(HOSTS_MIDIA):
        raise ErroMeta("Endereço de mídia inesperado.")
    _, bruto, _ = _abrir(urllib.request.Request(url, headers={"Authorization": f"Bearer {d['token']}"}), 120)
    if len(bruto) > limite:
        raise ValueError("grande demais")
    return bruto, mime


# ------------------------------------------------------------------ webhook

def assinatura_ok(corpo: bytes, cabecalho: str, segredo: str) -> bool:
    import hashlib
    import hmac

    if not (segredo and cabecalho.startswith("sha256=")):
        return False
    esperado = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecalho[7:])
