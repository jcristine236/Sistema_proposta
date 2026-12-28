"""Lê o site de uma empresa (página inicial e a de contato) para achar e-mail, CNPJ, telefone e o
LinkedIn da empresa. Só acessa endereços públicos da internet (nada da rede interna), com tempo e
tamanho limitados."""

import ipaddress
import re
import socket
import urllib.error
import urllib.request
from html import unescape
from urllib.parse import urljoin, urlsplit

from leads.captura import dominio

TEMPO, MAXIMO, REDIRECIONAMENTOS = 8, 600_000, 3
PAGINAS_CONTATO = ("contato", "fale-conosco", "contact", "contato.html", "sobre", "quem-somos")
_EMAIL = re.compile(r"[a-z0-9][a-z0-9._%+-]{0,63}@[a-z0-9.-]+\.[a-z]{2,24}", re.I)
_CNPJ = re.compile(r"\b(\d{2})\.?(\d{3})\.?(\d{3})/?(\d{4})-?(\d{2})\b")
_LINKEDIN = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/company/[^\"'\s<>?#]+", re.I)
_IGNORAR = ("sentry", "wixpress", "example", "exemplo", "seudominio", "seuemail", "email.com", "domain", "godaddy",
            "@2x", ".png", ".jpg", ".gif", ".webp", ".svg")


class Bloqueado(Exception):
    pass


def _publico(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


class _SemRedirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_abridor = urllib.request.build_opener(_SemRedirecionar)


def baixar(url: str) -> tuple[str, str]:
    """(url final, html). Segue até 3 redirecionamentos, checando cada destino."""
    for _ in range(REDIRECIONAMENTOS + 1):
        partes = urlsplit(url)
        if partes.scheme not in ("http", "https") or not partes.hostname:
            raise Bloqueado("Endereço inválido.")
        if partes.port not in (None, 80, 443):
            raise Bloqueado("Porta não permitida.")
        if not _publico(partes.hostname):
            raise Bloqueado("Endereço fora da internet pública.")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; CRM-leads/1.0)",
                                                   "Accept": "text/html,application/xhtml+xml"})
        try:
            with _abridor.open(req, timeout=TEMPO) as r:
                tipo = r.headers.get("Content-Type", "")
                if "html" not in tipo and "text" not in tipo:
                    return url, ""
                bruto = r.read(MAXIMO)
                charset = r.headers.get_content_charset() or "utf-8"
                return url, bruto.decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urljoin(url, e.headers["Location"])
                continue
            raise
    raise Bloqueado("Redirecionamentos demais.")


def extrair(html: str, dom: str = "") -> dict:
    texto = unescape(html)
    emails = []
    for e in _EMAIL.findall(texto.replace("[at]", "@").replace("(at)", "@")):
        e = e.lower().strip(".")
        if any(x in e for x in _IGNORAR) or e in emails:
            continue
        emails.append(e)
    # Do próprio domínio primeiro; depois os outros
    emails.sort(key=lambda e: (0 if dom and e.endswith("@" + dom) else 1))
    cnpjs = []
    for m in _CNPJ.finditer(texto):
        c = "".join(m.groups())
        if c not in cnpjs:
            cnpjs.append(c)
    li = _LINKEDIN.search(texto)
    return {"emails": emails[:10], "cnpjs": cnpjs[:5], "linkedin": li.group(0).rstrip("/") if li else ""}


def _inicial(site: str) -> tuple[str, str]:
    """Abre a página inicial; sem esquema, tenta https e depois http."""
    tentativas = [site] if "://" in site else ["https://" + site, "http://" + site]
    erro = None
    for u in tentativas:
        try:
            return baixar(u)
        except Bloqueado:
            raise
        except Exception as e:  # noqa: BLE001 — fora do ar, certificado, 404...
            erro = e
    raise Bloqueado(f"Não consegui abrir o site ({type(erro).__name__}).")


def ler_site(site: str) -> dict:
    """Junta o que achou na página inicial e nas páginas de contato."""
    achado = {"emails": [], "cnpjs": [], "linkedin": "", "erro": ""}
    site = (site or "").strip()
    if not site:
        achado["erro"] = "Sem site."
        return achado
    try:
        url, html = _inicial(site)
    except Bloqueado as e:
        achado["erro"] = str(e)
        return achado
    dom = dominio(url)

    def juntar(h):
        x = extrair(h, dom)
        for k in ("emails", "cnpjs"):
            achado[k] += [v for v in x[k] if v not in achado[k]]
        achado["linkedin"] = achado["linkedin"] or x["linkedin"]

    juntar(html)
    base = url if url.endswith("/") else url + "/"
    for p in PAGINAS_CONTATO:
        if achado["emails"] and achado["cnpjs"]:
            break
        try:
            juntar(baixar(urljoin(base, p))[1])
        except Exception:  # noqa: BLE001 — página que não existe
            continue
    achado["emails"].sort(key=lambda e: (0 if e.endswith("@" + dom) else 1))
    return achado
