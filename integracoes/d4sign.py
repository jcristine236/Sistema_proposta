"""D4Sign: contrato a partir do modelo da empresa e status pelo webhook (src/lib/d4sign.ts).

Fluxo: criar documento pelo modelo (template) -> cadastrar signatários (cliente + empresa)
-> enviar para assinatura. Credenciais no .env; cofre, modelo e signatário da empresa
ficam em Empresa.d4sign. API v1: https://docapi.d4sign.com.br
"""

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.utils import timezone

from nucleo.formato import brl, data_br


class D4SignErro(Exception):
    pass


def pronto(cfg: dict | None) -> bool:
    """True quando o D4Sign está pronto para a empresa (credenciais no servidor + config da empresa)."""
    cfg = cfg or {}
    return bool(settings.D4SIGN_TOKEN_API and cfg.get("cofre") and cfg.get("template") and cfg.get("signatarioEmail"))


def ambiente() -> str:
    return "produção" if settings.D4SIGN_AMBIENTE == "producao" else "sandbox"


def _base() -> str:
    if settings.D4SIGN_BASE_URL:
        return settings.D4SIGN_BASE_URL.rstrip("/")
    return ("https://secure.d4sign.com.br/api/v1" if settings.D4SIGN_AMBIENTE == "producao"
            else "https://sandbox.d4sign.com.br/api/v1")


def _chamar(caminho: str, corpo: dict) -> dict:
    q = {"tokenAPI": settings.D4SIGN_TOKEN_API}
    if settings.D4SIGN_CRYPT_KEY:
        q["cryptKey"] = settings.D4SIGN_CRYPT_KEY
    req = urllib.request.Request(f"{_base()}{caminho}?{urllib.parse.urlencode(q)}", data=json.dumps(corpo).encode(),
                                 method="POST", headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            texto = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        texto = e.read().decode("utf-8", "replace")
        try:
            d = json.loads(texto)
        except ValueError:
            d = {}
        msg = (d.get("message") or d.get("error")) if isinstance(d, dict) else None
        raise D4SignErro(f"D4Sign ({caminho}): {msg or texto or f'HTTP {e.code}'}") from None
    except OSError as e:
        raise D4SignErro(f"D4Sign ({caminho}): {e}") from None
    except Exception as e:  # noqa: BLE001 — ex.: InvalidURL, cuja mensagem traz a URL com o token
        raise D4SignErro(f"D4Sign ({caminho}): requisição inválida ({type(e).__name__}).") from None
    try:
        dados = json.loads(texto) if texto else {}
    except ValueError:
        dados = {"raw": texto}
    return dados if isinstance(dados, dict) else {"lista": dados}


def _get(caminho: str):
    """GET autenticado (ex.: listar signatários, obter link de assinatura)."""
    q = {"tokenAPI": settings.D4SIGN_TOKEN_API}
    if settings.D4SIGN_CRYPT_KEY:
        q["cryptKey"] = settings.D4SIGN_CRYPT_KEY
    req = urllib.request.Request(f"{_base()}{caminho}?{urllib.parse.urlencode(q)}",
                                 method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            texto = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        texto = e.read().decode("utf-8", "replace")
        raise D4SignErro(f"D4Sign ({caminho}): HTTP {e.code} {texto[:200]}") from None
    except OSError as e:
        raise D4SignErro(f"D4Sign ({caminho}): {e}") from None
    except Exception as e:  # noqa: BLE001 — ex.: InvalidURL traz a URL com o token
        raise D4SignErro(f"D4Sign ({caminho}): requisição inválida ({type(e).__name__}).") from None
    try:
        return json.loads(texto) if texto else []
    except ValueError:
        return []


def _campos_do_contrato(dc: dict, p, cfg: dict) -> dict:
    valores = {
        "razaoSocial": dc.get("razaoSocial") or "", "cnpj": dc.get("cnpj") or "", "nomeSocio": dc.get("nomeSocio") or "",
        "email": dc.get("email") or "", "whatsapp": dc.get("whatsapp") or "",
        "cliente": p.cliente_nome, "codigo": p.codigo, "titulo": p.titulo,
        "valorMensal": brl(p.valor_mensal) if p.valor_mensal else "",
        "valorUnico": brl(p.valor_unico) if p.valor_unico else "",
        "data": data_br(timezone.localdate()),
    }
    mapa = cfg.get("campos") if isinstance(cfg.get("campos"), dict) else {}
    return {str(mapa.get(k) or k): v for k, v in valores.items()}  # sem mapeamento: usa a própria chave


def gerar_contrato(empresa, proposta) -> dict:
    """Cria o contrato no D4Sign, cadastra os signatários e envia para assinatura."""
    cfg = empresa.d4sign or {}
    if not pronto(cfg):
        raise D4SignErro("D4Sign não configurado para esta empresa.")
    dc = proposta.dados_contratacao or {}
    if not dc.get("email"):
        raise D4SignErro("A proposta não tem os dados de contratação (e-mail do cliente).")
    criado = _chamar(f"/documents/{cfg['cofre']}/makedocumentbytemplate", {
        "name_document": f"Contrato {proposta.codigo} — {proposta.cliente_nome}",
        "templates": {cfg["template"]: _campos_do_contrato(dc, proposta, cfg)},
    })
    uuid = str(criado.get("uuid") or criado.get("uuidDoc") or "")
    if not uuid:
        raise D4SignErro("D4Sign não retornou o identificador do documento.")
    assinante = {"act": "1", "foreign": "0", "certificadoicpbr": "0", "assinatura_presencial": "0"}
    _chamar(f"/documents/{uuid}/createlist", {"signers": [
        {"email": dc["email"], **assinante}, {"email": cfg["signatarioEmail"], **assinante}]})
    _chamar(f"/documents/{uuid}/sendtosigner", {
        "message": f"Contrato referente à proposta {proposta.codigo}.", "skip_email": "0", "workflow": "0"})
    return {"uuid": uuid, "status": "ENVIADO", "enviadoEm": timezone.now().isoformat().replace("+00:00", "Z"),
            "signatarios": [dc["email"], cfg["signatarioEmail"]]}


def anexar_pdf(uuid: str, nome: str, conteudo: bytes) -> None:
    """Anexa um PDF (bytes) ao documento principal no D4Sign (uploadslavebinary)."""
    b64 = base64.b64encode(conteudo).decode("ascii")
    _chamar(f"/documents/{uuid}/uploadslavebinary", {
        "base64_binary_file": f"data:application/pdf;base64,{b64}",
        "mime_type": "application/pdf",
        "name": nome if nome.lower().endswith(".pdf") else f"{nome}.pdf",
    })


def _url_no_objeto(obj) -> str:
    """Procura uma URL de assinatura dentro da resposta do D4Sign (formato varia)."""
    if isinstance(obj, str):
        return obj if obj.startswith("http") else ""
    if isinstance(obj, dict):
        for chave in ("url", "link", "message", "signature", "signature_link", "urlSign"):
            v = obj.get(chave)
            if isinstance(v, str) and v.startswith("http"):
                return v
        for v in obj.values():
            achado = _url_no_objeto(v)
            if achado:
                return achado
    elif isinstance(obj, list):
        for v in obj:
            achado = _url_no_objeto(v)
            if achado:
                return achado
    return ""


def _signatarios(uuid: str) -> list[dict]:
    """Lista os signatários do documento (para obter a key-signer de cada um)."""
    dados = _get(f"/documents/{uuid}/list")
    bruto = dados.get("list") if isinstance(dados, dict) else dados
    if not isinstance(bruto, list):
        bruto = [bruto] if bruto else []
    return [s for s in bruto if isinstance(s, dict) and (s.get("email") or s.get("e-mail"))]


def _key_signer(s: dict) -> str:
    for k in ("key_signer", "key-signer", "key", "keySigner"):
        if s.get(k):
            return str(s[k])
    return ""


def link_de_assinatura(uuid: str, email: str) -> str:
    """Link exclusivo de assinatura do signatário (para redirecionar o cliente).
    Disponível só após o envio (sendtosigner). Devolve "" se não encontrar."""
    email = (email or "").strip().lower()
    alvo = next((s for s in _signatarios(uuid)
                 if str(s.get("email") or s.get("e-mail") or "").strip().lower() == email), None)
    key = _key_signer(alvo) if alvo else ""
    if not key:
        return ""
    try:
        ident = base64.b64decode(key).decode("utf-8", "replace").strip() or key
    except (ValueError, UnicodeError):
        ident = key
    try:
        resp = _get(f"/documents/{uuid}/signaturelink/{urllib.parse.quote(ident, safe='')}")
    except D4SignErro:
        return ""
    return _url_no_objeto(resp)


def assinatura_online(empresa, proposta, pdf_bytes: bytes | None = None) -> dict:
    """Fluxo de aceite online: cria o termo pelo template, anexa o PDF da proposta,
    cadastra os signatários e, sem disparar e-mail, devolve o link para redirecionar
    o cliente ao D4Sign. Mantém a estrutura salva em Proposta.contrato."""
    cfg = empresa.d4sign or {}
    if not pronto(cfg):
        raise D4SignErro("D4Sign não configurado para esta empresa.")
    dc = proposta.dados_contratacao or {}
    email_cliente = (dc.get("email") or "").strip().lower()
    if not email_cliente:
        raise D4SignErro("Sem e-mail do cliente para a assinatura.")
    criado = _chamar(f"/documents/{cfg['cofre']}/makedocumentbytemplate", {
        "name_document": f"Termo de aceite {proposta.codigo} · {proposta.cliente_nome}",
        "templates": {cfg["template"]: _campos_do_contrato(dc, proposta, cfg)},
    })
    uuid = str(criado.get("uuid") or criado.get("uuidDoc") or "")
    if not uuid:
        raise D4SignErro("D4Sign não retornou o identificador do documento.")
    if pdf_bytes:
        try:
            anexar_pdf(uuid, f"Proposta {proposta.codigo}", pdf_bytes)
        except D4SignErro:
            pass  # o anexo falhar não deve impedir a assinatura
    assinante = {"act": "1", "foreign": "0", "certificadoicpbr": "0", "assinatura_presencial": "0"}
    _chamar(f"/documents/{uuid}/createlist", {"signers": [
        {"email": email_cliente, **assinante}, {"email": cfg["signatarioEmail"], **assinante}]})
    _chamar(f"/documents/{uuid}/sendtosigner", {
        "message": f"Termo de aceite da proposta {proposta.codigo}.", "skip_email": "1", "workflow": "0"})
    link = link_de_assinatura(uuid, email_cliente)
    return {"uuid": uuid, "status": "ENVIADO", "enviadoEm": timezone.now().isoformat().replace("+00:00", "Z"),
            "signatarios": [email_cliente, cfg["signatarioEmail"]], "linkAssinatura": link}


# type_post numérico do D4Sign: 1 = documento finalizado, 3 = cancelado (2 e 4 não mudam o status)
_CODIGOS = {"1": "ASSINADO", "3": "CANCELADO"}


def status_do_webhook(payload: dict) -> str | None:
    bruto = next((payload[k] for k in ("type_post", "type", "message", "status") if payload.get(k) not in (None, "")), "")
    tipo = str(bruto).strip().lower()
    if tipo in _CODIGOS:
        return _CODIGOS[tipo]
    if re.search(r"finaliz|assinado|signed|concl", tipo):
        return "ASSINADO"
    if "cancel" in tipo:
        return "CANCELADO"
    return None
