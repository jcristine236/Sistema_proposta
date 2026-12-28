"""Leitura da caixa de entrada: respostas, pedidos de saída, respostas automáticas e devoluções.

Origens: Microsoft 365 (Graph, a caixa de cada vendedor que envia cadências) e IMAP (a caixa que recebe
as respostas das campanhas, para quem usa outro provedor). Cada mensagem é classificada, ligada ao
envio (pela conversa, pelos cabeçalhos In-Reply-To/References ou pelo endereço) e tratada:
  resposta    → tira da cadência, avisa na linha do tempo e cria tarefa "Responder" para o vendedor
  saída       → igual à resposta + entra na lista de não envio
  automática  → só registra (férias/ausência não é resposta)
  devolução   → marca o envio como devolvido, põe na lista de não envio, tira das cadências e confere
                a saúde da caixa (pausa se devolver demais)
"""

import email
import email.policy
import imaplib
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import getaddresses, parsedate_to_datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from contatos.servicos import registrar_atividade
from marketing.envio import normalizar, suprimir
from marketing.models import CaixaEnvio, Envio, EstadoEnvio, EstadoInscricao, MensagemRecebida, Supressao

log = logging.getLogger("marketing")
Tipo = MensagemRecebida.Tipo

_DAEMON = re.compile(r"^(mailer-daemon|postmaster|microsoftexchange[0-9a-f]*|mail-daemon|bounce[s]?)@", re.I)
_ASSUNTO_DEVOLUCAO = re.compile(
    r"(undeliverable|undelivered|delivery status notification \(failure\)|delivery has failed|mail delivery failed|"
    r"returned mail|failure notice|não (é possível|foi possível) entregar|nao foi possivel entregar|não entregue|"
    r"falha (na|de) entrega|mensagem não entregue|entrega falhou)", re.I)
_ASSUNTO_AUTOMATICA = re.compile(
    r"(resposta autom[aá]tica|automatic reply|auto(-| )?reply|out of (the )?office|fora do escrit[oó]rio|"
    r"\bausente\b|em f[eé]rias|on vacation|autoresposta|aviso de aus[eê]ncia)", re.I)
_TEMPORARIA = re.compile(r"(mailbox (is )?full|caixa (de correio )?(est[aá] )?cheia|quota|temporar|try again later|"
                         r"\b4\.\d\.\d+\b|\b45\d\b)", re.I)
_SAIR = re.compile(r"(^|\W)(sair|remover|remova|descadastr\w*|unsubscribe|remove me|pare de (me )?(enviar|mandar)|"
                   r"n[aã]o (tenho|temos) interesse|n[aã]o quero (mais )?receber|stop)(\W|$)", re.I)
_CORTE_CITACAO = re.compile(
    r"^(>|-{2,}\s*(original|mensagem original)|_{5,}|de:\s|from:\s|enviado:\s|sent:\s|em .{5,80} escreveu:|"
    r"on .{5,80} wrote:)", re.I | re.M)
_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_MSGID = re.compile(r"<[^<>\s]+@[^<>\s]+>")
ANEXO_MAX = 25 * 1024 * 1024  # por arquivo (o que passar fica só na caixa de e-mail)
ANEXOS_TOTAL = 50 * 1024 * 1024


@dataclass
class Recebida:
    chave: str
    caixa: str
    de: str
    assunto: str = ""
    data: datetime | None = None
    cabecalhos: dict = field(default_factory=dict)  # nomes em minúsculas
    texto: str = ""
    conversa_id: str = ""
    tipo_conteudo: str = ""
    graph_id: str = ""  # id imutável no Microsoft 365 (para responder na mesma conversa)
    nome_de: str = ""
    para: list = field(default_factory=list)  # destinatários (para e cópia), normalizados
    anexos: bool = False
    arquivos: list = field(default_factory=list)  # IMAP: [{"nome", "mime", "conteudo": bytes}]

    @property
    def message_id(self) -> str:
        return self.cabecalhos.get("message-id", "").strip()

    def como_dict(self) -> dict:
        """Dados da mensagem para outros módulos (Conversas), sem objetos."""
        return {"chave": self.chave, "caixa": self.caixa, "de": self.de, "nome_de": self.nome_de, "para": self.para,
                "assunto": self.assunto, "data": self.data.isoformat() if self.data else "", "texto": self.texto[:60000],
                "conversa_id": self.conversa_id, "graph_id": self.graph_id, "message_id": self.message_id,
                "ids_citados": self.ids_citados[:50], "anexos": self.anexos, "arquivos": self.arquivos}

    @property
    def ids_citados(self) -> list[str]:
        return _MSGID.findall(" ".join([self.cabecalhos.get("in-reply-to", ""), self.cabecalhos.get("references", ""),
                                        self.texto[:20000]]))


def texto_novo(texto: str) -> str:
    """Só o que a pessoa escreveu (sem o histórico citado)."""
    m = _CORTE_CITACAO.search(texto or "")
    return (texto[: m.start()] if m else texto or "").strip()


def classificar(r: Recebida) -> str:
    cab = r.cabecalhos
    if (_DAEMON.match(r.de) or "delivery-status" in r.tipo_conteudo.lower() or
            "report-type=delivery-status" in cab.get("content-type", "").lower() or
            (_ASSUNTO_DEVOLUCAO.search(r.assunto) and ("postmaster" in r.de or "daemon" in r.de or
                                                       "microsoft" in r.de or not cab.get("in-reply-to")))):
        return Tipo.DEVOLUCAO_TEMP if _TEMPORARIA.search(r.texto[:5000]) else Tipo.DEVOLUCAO
    auto = cab.get("auto-submitted", "").lower()
    if ((auto and auto != "no") or cab.get("x-autoreply") or cab.get("x-autorespond") or
            cab.get("precedence", "").lower() in ("auto_reply", "bulk", "junk") or
            "oof" in cab.get("x-ms-exchange-inbox-rules-loop", "").lower() or _ASSUNTO_AUTOMATICA.search(r.assunto)):
        return Tipo.AUTOMATICA
    if _SAIR.search(texto_novo(r.texto)[:500]):
        return Tipo.SAIDA
    return Tipo.RESPOSTA


def localizar(empresa, r: Recebida, tipo: str) -> Envio | None:
    base = Envio.objects.filter(empresa=empresa).exclude(estado=EstadoEnvio.FILA).select_related("inscricao__cadencia")
    ids = r.ids_citados
    if ids:
        e = base.filter(message_id__in=ids).order_by("-enviado_em").first()
        if e:
            return e
    if r.conversa_id:
        e = base.filter(conversa_id=r.conversa_id).order_by("-enviado_em").first()
        if e:
            return e
    desde = timezone.now() - timedelta(days=60)
    if tipo in (Tipo.DEVOLUCAO, Tipo.DEVOLUCAO_TEMP):
        # o endereço que falhou aparece no corpo do aviso
        candidatos = {normalizar(x) for x in _EMAIL.findall(r.texto[:20000])} - {normalizar(r.caixa), normalizar(r.de)}
        if candidatos:
            return base.filter(email__in=candidatos, caixa=r.caixa, enviado_em__gte=desde).order_by("-enviado_em").first()
        return None
    return base.filter(email=normalizar(r.de), enviado_em__gte=desde).order_by("-enviado_em").first()


def processar(empresa, r: Recebida) -> str | None:
    """Classifica, liga ao envio e trata. Devolve o tipo, ou None se já tinha sido processada."""
    tipo = classificar(r)
    envio = localizar(empresa, r, tipo)
    if envio is None and tipo in (Tipo.RESPOSTA, Tipo.SAIDA, Tipo.AUTOMATICA):
        tipo_registro = Tipo.OUTRA  # e-mail comum da caixa: não é com a gente
    else:
        tipo_registro = tipo
    try:
        with transaction.atomic():
            MensagemRecebida.objects.create(empresa=empresa, caixa=r.caixa, chave=r.chave[:300], tipo=tipo_registro,
                                            de=r.de[:200], assunto=r.assunto[:250], envio=envio, recebida_em=r.data)
    except IntegrityError:
        return None
    if tipo_registro in (Tipo.RESPOSTA, Tipo.SAIDA, Tipo.OUTRA):
        from nucleo.eventos import publicar

        # Conversas guarda a mensagem inteira quando é de um contato (ou resposta a um envio)
        publicar("email.recebido", empresa, mensagem=r.como_dict(), envio_id=envio.id if envio else None)
    if tipo_registro == Tipo.OUTRA or envio is None:
        return tipo_registro
    if tipo in (Tipo.RESPOSTA, Tipo.SAIDA):
        _resposta(empresa, envio, r, saida=tipo == Tipo.SAIDA)
    elif tipo == Tipo.AUTOMATICA:
        registrar_atividade(empresa, titulo=f"Resposta automática: {r.assunto[:150]}",
                            texto=texto_novo(r.texto)[:1000], tipo="email", modulo="marketing",
                            contato_id=envio.contato_id, pessoa_id=envio.pessoa_id)
    elif tipo == Tipo.DEVOLUCAO:
        devolver(empresa, envio, detalhe=texto_novo(r.texto)[:500] or r.assunto)
    else:
        registrar_atividade(empresa, titulo="E-mail não entregue (temporário)", texto=r.assunto[:300], tipo="email",
                            modulo="marketing", contato_id=envio.contato_id, pessoa_id=envio.pessoa_id)
    return tipo


def _resposta(empresa, envio: Envio, r: Recebida, saida: bool) -> None:
    from agenda.models import Tarefa
    from marketing.cadencias import SAIDAS, sair
    from nucleo.eventos import publicar

    agora = timezone.now()
    Envio.objects.filter(pk=envio.pk, respondido_em__isnull=True).update(respondido_em=r.data or agora)
    previa = texto_novo(r.texto)[:2000]
    registrar_atividade(empresa, titulo=f"Respondeu o e-mail: {envio.assunto[:150]}", texto=previa, tipo="email",
                        modulo="marketing", contato_id=envio.contato_id, pessoa_id=envio.pessoa_id)
    i = envio.inscricao
    if i is not None and i.estado in (EstadoInscricao.ATIVA, EstadoInscricao.PAUSADA):
        if saida or (i.cadencia.sair_quando or {}).get("respondeu", True):
            sair(i, "Pediu para não receber mais" if saida else SAIDAS["respondeu"])
    if saida:
        suprimir(empresa, envio.email, Supressao.Motivo.DESCADASTRO, envio=envio)
    responsavel = envio.remetente or (i.responsavel if i else None)
    # E-mail avulso: a conversa fica marcada como não lida em Conversas, sem tarefa a mais
    if responsavel is not None and not saida and not envio.avulso:
        Tarefa.objects.create(empresa=empresa, contato=envio.contato, pessoa=envio.pessoa, modulo="marketing",
                              registro_id=i.id if i else None, responsavel=responsavel, tipo="email", prazo=agora,
                              titulo=f"Responder {envio.nome or envio.email}"[:200],
                              notas=f"Respondeu “{envio.assunto[:120]}”:\n{previa[:800]}")
    publicar("marketing.respondeu", empresa, envio_id=envio.id, contato_id=envio.contato_id,
             pessoa_id=envio.pessoa_id, saida=saida)


def devolver(empresa, envio: Envio, detalhe: str = "", motivo: str = Supressao.Motivo.DEVOLUCAO) -> None:
    """E-mail que não existe (ou reclamação): para de mandar para ele em tudo e confere a caixa."""
    from marketing import ritmo
    from marketing.cadencias import sair_por_evento

    if envio.estado != EstadoEnvio.DEVOLVIDO:
        envio.estado, envio.erro = EstadoEnvio.DEVOLVIDO, (detalhe or "Devolvido pelo servidor do destinatário")[:1000]
        envio.save(update_fields=["estado", "erro"])
    novo = suprimir(empresa, envio.email, motivo, envio=envio)
    sair_por_evento(empresa, "descadastro", contato_id=None, pessoa_id=None, email=envio.email)
    if novo:
        rotulo = "Marcou o e-mail como spam" if motivo == Supressao.Motivo.RECLAMACAO else f"E-mail devolvido: {envio.email}"
        registrar_atividade(empresa, titulo=rotulo, texto=detalhe[:500], tipo="email", modulo="marketing",
                            contato_id=envio.contato_id, pessoa_id=envio.pessoa_id)
    if ritmo.conferir(empresa, envio.caixa):
        log.warning("caixa %s pausada por devoluções", envio.caixa)


# ------------------------------------------------------------------ Microsoft 365

def _de_graph(caixa: str, m: dict) -> Recebida:
    cab = {h.get("name", "").lower(): h.get("value", "") for h in (m.get("internetMessageHeaders") or [])}
    if m.get("internetMessageId") and "message-id" not in cab:
        cab["message-id"] = m["internetMessageId"]
    corpo = (m.get("body") or {})
    texto = corpo.get("content") or m.get("bodyPreview") or ""
    if (corpo.get("contentType") or "").lower() == "html":
        texto = _html_para_texto(texto)
    data = None
    quando = m.get("receivedDateTime") or m.get("sentDateTime")
    if quando:
        try:
            data = datetime.fromisoformat(quando.replace("Z", "+00:00"))
        except ValueError:
            pass
    remetente = (m.get("from") or {}).get("emailAddress") or {}
    para = [normalizar((d.get("emailAddress") or {}).get("address"))
            for d in (m.get("toRecipients") or []) + (m.get("ccRecipients") or [])]
    return Recebida(chave=f"ms:{m.get('internetMessageId') or m.get('id')}", caixa=caixa,
                    de=normalizar(remetente.get("address")), nome_de=(remetente.get("name") or "")[:200],
                    assunto=m.get("subject") or "", data=data, cabecalhos=cab, texto=texto,
                    conversa_id=m.get("conversationId") or "", tipo_conteudo=cab.get("content-type", ""),
                    graph_id=m.get("id") or "", para=[p for p in para if p], anexos=bool(m.get("hasAttachments")))


def _html_para_texto(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    html = re.sub(r"<[^>]+>", " ", html)
    from html import unescape

    return re.sub(r"[ \t]+", " ", unescape(html)).strip()


def ler_microsoft(empresa, caixa: CaixaEnvio) -> int:
    from integracoes import microsoft

    desde = (caixa.ultima_leitura_em or timezone.now() - timedelta(days=3)) - timedelta(minutes=10)
    inicio = timezone.now()
    try:
        mensagens = microsoft.recebidas(empresa, caixa.email, desde.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    except microsoft.ErroMicrosoft as e:
        CaixaEnvio.objects.filter(pk=caixa.pk).update(erro_leitura=str(e)[:300])
        if e.temporario:
            raise
        return 0
    n = sum(1 for m in mensagens if processar(empresa, _de_graph(caixa.email, m)))
    CaixaEnvio.objects.filter(pk=caixa.pk).update(ultima_leitura_em=inicio, erro_leitura="")
    return n


# ------------------------------------------------------------------ IMAP

def _de_email(caixa: str, chave: str, bruto: bytes) -> Recebida:
    msg = email.message_from_bytes(bruto, policy=email.policy.default)
    cab = {k.lower(): str(v) for k, v in msg.items()}
    partes = []
    for parte in msg.walk():
        ctype = parte.get_content_type()
        if ctype in ("text/plain", "message/delivery-status", "text/rfc822-headers"):
            try:
                partes.append(parte.get_content() if ctype == "text/plain" else parte.as_string())
            except (LookupError, ValueError):
                continue
        elif ctype == "message/rfc822":
            partes.append(parte.as_string()[:5000])
    if not partes:
        for parte in msg.walk():
            if parte.get_content_type() == "text/html":
                try:
                    partes.append(_html_para_texto(parte.get_content()))
                except (LookupError, ValueError):
                    pass
                break
    de = getaddresses([cab.get("from", "")])
    para = [normalizar(e) for _, e in getaddresses([cab.get("to", ""), cab.get("cc", "")]) if e]
    arquivos, total = [], 0
    for p in msg.walk():
        if p.get_content_disposition() != "attachment" or p.get_content_maintype() == "multipart":
            continue
        try:
            conteudo = p.get_payload(decode=True) or b""
        except (LookupError, ValueError):
            continue
        total += len(conteudo)
        if len(conteudo) <= ANEXO_MAX and total <= ANEXOS_TOTAL:
            arquivos.append({"nome": p.get_filename() or "anexo", "mime": p.get_content_type(), "conteudo": conteudo})
    anexos = total > 0
    data = None
    try:
        data = parsedate_to_datetime(cab["date"]) if cab.get("date") else None
    except (TypeError, ValueError):
        pass
    return Recebida(chave=f"imap:{cab.get('message-id') or chave}", caixa=caixa, de=normalizar(de[0][1] if de else ""),
                    nome_de=(de[0][0] if de else "")[:200], assunto=cab.get("subject", ""), data=data, cabecalhos=cab,
                    texto="\n".join(partes), tipo_conteudo=msg.get_content_type() + " " + cab.get("content-type", ""),
                    para=para, anexos=anexos, arquivos=arquivos)


def ler_imap(empresa, dados: dict, caixa: str) -> int:
    """Lê (sem marcar como lida) as mensagens dos últimos 3 dias da INBOX."""
    porta = int(dados.get("porta") or 993)
    con = imaplib.IMAP4_SSL(dados["host"], porta, timeout=30) if porta == 993 else imaplib.IMAP4(dados["host"], porta, timeout=30)
    n = 0
    try:
        if porta != 993:
            con.starttls()
        con.login(dados["usuario"], dados["senha"])
        con.select("INBOX", readonly=True)
        desde = (timezone.now() - timedelta(days=3)).strftime("%d-%b-%Y")
        _, ids = con.search(None, "SINCE", desde)
        for num in (ids[0].split() if ids and ids[0] else [])[-300:]:
            _, dados_msg = con.fetch(num, "(BODY.PEEK[])")
            bruto = next((p[1] for p in dados_msg if isinstance(p, tuple)), None)
            if bruto and processar(empresa, _de_email(caixa, num.decode(), bruto)):
                n += 1
    finally:
        try:
            con.logout()
        except (imaplib.IMAP4.error, OSError):
            pass
    return n
