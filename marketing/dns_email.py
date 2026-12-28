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


def mx(dominio: str) -> tuple[str, list[str]]:
    """("ok", servidores em ordem de preferência) | ("nao_existe", []) | ("sem_email", []) |
    ("nulo", []) — MX nulo (RFC 7505): o domínio declara que não recebe e-mail | ("?", []) — DNS sem resposta."""
    dominio = (dominio or "").strip().lower().rstrip(".")
    if not getattr(settings, "VERIFICAR_DNS_EMAIL", True):
        return "?", []
    chave = f"mx2:{dominio}"
    guardado = cache.get(chave)
    if guardado is not None:
        return tuple(guardado)
    import dns.exception
    import dns.resolver

    r = resolver()
    try:
        respostas = sorted(r.resolve(dominio, "MX"), key=lambda x: x.preference)
        hosts = [str(x.exchange).rstrip(".").lower() for x in respostas]
        res = ("nulo", []) if hosts in ([""], ["."]) or (len(hosts) == 1 and not hosts[0]) else ("ok", hosts)
    except dns.resolver.NXDOMAIN:
        res = ("nao_existe", [])
    except dns.resolver.NoAnswer:
        try:  # sem MX, o e-mail vai para o endereço A do domínio (RFC 5321)
            r.resolve(dominio, "A")
            res = ("ok", [dominio])
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            res = ("sem_email", [])
        except dns.exception.DNSException:
            return "?", []
    except dns.exception.DNSException:
        return "?", []
    cache.set(chave, list(res), 24 * 3600)
    return res


def dominio_recebe(email: str) -> bool:
    """False só quando o DNS diz com certeza que o domínio não existe ou não recebe e-mail.
    Em dúvida (sem internet, DNS lento), deixa passar."""
    if "@" not in (email or ""):
        return True
    return mx(email.rsplit("@", 1)[1])[0] not in ("nao_existe", "sem_email", "nulo")
