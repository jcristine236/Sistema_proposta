"""Busca de endereços informados pelo usuário (ex.: calendário iCal) só na internet pública.

Nada de rede interna (localhost, 10.x, 192.168.x, metadados de nuvem): cada destino, inclusive de
redirecionamento, é conferido antes. Tempo e tamanho limitados.
"""

import ipaddress
import socket
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit


class Bloqueado(Exception):
    pass


def publico(host: str) -> bool:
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


def baixar(url: str, *, maximo: int = 2_000_000, tempo: int = 15, redirecionamentos: int = 3,
           aceitar: str = "*/*") -> bytes:
    """Conteúdo de `url` (https/http público). Levanta Bloqueado ou urllib.error.URLError."""
    for _ in range(redirecionamentos + 1):
        partes = urlsplit(url)
        if partes.scheme not in ("http", "https") or not partes.hostname:
            raise Bloqueado("Endereço inválido.")
        if partes.port not in (None, 80, 443):
            raise Bloqueado("Porta não permitida.")
        if not publico(partes.hostname):
            raise Bloqueado("Endereço fora da internet pública.")
        req = urllib.request.Request(url, headers={"User-Agent": "CRM-calendario/1.0", "Accept": aceitar})
        try:
            with _abridor.open(req, timeout=tempo) as r:
                bruto = r.read(maximo + 1)
                if len(bruto) > maximo:
                    raise Bloqueado("Arquivo grande demais.")
                return bruto
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urljoin(url, e.headers["Location"])
                continue
            raise
    raise Bloqueado("Redirecionamentos demais.")
