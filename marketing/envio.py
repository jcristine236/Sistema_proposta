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
    from marketing import alertas

    alertas.avaliar_email(empresa, email, f"O e-mail {email} saiu da lista ({Supressao.Motivo(motivo).label.lower()}).")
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

    segmento = None
    if publico.get("lista"):
        from contatos.models import Segmento

        segmento = Segmento.objects.filter(empresa=empresa, id=publico["lista"]).first()
        if segmento is None:
            return []
    from contatos import filtros as fl

    if quem in ("pessoas", "todos"):
        qs = Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True, aceita_marketing=True) \
            .exclude(email__isnull=True).exclude(email="").select_related("organizacao")
        if segmento:
            qs = qs.filter(id__in=fl.pessoas(empresa, segmento.filtros).values("id"))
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
        if segmento:
            qs = qs.filter(id__in=fl.empresas(empresa, segmento.filtros).values("id"))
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


def dominio(email: str) -> str:
    return normalizar(email).rsplit("@", 1)[-1]


def assinatura_de(empresa, usuario) -> str | dict:
    """Texto da assinatura ou, no modo visual, os campos do editor (o HTML é montado no envio)."""
    if usuario is None:
        return ""
    from marketing.models import Assinatura

    a = Assinatura.objects.filter(empresa=empresa, usuario=usuario).first()
    if a and a.modo == "visual" and a.dados:
        return a.dados
    return a.texto if a else assinatura_padrao(empresa, usuario)


def assinatura_padrao(empresa, usuario) -> str:
    return "\n".join(x for x in (usuario.nome, empresa.nome, getattr(usuario, "whatsapp", "")) if x)


def pessoal(envio: Envio) -> bool:
    return bool(envio.inscricao_id and envio.inscricao and envio.inscricao.cadencia.estilo == "pessoal")


def mensagem(envio: Envio, config: ConfigEnvio) -> render.Montado:
    c = envio.campanha
    blocos = envio.blocos if envio.blocos is not None else (c.blocos if c else [])
    assunto = envio.assunto or (c.assunto if c else "")
    if pessoal(envio):
        cad = envio.inscricao.cadencia
        return render.montar_pessoal(envio.empresa, assunto, blocos, _destino(envio),
                                     assinatura=assinatura_de(envio.empresa, envio.remetente), token=envio.token,
                                     rastrear_cliques=cad.rastrear_cliques, rastrear_aberturas=cad.rastrear_aberturas,
                                     texto_saida=cad.texto_saida)
    pre = c.pre_cabecalho if c else ""
    rastrear = True
    if envio.inscricao_id and envio.inscricao:
        rastrear = envio.inscricao.cadencia.rastrear_cliques or envio.inscricao.cadencia.rastrear_aberturas
    return render.montar(envio.empresa, assunto, blocos, _destino(envio), token=envio.token, pre_cabecalho=pre,
                         endereco=config.endereco, rastrear=rastrear)


def canal(envio: Envio, config: ConfigEnvio) -> str:
    """teste | microsoft365 | smtp"""
    if config.provedor == "teste":
        return "teste"
    if envio.inscricao_id and config.canal_cadencias == "microsoft365":
        return "microsoft365"
    return "smtp"


def caixa_da_cadencia(responsavel, config: ConfigEnvio) -> str:
    """De que caixa sai o e-mail da cadência: a do vendedor (Microsoft 365, ou SMTP com o mesmo domínio
    autenticado) ou a da empresa."""
    if responsavel and config and (config.canal_cadencias == "microsoft365" or
                                   dominio(responsavel.email) == dominio(config.email_remetente)):
        return normalizar(responsavel.email)
    return normalizar(config.email_remetente) if config else ""


def _assunto_resposta(assunto: str) -> str:
    return assunto if assunto.lower().startswith(("re:", "res:")) else f"RE: {assunto}"


def enviar(envio: Envio, conexao_aberta=None) -> bool:
    """Envia um e-mail da fila. Devolve True se saiu. Erros de servidor sobem (a fila tenta de novo)."""
    from email.utils import make_msgid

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
    rem = envio.remetente
    eh_pessoal = pessoal(envio)
    anterior = envio.em_resposta_a if envio.em_resposta_a_id and envio.em_resposta_a.estado in (
        EstadoEnvio.ENVIADO,) else None
    assunto = _assunto_resposta(anterior.assunto) if anterior else m.assunto
    via = canal(envio, config)
    if via == "microsoft365":
        from integracoes import microsoft

        if rem is None:
            raise ValueError("Cadência sem responsável: não há caixa para enviar.")
        caixa = normalizar(rem.email)
        r = microsoft.enviar(empresa, caixa, assunto, m.html, envio.email, envio.nome,
                             responder_a=anterior.graph_id if anterior and anterior.caixa == caixa else None)
        envio.graph_id, envio.message_id, envio.conversa_id = r["id"], r["internetMessageId"], r["conversationId"]
        envio.caixa = caixa
    else:
        from integracoes import contas

        propria = contas.conta_do(empresa, rem) if envio.inscricao_id and config.provedor != "teste" else None
        if propria:  # a caixa do próprio vendedor (Gmail, Hostgator, UOL...)
            caixa, nome = normalizar(propria.email), rem.nome
        elif envio.inscricao_id:
            caixa = caixa_da_cadencia(rem, config)
            nome = rem.nome if rem and caixa == normalizar(rem.email) else config.nome_remetente
        else:
            caixa, nome = normalizar(config.email_remetente), config.nome_remetente
        responder = caixa if propria else (normalizar(rem.email) if rem and envio.inscricao_id else
                                           (config.responder_para or config.email_remetente))
        msgid = make_msgid(domain=dominio(caixa) or None)
        cab = {"Message-ID": msgid}
        if not eh_pessoal:
            base = render.url_base(empresa)
            cab["List-Unsubscribe"] = (f"<{base}/e/sair/{envio.token}>, "
                                       f"<mailto:{config.responder_para or config.email_remetente}?subject=descadastrar>")
            cab["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        if anterior and anterior.message_id:
            raiz = anterior.conversa_id or anterior.message_id
            cab["In-Reply-To"] = anterior.message_id
            cab["References"] = raiz if raiz == anterior.message_id else f"{raiz} {anterior.message_id}"
        msg = EmailMultiAlternatives(
            subject=assunto, body=m.texto, from_email=f"{nome} <{caixa}>", to=[envio.email],
            reply_to=[responder] if responder != caixa else None,
            connection=contas.conexao(propria) if propria else (conexao_aberta or conexao(empresa, config)), headers=cab)
        msg.attach_alternative(m.html, "text/html")
        msg.send()
        envio.message_id = msgid
        envio.conversa_id = (anterior.conversa_id or anterior.message_id) if anterior else msgid
        envio.caixa = caixa
    envio.estado, envio.enviado_em, envio.erro = EstadoEnvio.ENVIADO, timezone.now(), ""
    envio.assunto = assunto
    envio.save(update_fields=["estado", "enviado_em", "erro", "assunto", "message_id", "conversa_id", "graph_id", "caixa"])
    origem = f"campanha “{envio.campanha.nome}”" if envio.campanha_id else "cadência" if envio.inscricao_id else "e-mail"
    registrar_atividade(empresa, titulo=f"E-mail enviado: {assunto}", tipo="email", modulo="marketing",
                        contato_id=envio.contato_id, pessoa_id=envio.pessoa_id,
                        texto=f"Por {origem}, de {envio.caixa}.", autor=envio.remetente)
    return True


def agendar_lotes(empresa, envios: list[Envio]) -> None:
    """Distribui os envios respeitando o limite por hora da empresa (aquecimento e reputação)."""
    from fila.tarefas import enfileirar

    from marketing import ritmo

    config = config_de(empresa)
    por_hora = ritmo.campanhas_por_hora(config)
    por_dia = ritmo.campanhas_por_dia(config)
    lote = max(min(50, por_hora), 1)
    inicio = timezone.now()
    # o que já saiu pelo servidor nas últimas 24 h conta na cota do plano
    usados = Envio.objects.filter(empresa=empresa, enviado_em__gte=inicio - timedelta(days=1)).exclude(
        caixa__in=_caixas_m365(empresa, config)).count() if por_dia else 0
    dia, no_dia, quando = 0, usados, inicio
    for i in range(0, len(envios), lote):
        ids = [e.id for e in envios[i:i + lote]]
        if por_dia and no_dia + len(ids) > por_dia:  # cota do plano: o resto sai nas próximas 24 h
            dia, no_dia = dia + 1, 0
            quando = inicio + timedelta(days=dia)
        Envio.objects.filter(id__in=ids).update(enviar_em=quando)
        enfileirar("marketing.enviar_lote", empresa=empresa, executar_em=quando, envio_ids=ids)
        no_dia += len(ids)
        quando += timedelta(hours=len(ids) / por_hora)


def _caixas_m365(empresa, config) -> list[str]:
    if not config or config.canal_cadencias != "microsoft365":
        return []
    from marketing.models import CaixaEnvio

    return list(CaixaEnvio.objects.filter(empresa=empresa).values_list("email", flat=True))
