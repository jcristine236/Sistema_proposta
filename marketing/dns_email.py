"""Consultas de DNS para e-mail: o domínio do destinatário recebe mensagens? (MX)"""

import logging

from django.conf import settings
from django.core.cache import cache

log = logging.getLogger("marketing")


def resolver(tempo: float = 4.0):
    import dns.resolver

    r = dns.resolver.Resolver()
    r.lifetime = tempo
    return r


def dominio_recebe(email: str) -> bool:
    """False só quando o DNS diz com certeza que o domínio não existe ou não recebe e-mail.
    Em dúvida (sem internet, DNS lento), deixa passar."""
    if not getattr(settings, "VERIFICAR_DNS_EMAIL", True) or "@" not in (email or ""):
        return True
    dominio = email.rsplit("@", 1)[1].lower()
    chave = f"mx:{dominio}"
    guardado = cache.get(chave)
    if guardado is not None:
        return guardado
    import dns.exception
    import dns.resolver

    r = resolver()
    try:
        r.resolve(dominio, "MX")
        ok = True
    except dns.resolver.NXDOMAIN:
        ok = False
    except dns.resolver.NoAnswer:
        try:
            r.resolve(dominio, "A")
            ok = True
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            ok = False
        except dns.exception.DNSException:
            return True
    except dns.exception.DNSException:
        return True
    cache.set(chave, ok, 24 * 3600)
    return ok
