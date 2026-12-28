"""WhatsApp em Conversas.

Com o número da empresa ligado (Evolution API), as mensagens saem do CRM e as respostas, mídias e o
status (entregue, lida) voltam pelo webhook. Sem ele, o CRM registra o que o vendedor escreveu e abre o
WhatsApp Web/app com o texto pronto (as respostas não voltam).

Uma conversa por número e empresa. A chave junta as duas formas do celular brasileiro (com e sem o 9),
porque o WhatsApp às vezes informa o número sem ele.
"""

import base64
import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from contatos.models import Contato, Pessoa
from contatos.servicos import registrar_atividade
from conversas import evolution
from conversas.models import Canal, ConfigWhatsapp, Conversa, Direcao, Mensagem, Origem
from nucleo.ids import novo_id
from propostas.regras.documentos import so_digitos, whatsapp_internacional

log = logging.getLogger("conversas")

CAIXA = "whatsapp"
MIDIA_MAX = 16 * 1024 * 1024
LIMITE_DIA_USUARIO = 300


class ErroEnvio(Exception):
    pass


def normalizar(numero: str) -> str:
    d = so_digitos(numero or "")
    return whatsapp_internacional(d) if len(d) >= 10 else ""


def chave(numero: str) -> str:
    """Brasil: 55 + DDD + 8 últimos dígitos (iguala com e sem o 9). Outros países: o número todo."""
    d = so_digitos(numero or "")
    if d.startswith("55") and len(d) in (12, 13):
        return f"55{d[2:4]}{d[-8:]}"
    return d


def config(empresa) -> ConfigWhatsapp | None:
    return ConfigWhatsapp.objects.filter(empresa=empresa).first()


def ligado(empresa) -> bool:
    c = config(empresa)
    return bool(c and c.conectado)


# ------------------------------------------------------------------ contatos e conversas

def numeros(contato, pessoa) -> list[dict]:
    """Números que dá para chamar: da pessoa, ou da empresa e das pessoas dela (celular primeiro)."""
    vistos, saida = set(), []

    def por(nome, valor, rotulo, p=None, c=None):
        n = normalizar(valor)
        if n and chave(n) not in vistos:
            vistos.add(chave(n))
            saida.append({"numero": n, "nome": nome, "rotulo": rotulo, "pessoa": p, "contato": c})

    pessoas = [pessoa] if pessoa else (list(contato.pessoas.filter(excluido_em__isnull=True)) if contato else [])
    for p in pessoas:
        por(p.nome, p.celular, "celular", p, p.organizacao)
        por(p.nome, p.telefone, "telefone", p, p.organizacao)
    if contato and not pessoa:
        nome = contato.responsavel or contato.organizacao
        por(nome, contato.celular, "celular da empresa", None, contato)
        por(nome, contato.telefone, "telefone da empresa", None, contato)
    return saida


def contato_do_numero(empresa, numero: str):
    """(contato, pessoa) donos do número, comparando sem formatação e com ou sem o 9."""
    k = chave(numero)
    if len(k) < 8:
        return None, None
    fim = k[-4:]
    for p in Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True).filter(
            Q(celular__contains=fim) | Q(telefone__contains=fim)).select_related("organizacao")[:50]:
        if k in (chave(normalizar(p.celular)), chave(normalizar(p.telefone))):
            return p.organizacao, p
    for c in Contato.objects.filter(empresa=empresa, excluido_em__isnull=True).filter(
            Q(celular__contains=fim) | Q(telefone__contains=fim))[:50]:
        if k in (chave(normalizar(c.celular)), chave(normalizar(c.telefone))):
            return c, None
    return None, None


def conversa_do_numero(empresa, numero: str):
    return Conversa.objects.filter(empresa=empresa, canal=Canal.WHATSAPP, caixa=CAIXA, chave=chave(numero)).first()


def _abrir(empresa, numero, nome, contato, pessoa, responsavel):
    c = conversa_do_numero(empresa, numero)
    if c is not None:
        return c
    try:
        with transaction.atomic():
            return Conversa.objects.create(empresa=empresa, canal=Canal.WHATSAPP, caixa=CAIXA, chave=chave(numero),
                                           assunto="WhatsApp", email=numero, nome=(nome or f"+{numero}")[:200],
                                           contato=contato, pessoa=pessoa, responsavel=responsavel)
    except IntegrityError:
        return conversa_do_numero(empresa, numero)


def _guardar(c, *, direcao, origem, texto, data, chave_msg, message_id="", autor=None, de="", situacao="",
             arquivos=()) -> Mensagem | None:
    from conversas import correio

    m = correio._guardar(c, direcao=direcao, origem=origem, de=de, para=f"+{c.email}" if direcao == Direcao.SAIDA else "",
                         assunto="", texto=texto, data=data, chave=chave_msg, message_id=message_id, autor=autor,
                         anexos=bool(arquivos))
    if m is None:
        return None
    if situacao:
        Mensagem.objects.filter(pk=m.pk).update(situacao=situacao)
        m.situacao = situacao
    if arquivos:
        correio.guardar_arquivos(m, list(arquivos))
    return m


# ------------------------------------------------------------------ envio

def enviar(empresa, usuario, c: Conversa, texto: str, anexos: list | None = None) -> Mensagem:
    """Envia pelo número da empresa (Evolution API)."""
    from nucleo.limite import permitir

    texto = (texto or "").strip()[:4000]
    anexos = anexos or []
    if not texto and not anexos:
        raise ErroEnvio("Escreva a mensagem.")
    cfg = config(empresa)
    if not (cfg and cfg.conectado):
        raise ErroEnvio("O WhatsApp da empresa não está conectado.")
    if not permitir(f"whatsapp:{usuario.pk}", LIMITE_DIA_USUARIO, 86400):
        raise ErroEnvio(f"Limite de {LIMITE_DIA_USUARIO} mensagens de WhatsApp por dia por usuário atingido.")
    try:
        d = evolution.dados(empresa, cfg)
        ids = []
        if texto:
            ids.append(evolution.enviar_texto(d, c.email, texto))
        for a in anexos:
            ids.append(evolution.enviar_midia(d, c.email, a))
    except evolution.ErroWhatsapp as e:
        raise ErroEnvio(f"O WhatsApp não enviou: {e}") from e
    agora = timezone.now()
    m = _guardar(c, direcao=Direcao.SAIDA, origem=Origem.CRM, texto=texto, data=agora,
                 chave_msg=f"wa:{ids[0] or novo_id()}", message_id=ids[0] if ids else "", autor=usuario,
                 de=usuario.nome, situacao="enviada", arquivos=anexos)
    # as mídias têm id próprio no WhatsApp: guarda para o eco do webhook não duplicar
    for extra in ids[1:]:
        if extra:
            Mensagem.objects.get_or_create(empresa=empresa, chave=f"wa:{extra}", defaults={
                "conversa": c, "direcao": Direcao.SAIDA, "origem": Origem.CRM, "texto": "", "data": agora,
                "message_id": extra, "autor": usuario, "situacao": "enviada", "de": usuario.nome})
    Conversa.objects.filter(pk=c.pk).update(nao_lida=False, responsavel=c.responsavel or usuario)
    registrar_atividade(empresa, titulo=f"WhatsApp para {c.nome}", texto=texto[:600], tipo="whatsapp",
                        modulo="conversas", link=f"/admin/conversas?c={c.id}", autor=usuario,
                        contato_id=c.contato_id, pessoa_id=c.pessoa_id)
    return m


def registrar_e_link(empresa, usuario, op: dict, texto: str) -> str:
    """Sem o número ligado: guarda a mensagem na conversa e devolve o link do WhatsApp com o texto."""
    numero = op["numero"]
    c = _abrir(empresa, numero, op["nome"], op["contato"], op["pessoa"], usuario)
    _guardar(c, direcao=Direcao.SAIDA, origem=Origem.WHATSAPP_WEB, texto=texto, data=timezone.now(),
             chave_msg=f"wa:{novo_id()}", autor=usuario, de=usuario.nome)
    Conversa.objects.filter(pk=c.pk).update(nao_lida=False, responsavel=c.responsavel or usuario)
    registrar_atividade(empresa, titulo=f"WhatsApp para {op['nome']}", texto=texto[:600], tipo="whatsapp",
                        modulo="conversas", link=f"/admin/conversas?c={c.id}", autor=usuario,
                        contato_id=op["contato"].id if op["contato"] else None,
                        pessoa_id=op["pessoa"].id if op["pessoa"] else None)
    return f"https://wa.me/{numero}?text={quote(texto)}"


def abrir_para(empresa, usuario, op: dict) -> Conversa:
    return _abrir(empresa, op["numero"], op["nome"], op["contato"], op["pessoa"], usuario)


def historico(empresa, numero: str, limite: int = 20) -> list:
    c = conversa_do_numero(empresa, numero)
    return list(c.mensagens.order_by("-data")[:limite])[::-1] if c else []


# ------------------------------------------------------------------ webhook

SITUACOES = {"server_ack": "enviada", "delivery_ack": "entregue", "read": "lida", "played": "lida", "error": "falhou"}
ORDEM = ["", "enviada", "entregue", "lida"]


def receber(cfg: ConfigWhatsapp, payload: dict) -> int:
    """Trata um evento da Evolution API. Devolve quantas mensagens novas entraram."""
    empresa = cfg.empresa
    evento = (payload.get("event") or "").lower().replace("_", ".")
    dados = payload.get("data")
    ConfigWhatsapp.objects.filter(pk=cfg.pk).update(ultimo_evento_em=timezone.now())
    if evento == "connection.update":
        estado = ((dados or {}).get("state") or "").lower()
        if estado:
            campos = {"estado": estado}
            if estado == "open":
                campos["conectado_em"] = timezone.now()
                jid = (dados or {}).get("wuid") or ""
                if jid:
                    campos["numero"] = jid.split("@")[0][:20]
            ConfigWhatsapp.objects.filter(pk=cfg.pk).update(**campos)
        return 0
    lista = dados if isinstance(dados, list) else [dados] if isinstance(dados, dict) else []
    if evento == "messages.update":
        for d in lista:
            _situacao(empresa, d)
        return 0
    if evento != "messages.upsert":
        return 0
    n = 0
    for d in lista:
        try:
            if _mensagem(empresa, cfg, d):
                n += 1
        except Exception:  # uma mensagem estranha não derruba as outras
            log.exception("whatsapp: falha ao tratar mensagem")
    return n


def _situacao(empresa, d: dict) -> None:
    mid = d.get("keyId") or (d.get("key") or {}).get("id") or ""
    nova = SITUACOES.get(str(d.get("status") or "").lower(), "")
    if not (mid and nova):
        return
    m = Mensagem.objects.filter(empresa=empresa, message_id=mid).first()
    if m and (nova == "falhou" or ORDEM.index(nova) > ORDEM.index(m.situacao if m.situacao in ORDEM else "")):
        Mensagem.objects.filter(pk=m.pk).update(situacao=nova)


def _numero_do(d: dict) -> str:
    k = d.get("key") or {}
    for jid in (k.get("remoteJid"), k.get("remoteJidAlt"), k.get("senderPn"), d.get("senderPn")):
        if jid and jid.endswith("@s.whatsapp.net"):
            return so_digitos(jid.split("@")[0].split(":")[0])
    return ""  # grupo, status, canal ou id sem número: fica fora


def _conteudo(msg: dict) -> tuple[str, dict | None]:
    """(texto, arquivo) da mensagem do WhatsApp."""
    if not msg:
        return "", None
    if "documentWithCaptionMessage" in msg:
        msg = {**msg, **((msg["documentWithCaptionMessage"] or {}).get("message") or {})}
    if "ephemeralMessage" in msg:
        msg = {**msg, **((msg["ephemeralMessage"] or {}).get("message") or {})}
    b64 = msg.get("base64") or ""
    for tipo, rotulo, ext in (("imageMessage", "imagem", "jpg"), ("videoMessage", "vídeo", "mp4"),
                              ("documentMessage", "documento", "pdf"), ("audioMessage", "áudio", "ogg"),
                              ("stickerMessage", "figurinha", "webp")):
        m = msg.get(tipo)
        if m is None:
            continue
        texto = m.get("caption") or ("" if tipo == "documentMessage" else f"({rotulo})")
        arquivo = None
        if b64 and tipo != "stickerMessage":
            try:
                conteudo = base64.b64decode(b64.split(",", 1)[-1], validate=False)
            except (ValueError, TypeError):
                conteudo = b""
            if 0 < len(conteudo) <= MIDIA_MAX:
                mime = (m.get("mimetype") or "application/octet-stream").split(";")[0][:100]
                nome = m.get("fileName") or f"{rotulo}-{timezone.localtime():%Y%m%d-%H%M%S}.{_ext(mime, ext)}"
                arquivo = {"nome": nome, "mime": mime, "conteudo": conteudo}
        if tipo == "documentMessage" and not texto:
            texto = "" if arquivo else f"(documento: {m.get('fileName') or 'arquivo'})"
        return texto, arquivo
    if msg.get("conversation"):
        return msg["conversation"], None
    if msg.get("extendedTextMessage"):
        return (msg["extendedTextMessage"] or {}).get("text") or "", None
    if msg.get("locationMessage"):
        loc = msg["locationMessage"]
        return f"(localização: {loc.get('degreesLatitude')}, {loc.get('degreesLongitude')})", None
    if msg.get("contactMessage"):
        return f"(contato: {(msg['contactMessage'] or {}).get('displayName', '')})", None
    if msg.get("reactionMessage") or msg.get("protocolMessage"):
        return "", None  # reação, apagada, editada: não vira mensagem
    return "(mensagem de um tipo que o CRM ainda não mostra; veja no celular)", None


def _ext(mime: str, padrao: str) -> str:
    sub = mime.split("/")[-1]
    return sub if re.fullmatch(r"[a-z0-9]{2,5}", sub) else padrao


def _mensagem(empresa, cfg, d: dict) -> Mensagem | None:
    k = d.get("key") or {}
    mid = k.get("id") or ""
    numero = _numero_do(d)
    if not (mid and numero):
        return None
    texto, arquivo = _conteudo(d.get("message") or {})
    if not texto and not arquivo:
        return None
    if Mensagem.objects.filter(empresa=empresa, message_id=mid).exists():
        return None  # eco do que o CRM enviou, ou repetido
    eu = bool(k.get("fromMe"))
    ts = d.get("messageTimestamp")
    try:
        data = datetime.fromtimestamp(int(ts), tz=UTC) if ts else timezone.now()
    except (TypeError, ValueError):
        data = timezone.now()
    c = conversa_do_numero(empresa, numero)
    contato = pessoa = None
    if c is None:
        contato, pessoa = contato_do_numero(empresa, numero)
        if contato is None and pessoa is None:
            if eu:
                return None  # mandado pelo celular a quem não está no CRM: não é com a gente
            if cfg.criar_leads:
                contato, pessoa = _novo_lead(empresa, numero, d.get("pushName") or "")
        nome = (pessoa.nome if pessoa else None) or (d.get("pushName") if not eu else "") or f"+{numero}"
        responsavel = contato.dono if contato and contato.dono_id else None
        c = _abrir(empresa, numero, nome, contato, pessoa, responsavel)
    elif not eu and c.email != numero:
        Conversa.objects.filter(pk=c.pk).update(email=numero)  # responde no formato que o WhatsApp usa
    anterior = c.mensagens.filter(direcao=Direcao.ENTRADA).order_by("-data").values_list("data", flat=True).first()
    m = _guardar(c, direcao=Direcao.SAIDA if eu else Direcao.ENTRADA, origem=Origem.CELULAR if eu else Origem.RECEBIDA,
                 texto=texto, data=data, chave_msg=f"wa:{mid}", message_id=mid,
                 de=cfg.numero if eu else (d.get("pushName") or f"+{numero}"), situacao="enviada" if eu else "",
                 arquivos=[arquivo] if arquivo else [])
    if m is not None and not eu and (anterior is None or data - anterior > timedelta(hours=6)):
        # uma entrada na linha do tempo por "rodada" de conversa, não por mensagem
        registrar_atividade(empresa, titulo=f"WhatsApp de {c.nome}", texto=texto[:600], tipo="whatsapp",
                            modulo="conversas", link=f"/admin/conversas?c={c.id}", contato_id=c.contato_id,
                            pessoa_id=c.pessoa_id)
    return m


def _novo_lead(empresa, numero: str, nome: str):
    """Número desconhecido escreveu: vira lead (com o módulo Leads) ou contato simples."""
    from nucleo.modulos import ligado as modulo_ligado

    nome = (nome or "").strip()[:120] or f"WhatsApp +{numero}"
    celular = f"+{numero}"
    if modulo_ligado(empresa, "leads"):
        from leads.captura import Dados, registrar

        r = registrar(empresa, Dados(origem="WhatsApp", nome=nome, celular=celular,
                                     nota="Escreveu para o WhatsApp da empresa."))
        return r.contato, r.pessoa
    contato = Contato.objects.create(empresa=empresa, organizacao=nome, celular=celular, origem="WhatsApp",
                                     base_legal="legitimo_interesse")
    pessoa = Pessoa.objects.create(empresa=empresa, nome=nome, celular=celular, organizacao=contato)
    return contato, pessoa
