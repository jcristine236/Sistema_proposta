"""Verificação prévia dos e-mails, antes de enviar: o que voltaria (devolução) nem sai.
Devolução alta é o que mais derruba a reputação de uma caixa ou domínio.

Camadas (da mais barata para a mais cara):
  básica  — formato, endereço que não recebe (noreply), erro de digitação em provedor conhecido,
            e-mail descartável, já devolvido antes nesta empresa, domínio sem servidor de e-mail (MX);
            endereço de setor (contato@, financeiro@) fica como "arriscado".
  profunda — serviço de verificação contratado (ZeroBounce ou NeverBounce, chave no cofre) ou,
            se ligado, consulta ao servidor do destinatário pela porta 25 (sem enviar nada).
O resultado fica guardado (VerificacaoEmail) e é reaproveitado por um tempo.
"""

import json
import logging
import secrets
import smtplib
import socket
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from marketing.models import Envio, EstadoEnvio, Supressao, VerificacaoEmail

log = logging.getLogger("marketing")
S = VerificacaoEmail.Situacao
COFRE = "email.verificador"

VALIDADE = {S.VALIDO: 30, S.ARRISCADO: 30, S.INVALIDO: 90, S.DESCONHECIDO: 2}  # dias

NAO_RESPONDE = {"noreply", "no-reply", "naoresponda", "nao-responda", "naoresponder", "nao_responda", "donotreply",
                "do-not-reply", "mailer-daemon", "postmaster", "bounce", "bounces"}
SETOR = {"contato", "contatos", "comercial", "vendas", "financeiro", "fiscal", "nfe", "nf-e", "nfe.recebimento",
         "notafiscal", "nota", "notas", "faturamento", "cobranca", "rh", "dp", "sac", "atendimento", "suporte",
         "admin", "adm", "administrativo", "administracao", "info", "informacoes", "marketing", "compras",
         "diretoria", "recepcao", "secretaria", "contabil", "contabilidade", "juridico", "ouvidoria", "webmaster",
         "abuse", "escritorio", "geral", "empresa", "orcamento", "orcamentos", "pedidos", "loja", "office", "hello",
         "contact", "sales", "support", "billing"}
DESCARTAVEIS = {"mailinator.com", "guerrillamail.com", "guerrillamail.net", "10minutemail.com", "yopmail.com",
                "tempmail.com", "temp-mail.org", "sharklasers.com", "trashmail.com", "getnada.com", "dispostable.com",
                "maildrop.cc", "throwawaymail.com", "mohmal.com", "emailondeck.com", "fakeinbox.com", "mintemail.com",
                "mytemp.email", "tempail.com", "tempr.email", "burnermail.io", "minuteinbox.com", "mailnesia.com",
                "spamgourmet.com", "33mail.com", "inboxkitten.com", "tmail.ws", "emailfake.com"}
PROVEDORES = ["gmail.com", "hotmail.com", "outlook.com", "live.com", "yahoo.com", "yahoo.com.br", "icloud.com",
              "uol.com.br", "bol.com.br", "terra.com.br", "ig.com.br", "globo.com", "globomail.com", "msn.com",
              "hotmail.com.br", "outlook.com.br"]
DIGITACAO = {"gmail.com.br": "gmail.com", "gmial.com": "gmail.com", "gmal.com": "gmail.com", "gamil.com": "gmail.com",
             "gnail.com": "gmail.com", "gmail.co": "gmail.com", "gmail.con": "gmail.com", "hotmal.com": "hotmail.com",
             "hotmial.com": "hotmail.com", "hotmail.con": "hotmail.com", "hotmail.co": "hotmail.com",
             "outlok.com": "outlook.com", "outllok.com": "outlook.com", "outlook.con": "outlook.com",
             "yaho.com.br": "yahoo.com.br", "yahoo.com.b": "yahoo.com.br", "uol.com": "uol.com.br",
             "bol.com": "bol.com.br", "terra.com": "terra.com.br"}


@dataclass
class Resultado:
    situacao: str
    motivo: str = ""
    sugestao: str = ""
    fonte: str = "basica"
    profunda: bool = False

    @property
    def bloqueia(self) -> bool:
        return self.situacao == S.INVALIDO


def _distancia1(a: str, b: str) -> bool:
    """Uma letra trocada, sobrando, faltando ou duas vizinhas invertidas."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        dif = [i for i in range(len(a)) if a[i] != b[i]]
        return len(dif) == 1 or (len(dif) == 2 and dif[1] == dif[0] + 1 and a[dif[0]] == b[dif[1]] and a[dif[1]] == b[dif[0]])
    curto, longo = (a, b) if len(a) < len(b) else (b, a)
    return any(longo[:i] + longo[i + 1:] == curto for i in range(len(longo)))


def sugestao_digitacao(dominio: str) -> str:
    if dominio in DIGITACAO:
        return DIGITACAO[dominio]
    if dominio in PROVEDORES:
        return ""
    return next((p for p in PROVEDORES if _distancia1(dominio, p)), "")


def basica(empresa, email: str) -> Resultado:
    from marketing.dns_email import mx
    from marketing.envio import email_valido, normalizar

    email = normalizar(email)
    if not email_valido(email):
        return Resultado(S.INVALIDO, "Formato de e-mail inválido.")
    local, dominio = email.rsplit("@", 1)
    if local in NAO_RESPONDE:
        return Resultado(S.INVALIDO, "Endereço automático, que não recebe e-mails.")
    sugestao = sugestao_digitacao(dominio)
    if sugestao:
        return Resultado(S.INVALIDO, f"Provável erro de digitação em “{dominio}”.", sugestao=f"{local}@{sugestao}")
    if dominio in DESCARTAVEIS:
        return Resultado(S.INVALIDO, "E-mail descartável (temporário).")
    if Supressao.objects.filter(empresa=empresa, email=email, motivo=Supressao.Motivo.DEVOLUCAO).exists() or \
            Envio.objects.filter(empresa=empresa, email=email, estado=EstadoEnvio.DEVOLVIDO).exists():
        return Resultado(S.INVALIDO, "Este e-mail já voltou (devolução) antes.")
    situacao, _ = mx(dominio)
    if situacao == "nao_existe":
        return Resultado(S.INVALIDO, f"O domínio {dominio} não existe.")
    if situacao in ("sem_email", "nulo"):
        return Resultado(S.INVALIDO, f"O domínio {dominio} não recebe e-mails.")
    if local in SETOR or local.split(".")[0] in SETOR:
        return Resultado(S.ARRISCADO, "Endereço de setor (costuma ter mais devolução e denúncia que o de uma pessoa).")
    if situacao == "?":
        return Resultado(S.DESCONHECIDO, "Não foi possível consultar o domínio agora.")
    return Resultado(S.VALIDO, "Formato e domínio corretos.")


# ------------------------------------------------------------------ serviços de verificação

def _get_json(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=20) as r:  # noqa: S310
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def zerobounce(chave: str, email: str) -> Resultado:
    r = _get_json("https://api.zerobounce.net/v2/validate?" + urllib.parse.urlencode({"api_key": chave, "email": email, "ip_address": ""}))
    st, sub = str(r.get("status", "")).lower(), str(r.get("sub_status", ""))
    if r.get("error"):
        raise RuntimeError(str(r["error"])[:200])
    mapa = {"valid": (S.VALIDO, "Caixa confirmada pelo ZeroBounce."),
            "invalid": (S.INVALIDO, "Caixa não existe (ZeroBounce)."),
            "spamtrap": (S.INVALIDO, "Armadilha de spam (ZeroBounce)."),
            "abuse": (S.INVALIDO, "Endereço que costuma denunciar spam (ZeroBounce)."),
            "do_not_mail": (S.INVALIDO, "Não enviar (ZeroBounce)."),
            "catch-all": (S.ARRISCADO, "O servidor aceita qualquer endereço; não dá para confirmar (ZeroBounce)."),
            "unknown": (S.DESCONHECIDO, "Não confirmado (ZeroBounce).")}
    situacao, motivo = mapa.get(st, (S.DESCONHECIDO, f"Resposta do ZeroBounce: {st}"))
    if sub:
        motivo = f"{motivo[:-1]}: {sub})" if motivo.endswith(")") else motivo
    return Resultado(situacao, motivo, fonte="zerobounce", profunda=True)


def neverbounce(chave: str, email: str) -> Resultado:
    r = _get_json("https://api.neverbounce.com/v4/single/check?" + urllib.parse.urlencode({"key": chave, "email": email}))
    if r.get("status") != "success":
        raise RuntimeError(str(r.get("message") or r.get("status"))[:200])
    mapa = {"valid": (S.VALIDO, "Caixa confirmada pelo NeverBounce."),
            "invalid": (S.INVALIDO, "Caixa não existe (NeverBounce)."),
            "disposable": (S.INVALIDO, "E-mail descartável (NeverBounce)."),
            "catchall": (S.ARRISCADO, "O servidor aceita qualquer endereço; não dá para confirmar (NeverBounce)."),
            "unknown": (S.DESCONHECIDO, "Não confirmado (NeverBounce).")}
    situacao, motivo = mapa.get(str(r.get("result")), (S.DESCONHECIDO, f"Resposta do NeverBounce: {r.get('result')}"))
    return Resultado(situacao, motivo, fonte="neverbounce", profunda=True)


SERVICOS = {"zerobounce": ("ZeroBounce", zerobounce), "neverbounce": ("NeverBounce", neverbounce)}


# ------------------------------------------------------------------ consulta SMTP (porta 25)

PORTA25_FECHADA = "verificacao:porta25-fechada"


def consulta_smtp(email: str, remetente: str, hosts: list[str], tempo: float = 12) -> Resultado:
    """Pergunta ao servidor do destinatário se a caixa existe (RCPT TO), sem enviar nada (sem DATA).
    Testa também um endereço inventado: se for aceito, o servidor aceita tudo e não dá para confirmar."""
    if cache.get(PORTA25_FECHADA):
        return Resultado(S.DESCONHECIDO, "Este servidor não consegue sair pela porta 25.", fonte="smtp")
    dominio = email.rsplit("@", 1)[1]
    falha_conexao = 0
    for host in hosts[:2]:
        try:
            with smtplib.SMTP(host, 25, timeout=tempo, local_hostname=remetente.rsplit("@", 1)[1]) as s:
                s.ehlo_or_helo_if_needed()
                if s.has_extn("starttls"):
                    try:
                        s.starttls()
                        s.ehlo()
                    except (smtplib.SMTPException, OSError):
                        pass
                codigo, _ = s.mail(remetente)
                if codigo >= 400:
                    return Resultado(S.DESCONHECIDO, f"O servidor {host} recusou a consulta ({codigo}).", fonte="smtp")
                codigo, msg = s.rcpt(email)
                texto = msg.decode("utf-8", "replace")[:150] if isinstance(msg, bytes) else str(msg)[:150]
                if codigo in (550, 551, 553) or (codigo >= 500 and any(x in texto.lower() for x in (
                        "5.1.1", "5.1.10", "unknown", "not exist", "no such", "invalid recipient", "recipient not found",
                        "user unknown", "5.4.1"))):
                    return Resultado(S.INVALIDO, f"O servidor do destinatário diz que a caixa não existe ({codigo}).",
                                     fonte="smtp", profunda=True)
                if codigo >= 400:
                    return Resultado(S.DESCONHECIDO, f"O servidor respondeu {codigo} (tente mais tarde).", fonte="smtp")
                inventado = f"nao-existe-{secrets.token_hex(6)}@{dominio}"
                codigo2, _ = s.rcpt(inventado)
                if codigo2 < 300:
                    return Resultado(S.ARRISCADO, "O servidor aceita qualquer endereço; a caixa não pode ser confirmada.",
                                     fonte="smtp", profunda=True)
                return Resultado(S.VALIDO, "Caixa confirmada pelo servidor do destinatário.", fonte="smtp", profunda=True)
        except (socket.timeout, TimeoutError, ConnectionRefusedError, OSError, smtplib.SMTPException) as e:
            log.info("[verificacao] %s: %s", host, e)
            falha_conexao += 1
    if falha_conexao and falha_conexao == len(hosts[:2]):
        cache.set(PORTA25_FECHADA, True, 3600)
        return Resultado(S.DESCONHECIDO, "Sem conexão com o servidor do destinatário (porta 25 bloqueada?).", fonte="smtp")
    return Resultado(S.DESCONHECIDO, "Não confirmado.", fonte="smtp")


# ------------------------------------------------------------------ ponto de entrada

def _guardado(empresa, email: str, profunda: bool) -> Resultado | None:
    v = VerificacaoEmail.objects.filter(empresa=empresa, email=email).first()
    if v is None or (profunda and not v.profunda and v.situacao != S.INVALIDO):
        return None
    if v.verificado_em < timezone.now() - timedelta(days=VALIDADE.get(v.situacao, 2)):
        return None
    return Resultado(v.situacao, v.motivo, v.sugestao, v.fonte, v.profunda)


def _guardar(empresa, email: str, r: Resultado) -> Resultado:
    antes = VerificacaoEmail.objects.filter(empresa=empresa, email=email).values_list("situacao", flat=True).first()
    VerificacaoEmail.objects.update_or_create(empresa=empresa, email=email, defaults={
        "situacao": r.situacao, "motivo": r.motivo[:200], "sugestao": r.sugestao[:160], "fonte": r.fonte,
        "profunda": r.profunda})
    if r.situacao == S.INVALIDO and antes != S.INVALIDO:
        from marketing import alertas

        alertas.avaliar_email(empresa, email, f"O e-mail {email} é inválido: {explicar(r)}")
    return r


def verificar(empresa, email: str, profunda: bool = False, smtp: bool = True, usar_guardado: bool = True) -> Resultado:
    """Verifica um e-mail. `profunda` usa o serviço contratado ou a consulta SMTP (se ligada na empresa)."""
    from integracoes import cofre
    from marketing.dns_email import mx
    from marketing.envio import config_de, normalizar

    email = normalizar(email)
    if usar_guardado:
        r = _guardado(empresa, email, profunda)
        if r is not None:
            return r
    r = basica(empresa, email)
    if r.situacao == S.INVALIDO or not profunda:
        return _guardar(empresa, email, r) if email else r
    try:
        servico = cofre.ler(empresa, COFRE) or {}
    except cofre.CofreIlegivel:
        servico = {}
    config = config_de(empresa)
    profundo = None
    if servico.get("servico") in SERVICOS and servico.get("chave"):
        try:
            profundo = SERVICOS[servico["servico"]][1](servico["chave"], email)
        except Exception as e:  # noqa: BLE001 — serviço fora do ar não pode travar o envio
            log.warning("[verificacao] %s falhou: %s", servico["servico"], e)
    if profundo is None and smtp and config is not None and config.verificar_smtp:
        _, hosts = mx(email.rsplit("@", 1)[1])
        if hosts:
            profundo = consulta_smtp(email, config.email_remetente, hosts)
    if profundo is not None and profundo.situacao == S.DESCONHECIDO:
        r.motivo = f"{r.motivo} Caixa não confirmada: {profundo.motivo}"[:200]
    elif profundo is not None:
        if r.situacao == S.ARRISCADO and profundo.situacao == S.VALIDO:
            profundo.motivo += " (endereço de setor)"
        r = profundo
    return _guardar(empresa, email, r)


def pode_enviar(empresa, r: Resultado, config=None) -> bool:
    from marketing.envio import config_de

    if r.situacao == S.INVALIDO:
        return False
    config = config if config is not None else config_de(empresa)
    return not (config and config.bloquear_arriscados and r.situacao == S.ARRISCADO)


def explicar(r: Resultado) -> str:
    return r.motivo + (f" Quis dizer {r.sugestao}?" if r.sugestao else "")
