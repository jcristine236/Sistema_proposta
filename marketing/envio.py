"""Envio de e-mails: conexão SMTP da empresa (dados no cofre), público das campanhas,
supressão (descadastros) e o envio de cada mensagem com rastreio."""

import logging
import secrets
from datetime import timedelta

from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from contatos.models import Contato, Pessoa
from contatos.servicos import registrar_atividade
from integracoes import cofre
from marketing import render
from marketing.models import ConfigEnvio, Envio, EstadoEnvio, Supressao

log = logging.getLogger("marketing")
PROVEDOR_COFRE = "email.smtp"
# Servidores SMTP dos provedores sugeridos (todos aceitam SMTP com usuário e senha)
PRESETS = {
    "ses": ("Amazon SES (São Paulo)", "email-smtp.sa-east-1.amazonaws.com", 587),
    "brevo": ("Brevo", "smtp-relay.brevo.com", 587),
    "sendgrid": ("SendGrid", "smtp.sendgrid.net", 587),
    "mailgun": ("Mailgun", "smtp.mailgun.org", 587),
    "outro": ("Outro servidor SMTP", "", 587),
}


class EnvioNaoConfigurado(Exception):
    pass


def novo_token() -> str:
    return secrets.token_urlsafe(24)


def normalizar(email: str | None) -> str:
    return (email or "").strip().lower()


def email_valido(email: str) -> bool:
    import re

    return bool(re.match(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[a-z]{2,}$", email or "", re.I)) and len(email) <= 160


def suprimidos(empresa) -> set[str]:
    return set(Supressao.objects.filter(empresa=empresa).values_list("email", flat=True))


def suprimir(empresa, email: str, motivo: str, envio=None) -> bool:
    """Põe o e-mail na lista de não envio e tira o aceite de marketing dos contatos com ele."""
    email = normalizar(email)
    if not email:
        return False
    try:
        with transaction.atomic():
            Supressao.objects.create(empresa=empresa, email=email, motivo=motivo, envio=envio)
    except IntegrityError:
        return False
    agora = timezone.now()
    for M in (Contato, Pessoa):
        M.objects.filter(empresa=empresa, email__iexact=email, aceita_marketing=True).update(
            aceita_marketing=False, consentimento_em=agora)
    return True


# ------------------------------------------------------------------ público das campanhas

def destinatarios(empresa, publico: dict) -> list[dict]:
    """Quem recebe uma campanha. Só quem aceitou marketing (LGPD), com e-mail válido, fora da
    lixeira e da lista de supressão. Um e-mail aparece uma vez só."""
    etiquetas = [e for e in (publico.get("etiquetas") or []) if isinstance(e, str)][:30]
    quem = publico.get("quem") or "todos"
    filtros = {"uf": "uf", "cidade": "cidade__iexact", "segmento": "segmento__iexact", "origem": "origem__iexact"}
    fora = suprimidos(empresa)
    vistos, saida = set(), []

    def aceitar(email, **dados):
        e = normalizar(email)
        if e and e not in fora and e not in vistos and email_valido(e):
            vistos.add(e)
            saida.append({"email": e, **dados})

    if quem in ("pessoas", "todos"):
        qs = Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True, aceita_marketing=True) \
            .exclude(email__isnull=True).exclude(email="").select_related("organizacao")
        if etiquetas:
            qs = qs.filter(Q(etiquetas__id__in=etiquetas) | Q(organizacao__etiquetas__id__in=etiquetas))
        for k, campo in filtros.items():
            if publico.get(k):
                qs = qs.filter(**{f"organizacao__{campo}" if k != "origem" else campo: publico[k]})
        for p in qs.distinct():
            aceitar(p.email, pessoa_id=p.id, contato_id=p.organizacao_id, nome=p.nome,
                    empresa=p.organizacao.organizacao if p.organizacao else "", cargo=p.cargo or "",
                    cidade=p.organizacao.cidade if p.organizacao else "")
    if quem in ("empresas", "todos"):
        qs = Contato.objects.filter(empresa=empresa, excluido_em__isnull=True, aceita_marketing=True) \
            .exclude(email__isnull=True).exclude(email="")
        if etiquetas:
            qs = qs.filter(etiquetas__id__in=etiquetas)
        for k, campo in filtros.items():
            if publico.get(k):
                qs = qs.filter(**{campo: publico[k]})
        for c in qs.distinct():
            aceitar(c.email, contato_id=c.id, pessoa_id=None, nome=c.responsavel or c.organizacao,
                    empresa=c.organizacao, cargo="", cidade=c.cidade or "")
    return saida


# ------------------------------------------------------------------ envio de uma mensagem

def config_de(empresa) -> ConfigEnvio | None:
    return ConfigEnvio.objects.filter(empresa=empresa).first()


def conexao(empresa, config: ConfigEnvio):
    if config.provedor == "teste":
        return get_connection("django.core.mail.backends.locmem.EmailBackend")
    dados = cofre.ler(empresa, PROVEDOR_COFRE)
    if not dados or not dados.get("host"):
        raise EnvioNaoConfigurado("Servidor de envio não configurado.")
    porta = int(dados.get("porta") or 587)
    return get_connection("django.core.mail.backends.smtp.EmailBackend", host=dados["host"], port=porta,
                          username=dados.get("usuario") or None, password=dados.get("senha") or None,
                          use_tls=porta == 587, use_ssl=porta == 465, timeout=20)


def _destino(envio: Envio) -> render.Destino:
    pessoa, contato, rem = envio.pessoa, envio.contato, envio.remetente
    return render.Destino(
        nome=envio.nome or (pessoa.nome if pessoa else (contato.responsavel or contato.organizacao) if contato else ""),
        empresa=(pessoa.organizacao.organizacao if pessoa and pessoa.organizacao else contato.organizacao if contato else ""),
        cargo=(pessoa.cargo or "") if pessoa else "",
        cidade=(contato.cidade or "") if contato else "",
        remetente_nome=rem.nome if rem else "", remetente_email=rem.email if rem else "")


def mensagem(envio: Envio, config: ConfigEnvio) -> render.Montado:
    c = envio.campanha
    blocos = envio.blocos if envio.blocos is not None else (c.blocos if c else [])
    assunto = envio.assunto or (c.assunto if c else "")
    pre = c.pre_cabecalho if c else ""
    return render.montar(envio.empresa, assunto, blocos, _destino(envio), token=envio.token, pre_cabecalho=pre,
                         endereco=config.endereco)


def enviar(envio: Envio, conexao_aberta=None) -> bool:
    """Envia um e-mail da fila. Devolve True se saiu. Erros de servidor sobem (a fila tenta de novo)."""
    if envio.estado != EstadoEnvio.FILA:
        return False
    empresa = envio.empresa
    if normalizar(envio.email) in suprimidos(empresa):
        envio.estado = EstadoEnvio.SUPRIMIDO
        envio.save(update_fields=["estado"])
        return False
    config = config_de(empresa)
    if config is None:
        raise EnvioNaoConfigurado("Configure o envio de e-mail da empresa.")
    m = mensagem(envio, config)
    base = render.url_base(empresa)
    rem = envio.remetente
    de = f"{config.nome_remetente} <{config.email_remetente}>"
    responder = rem.email if rem and envio.inscricao_id else (config.responder_para or config.email_remetente)
    msg = EmailMultiAlternatives(
        subject=m.assunto, body=m.texto, from_email=de, to=[envio.email], reply_to=[responder],
        connection=conexao_aberta or conexao(empresa, config),
        headers={
            "List-Unsubscribe": f"<{base}/e/sair/{envio.token}>, <mailto:{config.responder_para or config.email_remetente}?subject=descadastrar>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            "X-Envio": envio.token,
        })
    msg.attach_alternative(m.html, "text/html")
    msg.send()
    envio.estado, envio.enviado_em, envio.erro = EstadoEnvio.ENVIADO, timezone.now(), ""
    envio.assunto = m.assunto
    envio.save(update_fields=["estado", "enviado_em", "erro", "assunto"])
    origem = f"campanha “{envio.campanha.nome}”" if envio.campanha_id else "cadência" if envio.inscricao_id else "e-mail"
    registrar_atividade(empresa, titulo=f"E-mail enviado: {m.assunto}", tipo="email", modulo="marketing",
                        contato_id=envio.contato_id, pessoa_id=envio.pessoa_id, texto=f"Por {origem}.",
                        autor=envio.remetente)
    return True


def agendar_lotes(empresa, envios: list[Envio]) -> None:
    """Distribui os envios respeitando o limite por hora da empresa (aquecimento e reputação)."""
    from fila.tarefas import enfileirar

    config = config_de(empresa)
    por_hora = max(config.limite_por_hora if config else 300, 1)
    lote = 50
    inicio = timezone.now()
    for i in range(0, len(envios), lote):
        ids = [e.id for e in envios[i:i + lote]]
        atraso = timedelta(hours=i / por_hora)
        Envio.objects.filter(id__in=ids).update(enviar_em=inicio + atraso)
        enfileirar("marketing.enviar_lote", empresa=empresa, executar_em=inicio + atraso, envio_ids=ids)
