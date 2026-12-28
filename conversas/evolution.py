"""Cliente da Evolution API (WhatsApp não oficial, conectado por QR code).

No SaaS, a plataforma mantém um servidor Evolution (EVOLUTION_URL/EVOLUTION_APIKEY) e cada empresa ganha
uma instância própria: o cliente só vê o QR code. Quem tiver servidor próprio pode informá-lo (avançado).
O CRM cria a instância, mostra o QR code, cadastra o webhook e envia por ela.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

COFRE = "whatsapp.evolution"
EVENTOS = ["MESSAGES_UPSERT", "MESSAGES_UPDATE", "CONNECTION_UPDATE"]


class ErroWhatsapp(Exception):
    def __init__(self, mensagem: str, status: int = 0):
        super().__init__(mensagem)
        self.status = status


def plataforma_configurada() -> bool:
    """A plataforma tem um servidor Evolution próprio: o cliente só escaneia o QR code."""
    from django.conf import settings

    return bool(settings.EVOLUTION_URL and settings.EVOLUTION_APIKEY)


def nome_instancia(empresa) -> str:
    """Uma instância por empresa no servidor da plataforma; o sufixo aleatório evita adivinhar o nome."""
    import secrets

    return f"crm-{empresa.slug}-{secrets.token_hex(4)}"[:60]


def dados(empresa, cfg) -> dict:
    """Servidor próprio do cliente (cfg.url, chave no cofre) ou o da plataforma (settings)."""
    from django.conf import settings

    from integracoes import cofre

    if not (cfg and cfg.instancia):
        raise ErroWhatsapp("WhatsApp não configurado.")
    if cfg.url:
        chave = (cofre.ler(empresa, COFRE) or {}).get("chave", "")
        if not chave:
            raise ErroWhatsapp("WhatsApp não configurado.")
        return {"url": cfg.url.rstrip("/"), "chave": chave, "instancia": cfg.instancia}
    if not plataforma_configurada():
        raise ErroWhatsapp("O WhatsApp pelo QR code ainda não está disponível nesta plataforma.")
    return {"url": settings.EVOLUTION_URL.rstrip("/"), "chave": settings.EVOLUTION_APIKEY, "instancia": cfg.instancia}


def _req(d: dict, metodo: str, caminho: str, corpo=None, timeout: int = 25) -> dict:
    url = d["url"] + caminho
    if not url.startswith(("https://", "http://")):
        raise ErroWhatsapp("Endereço da Evolution API inválido.")
    cab = {"apikey": d["chave"], "Accept": "application/json"}
    corpo_bytes = None
    if corpo is not None:
        corpo_bytes = json.dumps(corpo).encode()
        cab["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=corpo_bytes, method=metodo, headers=cab)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (endereço informado pelo administrador)
            texto = r.read(5_000_000).decode("utf-8", "replace")
            return json.loads(texto) if texto.strip() else {}
    except urllib.error.HTTPError as e:
        texto = e.read(4000).decode("utf-8", "replace")
        try:
            r = json.loads(texto)
            msg = r.get("response", {}).get("message") if isinstance(r.get("response"), dict) else r.get("message")
            if isinstance(msg, list):
                msg = "; ".join(str(x) for x in msg)
        except ValueError:
            msg = texto[:200]
        if e.code == 401:
            msg = "chave da API recusada"
        raise ErroWhatsapp(f"Evolution API {e.code}: {msg or 'erro'}"[:300], e.code) from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise ErroWhatsapp(f"Sem conexão com a Evolution API ({e})"[:300]) from e


def _inst(d) -> str:
    return urllib.parse.quote(d["instancia"], safe="")


def criar_instancia(d) -> dict:
    return _req(d, "POST", "/instance/create", {"instanceName": d["instancia"], "integration": "WHATSAPP-BAILEYS",
                                                 "qrcode": True})


def conectar(d) -> dict:
    """QR code para escanear: {"base64": "data:image/png;base64,...", "code", "pairingCode"}."""
    return _req(d, "GET", f"/instance/connect/{_inst(d)}")


def estado(d) -> str:
    r = _req(d, "GET", f"/instance/connectionState/{_inst(d)}")
    return ((r.get("instance") or r).get("state") or "").lower()


def definir_webhook(d, url: str) -> dict:
    return _req(d, "POST", f"/webhook/set/{_inst(d)}", {"webhook": {
        "enabled": True, "url": url, "byEvents": False, "base64": True, "events": EVENTOS}})


def desconectar(d) -> dict:
    return _req(d, "DELETE", f"/instance/logout/{_inst(d)}")


def apagar_instancia(d) -> dict:
    return _req(d, "DELETE", f"/instance/delete/{_inst(d)}")


def enviar_texto(d, numero: str, texto: str) -> str:
    r = _req(d, "POST", f"/message/sendText/{_inst(d)}", {"number": numero, "text": texto})
    return ((r.get("key") or {}).get("id") or "")


def enviar_midia(d, numero: str, arquivo: dict, legenda: str = "") -> str:
    import base64

    mime = arquivo.get("mime") or "application/octet-stream"
    tipo = "image" if mime.startswith("image/") else "video" if mime.startswith("video/") else "document"
    r = _req(d, "POST", f"/message/sendMedia/{_inst(d)}", {
        "number": numero, "mediatype": tipo, "mimetype": mime, "caption": legenda, "fileName": arquivo["nome"],
        "media": base64.b64encode(arquivo["conteudo"]).decode()}, timeout=120)
    return ((r.get("key") or {}).get("id") or "")
