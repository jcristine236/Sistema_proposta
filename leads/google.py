"""Busca de empresas no Google Maps (Places API "New", Text Search). A chave da API fica no cofre da
empresa (provedor "google.places"). Cada busca de até 20 resultados é cobrada pelo Google
(ver deploy/README.md: Busca no Google Maps)."""

import json
import re
import urllib.error
import urllib.request

from integracoes import cofre

COFRE = "google.places"
URL = "https://places.googleapis.com/v1/places:searchText"
CAMPOS = ",".join(["places.id", "places.displayName", "places.formattedAddress", "places.addressComponents",
                   "places.nationalPhoneNumber", "places.internationalPhoneNumber", "places.websiteUri",
                   "places.primaryTypeDisplayName", "places.googleMapsUri", "places.businessStatus",
                   "places.rating", "places.userRatingCount", "nextPageToken"])


class ErroGoogle(Exception):
    pass


def chave(empresa) -> str:
    d = cofre.ler(empresa, COFRE) or {}
    return d.get("chave", "")


def _post(k: str, corpo: dict) -> dict:
    req = urllib.request.Request(URL, data=json.dumps(corpo).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Goog-Api-Key": k,
                                          "X-Goog-FieldMask": CAMPOS})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        if e.code in (401, 403):
            raise ErroGoogle("O Google recusou a chave. Confira se a Places API (New) está ativada no projeto, "
                             "se o faturamento está ligado e se a chave não tem restrição de site. " + msg[:200]) from e
        if e.code == 429:
            raise ErroGoogle("Limite de buscas do Google atingido. Tente mais tarde ou aumente a cota.") from e
        raise ErroGoogle(f"Erro do Google ({e.code}): {msg[:200]}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise ErroGoogle("Não consegui falar com o Google agora. Tente de novo.") from e


def _componente(comps: list, tipo: str, curto: bool = False) -> str:
    for c in comps or []:
        if tipo in (c.get("types") or []):
            return c.get("shortText" if curto else "longText") or ""
    return ""


def buscar(empresa, texto: str, pagina: str = "") -> tuple[list[dict], str]:
    """(lugares, token da próxima página). Ex.: texto = "clínicas odontológicas em Campinas"."""
    k = chave(empresa)
    if not k:
        raise ErroGoogle("Cadastre a chave da API do Google Maps primeiro.")
    corpo = {"textQuery": texto[:200], "languageCode": "pt-BR", "regionCode": "BR", "pageSize": 20}
    if pagina:
        corpo["pageToken"] = pagina
    r = _post(k, corpo)
    saida = []
    for p in r.get("places") or []:
        comps = p.get("addressComponents") or []
        tel = p.get("nationalPhoneNumber") or ""
        saida.append({
            "id": p.get("id", "")[:200],
            "nome": ((p.get("displayName") or {}).get("text") or "")[:200],
            "endereco": (p.get("formattedAddress") or "")[:300],
            "cidade": _componente(comps, "administrative_area_level_2")[:80],
            "uf": _componente(comps, "administrative_area_level_1", curto=True)[:2].upper(),
            "telefone": re.sub(r"[^\d()+\- ]", "", tel)[:20],
            "site": (p.get("websiteUri") or "")[:200],
            "categoria": ((p.get("primaryTypeDisplayName") or {}).get("text") or "")[:80],
            "mapa": (p.get("googleMapsUri") or "")[:300],
            "nota": p.get("rating"),
            "avaliacoes": p.get("userRatingCount"),
            "fechado": p.get("businessStatus") in ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"),
        })
    return saida, r.get("nextPageToken", "")
