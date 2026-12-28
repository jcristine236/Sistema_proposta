"""Consulta automática de vencimentos em fontes públicas.

- Domínio: RDAP (o sucessor oficial do WHOIS). Domínios .br vão direto ao Registro.br
  (https://rdap.registro.br); os demais usam a lista oficial da IANA para achar o servidor da extensão.
- Certificado SSL de um site: conecta no endereço e lê a validade do certificado.

`aplicar()` grava o resultado no vencimento e, se a data encontrada for POSTERIOR à cadastrada
(ou seja, o item foi renovado), registra a renovação sozinho — e os avisos param.
"""
import json
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone as djtz

from core.auditoria import registrar

TEMPO_LIMITE = 15
UA = "PortalCADDI/2 (consulta de vencimentos)"
IANA_DNS = "https://data.iana.org/rdap/dns.json"
RDAP_BR = "https://rdap.registro.br/"
RDAP_RESERVA = "https://rdap.org/"


class ErroConsulta(Exception):
    pass


@dataclass
class Resultado:
    vencimento: date | None
    fonte: str
    detalhes: dict = field(default_factory=dict)


# ---------------------------------------------------------------- utilidades


def normalizar_dominio(texto: str) -> str:
    d = (texto or "").strip().lower()
    for p in ("https://", "http://"):
        if d.startswith(p):
            d = d[len(p):]
    d = d.split("/")[0].split("?")[0].split("@")[-1].split(":")[0].strip(".")
    if d.startswith("www."):
        d = d[4:]
    if "." not in d or " " in d:
        raise ErroConsulta("Informe um domínio válido, ex.: empresa.com.br")
    try:
        return d.encode("idna").decode("ascii")   # acentos (ex.: açúcar.com.br)
    except UnicodeError as e:
        raise ErroConsulta("Domínio com caracteres inválidos.") from e


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/rdap+json, application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=TEMPO_LIMITE) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ErroConsulta("Domínio não encontrado no registro (verifique se está escrito certo).") from e
        if e.code == 403 and e.headers and e.headers.get("Nicbr-Permission-Denied"):
            raise ErroConsulta("O Registro.br recusou a consulta vinda deste endereço de internet (ele bloqueia "
                               "servidores fora do Brasil e excesso de consultas). Do servidor da CADDI deve "
                               "funcionar; se persistir, tente mais tarde.") from e
        if e.code == 429:
            raise ErroConsulta("O registro limitou as consultas agora; tente de novo mais tarde.") from e
        raise ErroConsulta(f"O registro respondeu com erro {e.code}.") from e
    except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
        raise ErroConsulta(f"Não foi possível acessar o serviço de consulta ({getattr(e, 'reason', e)}).") from e
    except ValueError as e:
        raise ErroConsulta("Resposta inválida do serviço de consulta.") from e


def _data_iso(texto: str) -> date:
    return datetime.fromisoformat(texto.replace("Z", "+00:00")).date()


def _servidor_rdap(dominio: str) -> str:
    if dominio.endswith(".br"):
        return RDAP_BR
    tld = dominio.rsplit(".", 1)[-1]
    mapa = cache.get("rdap_iana")
    if mapa is None:
        try:
            dados = _get_json(IANA_DNS)
            mapa = {t: urls[0] for tlds, urls in dados.get("services", []) for t in tlds if urls}
            cache.set("rdap_iana", mapa, 60 * 60 * 24)
        except ErroConsulta:
            mapa = {}
    base = mapa.get(tld, RDAP_RESERVA)
    return base if base.endswith("/") else base + "/"


def _entidade(dados: dict, papel: str) -> str:
    for ent in dados.get("entities", []):
        if papel in ent.get("roles", []):
            vcard = ent.get("vcardArray", [None, []])[1]
            for item in vcard:
                if item and item[0] == "fn" and item[3]:
                    return str(item[3])
            if ent.get("handle"):
                return str(ent["handle"])
    return ""


# ---------------------------------------------------------------- consultas


def consultar_dominio(texto: str) -> Resultado:
    dominio = normalizar_dominio(texto)
    base = _servidor_rdap(dominio)
    dados = _get_json(f"{base}domain/{dominio}")
    eventos = {e.get("eventAction"): e.get("eventDate") for e in dados.get("events", []) if e.get("eventDate")}
    if not eventos.get("expiration"):
        raise ErroConsulta("O registro não informou a data de expiração deste domínio.")
    detalhes = {
        "dominio": dominio,
        "registrador": _entidade(dados, "registrar") or ("Registro.br" if dominio.endswith(".br") else ""),
        "titular": _entidade(dados, "registrant"),
        "status": ", ".join(dados.get("status", [])),
        "dns": [n.get("ldhName", "").lower() for n in dados.get("nameservers", [])][:4],
        "criado_em": _data_iso(eventos["registration"]).isoformat() if eventos.get("registration") else "",
    }
    return Resultado(_data_iso(eventos["expiration"]), "Registro.br" if dominio.endswith(".br") else "RDAP", detalhes)


def _nome_cert(partes) -> str:
    for rdn in partes or ():
        for chave, valor in rdn:
            if chave in ("organizationName", "commonName"):
                return valor
    return ""


def consultar_ssl(texto: str) -> Resultado:
    alvo = (texto or "").strip().lower()
    for p in ("https://", "http://"):
        if alvo.startswith(p):
            alvo = alvo[len(p):]
    alvo = alvo.split("/")[0]
    host, _, porta = alvo.partition(":")
    porta = int(porta) if porta.isdigit() else 443
    if "." not in host:
        raise ErroConsulta("Informe o endereço do site, ex.: www.empresa.com.br")
    detalhes = {"site": host, "porta": porta}
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, porta), timeout=TEMPO_LIMITE) as s, ctx.wrap_socket(s, server_hostname=host) as t:
            cert = t.getpeercert()
        vence = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), tz=timezone.utc).date()
        detalhes.update(emissor=_nome_cert(cert.get("issuer")), certificado=_nome_cert(cert.get("subject")))
        return Resultado(vence, "Certificado SSL", detalhes)
    except ssl.SSLCertVerificationError as e:
        # certificado vencido/inválido: lê assim mesmo para mostrar a data
        detalhes["alerta"] = f"Certificado com problema: {e.verify_message}"
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        try:
            with socket.create_connection((host, porta), timeout=TEMPO_LIMITE) as s, ctx.wrap_socket(s, server_hostname=host) as t:
                der = t.getpeercert(binary_form=True)
        except OSError as e2:
            raise ErroConsulta(f"Não foi possível conectar em {host}:{porta} ({e2}).") from e2
        from cryptography import x509
        c = x509.load_der_x509_certificate(der)
        vence = c.not_valid_after_utc.date()
        return Resultado(vence, "Certificado SSL", detalhes)
    except (OSError, socket.timeout) as e:
        raise ErroConsulta(f"Não foi possível conectar em {host}:{porta} ({e}).") from e


CONSULTAS = {"dominio": consultar_dominio, "ssl": consultar_ssl}


def consultar(tipo: str, alvo: str) -> Resultado:
    if tipo not in CONSULTAS:
        raise ErroConsulta("Tipo de consulta inválido.")
    if not (alvo or "").strip():
        raise ErroConsulta("Informe o domínio ou endereço a consultar.")
    return CONSULTAS[tipo](alvo)


@transaction.atomic
def aplicar(lic, usuario=None, renovar: bool = True) -> Resultado | None:
    """Consulta e grava o resultado. Se a data encontrada for posterior à cadastrada, registra a renovação."""
    from .models import Renovacao
    lic.consulta_em = djtz.now()
    try:
        res = consultar(lic.consulta_tipo, lic.consulta_alvo)
    except ErroConsulta as e:
        lic.consulta_ok, lic.consulta_detalhe = False, {"erro": str(e)}
        lic.save(update_fields=["consulta_em", "consulta_ok", "consulta_detalhe"])
        return None
    lic.consulta_ok, lic.consulta_vencimento = True, res.vencimento
    lic.consulta_detalhe = dict(res.detalhes, fonte=res.fonte)
    campos = ["consulta_em", "consulta_ok", "consulta_vencimento", "consulta_detalhe"]
    if renovar and res.vencimento and (lic.vencimento is None or res.vencimento > lic.vencimento):
        anterior = lic.vencimento
        Renovacao.objects.create(licenca=lic, vencimento_anterior=anterior, vencimento_novo=res.vencimento,
                                 registrado_por=usuario if getattr(usuario, "is_authenticated", False) else None,
                                 observacao=f"Renovação detectada pela consulta automática ({res.fonte})")
        lic.vencimento = res.vencimento
        campos += ["vencimento", "atualizado_em"]
        registrar(usuario, lic, "renovou (automático)",
                  f"{anterior:%d/%m/%Y} → {res.vencimento:%d/%m/%Y} · {res.fonte}" if anterior
                  else f"vencimento {res.vencimento:%d/%m/%Y} · {res.fonte}")
    lic.save(update_fields=campos)
    return res


def usar_data_encontrada(lic, usuario=None):
    """Aceita a data da consulta mesmo quando é ANTERIOR à cadastrada (registrada como correção)."""
    from .models import Renovacao
    if not (lic.consulta_ok and lic.consulta_vencimento) or lic.consulta_vencimento == lic.vencimento:
        return False
    with transaction.atomic():
        Renovacao.objects.create(licenca=lic, tipo=Renovacao.Tipo.CORRECAO, vencimento_anterior=lic.vencimento,
                                 vencimento_novo=lic.consulta_vencimento, registrado_por=usuario,
                                 observacao=f"Data ajustada pela consulta automática ({lic.consulta_detalhe.get('fonte', '')})")
        registrar(usuario, lic, "corrigiu data", f"usando a consulta automática: {lic.consulta_vencimento:%d/%m/%Y}")
        lic.vencimento = lic.consulta_vencimento
        lic.save(update_fields=["vencimento", "atualizado_em"])
    return True
