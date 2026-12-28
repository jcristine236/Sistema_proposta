"""Facebook (Messenger da página) e Instagram (Direct) em Conversas, pela Graph API da Meta.

O cliente entra com o Facebook (app da plataforma, META_APP_ID) e escolhe as páginas; o Instagram
profissional ligado a cada página vem junto. O token da página fica no cofre. As mensagens chegam pelo
webhook (objetos "page" e "instagram"), assinado com a chave secreta do app.

Regras da Meta para responder: até 24 h depois da última mensagem do cliente, livre; até 7 dias, como
atendimento humano (tag HUMAN_AGENT); depois disso, só quando o cliente escrever de novo.
"""

import logging
import secrets
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone

from contatos.servicos import registrar_atividade
from conversas import meta
from conversas.models import Canal, ContaSocial, Conversa, Direcao, Mensagem, Origem
from integracoes import cofre
from nucleo.ids import novo_id

log = logging.getLogger("conversas")

ESCOPOS = ["pages_show_list", "pages_messaging", "pages_manage_metadata", "pages_read_engagement",
           "pages_manage_posts", "pages_read_user_content", "pages_manage_engagement", "instagram_basic",
           "instagram_manage_messages", "instagram_content_publish", "instagram_manage_comments",
           "business_management"]
CAMPOS_PAGINA = "messages,messaging_postbacks,message_echoes,message_reads,message_deliveries,feed"
COFRE_USUARIO = "meta.usuario"
MIDIA_MAX = 25 * 1024 * 1024
LIMITE_DIA_USUARIO = 500
ROTULO = {Canal.MESSENGER: "Facebook", Canal.INSTAGRAM: "Instagram", Canal.TELEGRAM: "Telegram"}
SOCIAIS = (Canal.MESSENGER, Canal.INSTAGRAM)


class ErroEnvio(Exception):
    pass


def plataforma_configurada() -> bool:
    return bool(settings.META_APP_ID and settings.META_APP_SECRET)


def contas(empresa):
    return ContaSocial.objects.filter(empresa=empresa)


def token(conta: ContaSocial) -> str:
    t = (cofre.ler(conta.empresa, conta.cofre) or {}).get("token", "")
    if not t:
        raise meta.ErroMeta("Página desconectada: conecte de novo em Configurações → Redes sociais.")
    return t


# ------------------------------------------------------------------ conexão

def token_longo(token_curto: str) -> str:
    r = meta._req("", "GET", "oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": settings.META_APP_ID,
        "client_secret": settings.META_APP_SECRET, "fb_exchange_token": token_curto})
    t = r.get("access_token") or ""
    if not t:
        raise meta.ErroMeta("A Meta não devolveu o acesso.")
    return t


def paginas(token_usuario: str) -> list[dict]:
    r = meta._req(token_usuario, "GET", "me/accounts", params={
        "fields": "id,name,access_token,instagram_business_account{id,username}", "limit": 100})
    saida = []
    for p in r.get("data") or []:
        ig = p.get("instagram_business_account") or {}
        saida.append({"id": str(p.get("id") or ""), "nome": p.get("name") or "", "token": p.get("access_token") or "",
                      "ig_id": str(ig.get("id") or ""), "ig_usuario": ig.get("username") or ""})
    return [p for p in saida if p["id"] and p["token"]]


def pagina_info(token_pagina: str, page_id: str) -> dict:
    r = meta._req(token_pagina, "GET", page_id, params={"fields": "id,name,instagram_business_account{id,username}"})
    ig = r.get("instagram_business_account") or {}
    return {"id": str(r.get("id") or page_id), "nome": r.get("name") or "", "ig_id": str(ig.get("id") or ""),
            "ig_usuario": ig.get("username") or ""}


def ligar_pagina(empresa, usuario, p: dict, app_proprio=False, segredo="") -> ContaSocial:
    """Assina a página no app (para os eventos chegarem) e guarda o token no cofre."""
    outra = ContaSocial.objects.filter(page_id=p["id"]).exclude(empresa=empresa).exists()
    if outra:
        raise meta.ErroMeta(f"A página {p['nome'] or p['id']} já está ligada a outra empresa da plataforma.")
    meta._req(p["token"], "POST", f"{p['id']}/subscribed_apps", params={"subscribed_fields": CAMPOS_PAGINA})
    conta = ContaSocial.objects.filter(empresa=empresa, page_id=p["id"]).first() or ContaSocial(
        empresa=empresa, page_id=p["id"], token_webhook=secrets.token_urlsafe(32))
    conta.page_nome, conta.ig_id, conta.ig_usuario = p["nome"][:200], p["ig_id"], p["ig_usuario"][:100]
    conta.app_proprio, conta.erro = app_proprio, ""
    conta.save()
    dados = {"token": p["token"]}
    if segredo:
        dados["app_secret"] = segredo
    cofre.guardar(empresa, conta.cofre, dados, conta=p["nome"], usuario=usuario)
    from fila.tarefas import enfileirar

    enfileirar("conversas.importar_comentarios", empresa=empresa, chave=f"coment:{conta.id}", conta_id=conta.id)
    return conta


def desligar(conta: ContaSocial) -> None:
    try:
        meta._req(token(conta), "DELETE", f"{conta.page_id}/subscribed_apps")
    except meta.ErroMeta:
        pass  # token já revogado: desliga do mesmo jeito
    cofre.apagar(conta.empresa, conta.cofre)
    conta.delete()


# ------------------------------------------------------------------ conversas

def _conversa(conta, canal, cliente_id) -> Conversa:
    caixa = conta.page_id if canal == Canal.MESSENGER else conta.ig_id
    c = Conversa.objects.filter(empresa=conta.empresa, canal=canal, caixa=caixa, chave=cliente_id).first()
    if c is not None:
        return c
    try:
        with transaction.atomic():
            c = Conversa.objects.create(empresa=conta.empresa, canal=canal, caixa=caixa, chave=cliente_id,
                                        assunto="Instagram Direct" if canal == Canal.INSTAGRAM else "Messenger",
                                        nome=ROTULO[canal])
    except IntegrityError:
        return Conversa.objects.get(empresa=conta.empresa, canal=canal, caixa=caixa, chave=cliente_id)
    from fila.tarefas import enfileirar

    enfileirar("conversas.perfil_social", empresa=conta.empresa, chave=f"perfil:{c.id}", conversa_id=c.id)
    return c


def conta_da(c: Conversa) -> ContaSocial | None:
    campo = "page_id" if c.canal == Canal.MESSENGER else "ig_id"
    return ContaSocial.objects.filter(empresa=c.empresa, **{campo: c.caixa}).first()


def completar_perfil(c: Conversa) -> None:
    """Nome (e @ do Instagram) de quem escreveu; cria o lead se a conta pedir."""
    conta = conta_da(c)
    if conta is None:
        return
    campos = "name,username" if c.canal == Canal.INSTAGRAM else "first_name,last_name,name"
    try:
        r = meta._req(token(conta), "GET", c.chave, params={"fields": campos})
    except meta.ErroMeta as e:
        if e.temporario:
            raise
        r = {}
    nome = (r.get("name") or " ".join(x for x in (r.get("first_name"), r.get("last_name")) if x) or "").strip()
    usuario = r.get("username") or ""
    if usuario:
        c.email = f"@{usuario}"[:160]
    if nome or usuario:
        c.nome = (nome or f"@{usuario}")[:200]
    novo = conta.criar_leads and c.pessoa_id is None and c.contato_id is None
    if novo:
        c.contato, c.pessoa = novo_lead(c.empresa, c.canal, c.nome if (nome or usuario) else "", usuario)
    c.save(update_fields=["email", "nome", "contato", "pessoa"])
    if novo:
        ligar_na_linha_do_tempo(c)


def ligar_na_linha_do_tempo(c: Conversa, autor=None) -> None:
    """Quando a conversa ganha um contato (lead novo ou vínculo manual), ela entra na linha do tempo dele."""
    registrar_atividade(c.empresa, titulo=f"{ROTULO.get(c.canal, c.get_canal_display())}: conversa com {c.nome}",
                        texto=c.previa, tipo=c.canal, modulo="conversas", link=f"/admin/conversas?c={c.id}",
                        autor=autor, contato_id=c.contato_id, pessoa_id=c.pessoa_id)


def novo_lead(empresa, canal, nome: str, usuario: str = ""):
    from contatos.models import Contato, Pessoa
    from nucleo.modulos import ligado as modulo_ligado

    from conversas.models import NOMES_REDES

    origem = ROTULO.get(canal) or NOMES_REDES.get(canal, canal)
    nome = (nome or "").strip()[:120] or (f"@{usuario}" if usuario else f"Contato do {origem}")
    nota = f"Escreveu pelo {origem}" + (f" (@{usuario})." if usuario else ".")
    if modulo_ligado(empresa, "leads"):
        from leads.captura import Dados, registrar

        r = registrar(empresa, Dados(origem=origem, nome=nome, nota=nota))
        return r.contato, r.pessoa
    contato = Contato.objects.create(empresa=empresa, organizacao=nome, origem=origem, base_legal="legitimo_interesse")
    return contato, Pessoa.objects.create(empresa=empresa, nome=nome, organizacao=contato)


def _guardar(c, **kw):
    from conversas import correio

    situacao = kw.pop("situacao", "")
    arquivos = kw.pop("arquivos", [])
    m = correio._guardar(c, assunto="", para="", anexos=bool(arquivos), **kw)
    if m is not None and situacao:
        Mensagem.objects.filter(pk=m.pk).update(situacao=situacao)
        m.situacao = situacao
    if m is not None and arquivos:
        correio.guardar_arquivos(m, arquivos)
    return m


# ------------------------------------------------------------------ webhook

def _conteudo(msg: dict) -> tuple[str, list]:
    """(texto, [(tipo, url)]) da mensagem."""
    texto = msg.get("text") or ""
    midias, extras = [], []
    for a in msg.get("attachments") or []:
        tipo = a.get("type") or ""
        url = ((a.get("payload") or {}).get("url")) or ""
        if tipo in ("image", "video", "audio", "file") and url:
            midias.append((tipo, url))
        elif tipo in ("share", "ig_reel", "reel", "story_mention", "ig_post"):
            extras.append({"story_mention": "(mencionou a empresa no story)"}.get(tipo, "(compartilhou uma publicação)")
                          + (f" {url}" if url else ""))
        elif tipo == "fallback":
            extras.append(((a.get("payload") or {}).get("title")) or "(link)")
        elif tipo == "location":
            extras.append("(localização)")
    if msg.get("reply_to", {}).get("story"):
        extras.insert(0, "(respondeu a um story)")
    return "\n".join([t for t in [texto, *extras] if t]), midias


def receber(payload: dict, so_conta: ContaSocial | None = None) -> int:
    obj = payload.get("object")
    if obj not in ("page", "instagram"):
        return 0
    canal = Canal.MESSENGER if obj == "page" else Canal.INSTAGRAM
    n = 0
    for entrada in payload.get("entry") or []:
        eid = str(entrada.get("id") or "")
        filtro = {"page_id": eid} if canal == Canal.MESSENGER else {"ig_id": eid}
        conta = ContaSocial.objects.filter(**filtro).select_related("empresa").first() if eid else None
        if conta is None or (so_conta is not None and conta.pk != so_conta.pk):
            continue
        ContaSocial.objects.filter(pk=conta.pk).update(ultimo_evento_em=timezone.now())
        if entrada.get("changes") and conta.comentarios:
            from conversas import comentarios

            for mudanca in entrada["changes"]:
                try:
                    if comentarios.receber(conta, "facebook" if canal == Canal.MESSENGER else "instagram", mudanca):
                        n += 1
                except Exception:
                    log.exception("redes: falha ao tratar comentário")
        if not (conta.messenger if canal == Canal.MESSENGER else conta.instagram):
            continue
        for ev in entrada.get("messaging") or []:
            try:
                if _evento(conta, canal, eid, ev):
                    n += 1
            except Exception:
                log.exception("redes: falha ao tratar evento")
    return n


ORDEM = ["", "enviada", "entregue", "lida"]


def _subir(empresa, filtro, nova):
    for m in Mensagem.objects.filter(empresa=empresa, direcao=Direcao.SAIDA, **filtro):
        if ORDEM.index(nova) > ORDEM.index(m.situacao if m.situacao in ORDEM else ""):
            Mensagem.objects.filter(pk=m.pk).update(situacao=nova)


def _evento(conta, canal, eid, ev) -> bool:
    empresa = conta.empresa
    remetente = str((ev.get("sender") or {}).get("id") or "")
    destinatario = str((ev.get("recipient") or {}).get("id") or "")
    if "read" in ev or "delivery" in ev:
        caixa = conta.page_id if canal == Canal.MESSENGER else conta.ig_id
        c = Conversa.objects.filter(empresa=empresa, canal=canal, caixa=caixa, chave=remetente).first()
        if c is None:
            return False
        if ev.get("read", {}).get("mid"):
            _subir(empresa, {"conversa": c, "message_id": ev["read"]["mid"]}, "lida")
        elif ev.get("read", {}).get("watermark"):
            ate = datetime.fromtimestamp(int(ev["read"]["watermark"]) / 1000, tz=UTC)
            _subir(empresa, {"conversa": c, "data__lte": ate}, "lida")
        for mid in (ev.get("delivery") or {}).get("mids") or []:
            _subir(empresa, {"conversa": c, "message_id": mid}, "entregue")
        return False
    msg = ev.get("message") or {}
    if ev.get("postback"):
        msg = {"mid": f"pb:{ev.get('timestamp')}:{remetente}", "text": ev["postback"].get("title") or ""}
    mid = msg.get("mid") or ""
    if not mid or msg.get("is_deleted") or msg.get("is_unsupported"):
        return False
    eu = bool(msg.get("is_echo")) or remetente == eid
    cliente = destinatario if eu else remetente
    if not cliente or Mensagem.objects.filter(empresa=empresa, message_id=mid).exists():
        return False
    texto, midias = _conteudo(msg)
    if not texto and not midias:
        return False
    try:
        data = datetime.fromtimestamp(int(ev.get("timestamp")) / 1000, tz=UTC)
    except (TypeError, ValueError):
        data = timezone.now()
    c = _conversa(conta, canal, cliente)
    anterior = c.mensagens.filter(direcao=Direcao.ENTRADA).order_by("-data").values_list("data", flat=True).first()
    m = _guardar(c, direcao=Direcao.SAIDA if eu else Direcao.ENTRADA, origem=Origem.APP_META if eu else Origem.RECEBIDA,
                 de=(conta.page_nome if canal == Canal.MESSENGER else f"@{conta.ig_usuario}") if eu else c.nome,
                 texto=texto, data=data, chave=f"meta:{mid}", message_id=mid, situacao="enviada" if eu else "")
    if m is None:
        return False
    if midias:
        from fila.tarefas import enfileirar

        Mensagem.objects.filter(pk=m.pk).update(anexos=True, anexos_obs="baixando")
        enfileirar("conversas.baixar_midia_social", empresa=empresa, mensagem_id=m.pk, midias=midias)
    if not eu and (anterior is None or data - anterior > timedelta(hours=6)):
        registrar_atividade(empresa, titulo=f"{ROTULO[canal]}: mensagem de {c.nome}", texto=(texto or "(arquivo)")[:600],
                            tipo=canal, modulo="conversas", link=f"/admin/conversas?c={c.id}",
                            contato_id=c.contato_id, pessoa_id=c.pessoa_id)
    return True


HOSTS_MIDIA = (".fbcdn.net", ".fbsbx.com", ".facebook.com", ".cdninstagram.com", ".instagram.com")
EXT = {"image": "jpg", "video": "mp4", "audio": "mp4", "file": "bin"}
NOMES = {"image": "imagem", "video": "video", "audio": "audio", "file": "arquivo"}


def baixar_midias(m: Mensagem, midias: list) -> int:
    import mimetypes
    import urllib.parse
    import urllib.request

    from conversas import correio

    arquivos, grandes = [], 0
    for i, (tipo, url) in enumerate(midias[:10]):
        partes = urllib.parse.urlsplit(url)
        if partes.scheme != "https" or not (partes.hostname or "").endswith(HOSTS_MIDIA):
            continue
        status, bruto, mime = meta._abrir(urllib.request.Request(url), 120)
        if len(bruto) > MIDIA_MAX:
            grandes += 1
            continue
        mime = (mime or "application/octet-stream").split(";")[0].strip()[:100]
        nome = urllib.parse.unquote(partes.path.rsplit("/", 1)[-1])[:120] if tipo == "file" else ""
        if not nome or "." not in nome:
            ext = (mimetypes.guess_extension(mime) or f".{EXT[tipo]}").lstrip(".")
            nome = f"{NOMES[tipo]}-{timezone.localtime(m.data):%Y%m%d-%H%M%S}{'-' + str(i + 1) if i else ''}.{ext}"
        arquivos.append({"nome": nome, "mime": mime, "conteudo": bruto})
    if arquivos:
        correio.guardar_arquivos(m, arquivos)
    Mensagem.objects.filter(pk=m.pk).update(anexos_obs="Arquivo maior que 25 MB: veja no app" if grandes else "")
    return len(arquivos)


# ------------------------------------------------------------------ envio

def prazo(c: Conversa) -> str:
    """"livre" (até 24 h), "humano" (até 7 dias, como atendimento humano) ou "fechada"."""
    ultima = c.mensagens.filter(direcao=Direcao.ENTRADA).order_by("-data").values_list("data", flat=True).first()
    if ultima is None:
        return "fechada"
    passou = timezone.now() - ultima
    return "livre" if passou < timedelta(hours=24) else "humano" if passou < timedelta(days=7) else "fechada"


def link_publico(request, arquivo) -> str:
    """Endereço temporário (1 hora) para a Meta buscar o arquivo que vamos enviar."""
    from leads.fontes import base_publica

    return f"{base_publica(request)}/api/conversas/arquivo/{signing.dumps(arquivo.id, salt='conversas-arquivo')}"


def enviar(request, c: Conversa, texto: str, anexos: list | None = None) -> Mensagem:
    from conversas import correio
    from nucleo.limite import permitir

    empresa, usuario = request.empresa, request.usuario
    texto = (texto or "").strip()[:2000]
    anexos = anexos or []
    if not texto and not anexos:
        raise ErroEnvio("Escreva a mensagem.")
    conta = conta_da(c)
    if conta is None:
        raise ErroEnvio("A página dessa conversa não está mais ligada ao CRM.")
    janela = prazo(c)
    if janela == "fechada":
        raise ErroEnvio("A Meta só deixa responder até 7 dias depois da última mensagem do cliente. "
                        "Quando ele escrever de novo, a conversa abre.")
    if not permitir(f"redes:{usuario.pk}", LIMITE_DIA_USUARIO, 86400):
        raise ErroEnvio(f"Limite de {LIMITE_DIA_USUARIO} mensagens por dia por usuário atingido.")
    base = {"recipient": {"id": c.chave}}
    if janela == "livre":
        base["messaging_type"] = "RESPONSE"
    else:
        base.update({"messaging_type": "MESSAGE_TAG", "tag": "HUMAN_AGENT"})
    agora = timezone.now()
    m = _guardar(c, direcao=Direcao.SAIDA, origem=Origem.CRM, de=usuario.nome, texto=texto, data=agora,
                 chave=f"meta:crm:{novo_id()}", autor=usuario, situacao="", arquivos=anexos)
    ids = []
    try:
        tk = token(conta)
        if texto:
            ids.append(meta._req(tk, "POST", f"{conta.page_id}/messages", {**base, "message": {"text": texto}}))
        for a in m.arquivos.all() if anexos else []:
            tipo = "image" if a.mime.startswith("image/") else "video" if a.mime.startswith("video/") \
                else "audio" if a.mime.startswith("audio/") else "file"
            ids.append(meta._req(tk, "POST", f"{conta.page_id}/messages", {**base, "message": {"attachment": {
                "type": tipo, "payload": {"url": link_publico(request, a), "is_reusable": False}}}}, timeout=120))
    except meta.ErroMeta as e:
        if not ids:
            correio.apagar_mensagem(m)
            if janela == "humano" and e.codigo in (10, 200, 551):
                raise ErroEnvio("Passaram mais de 24 horas e a Meta ainda não liberou a resposta como atendimento "
                                "humano para este app. Espere o cliente escrever de novo.") from e
            raise ErroEnvio(f"Não enviou: {e}") from e
        Mensagem.objects.filter(pk=m.pk).update(anexos_obs=f"Parte não foi enviada: {e}"[:200])
    mids = [r.get("message_id") for r in ids if r.get("message_id")]
    Mensagem.objects.filter(pk=m.pk).update(message_id=mids[0] if mids else "", situacao="enviada")
    for extra in mids[1:]:  # o eco de cada parte não deve virar mensagem nova
        Mensagem.objects.get_or_create(empresa=empresa, chave=f"meta:{extra}", defaults={
            "conversa": c, "direcao": Direcao.SAIDA, "origem": Origem.CRM, "texto": "", "data": agora,
            "message_id": extra, "autor": usuario, "situacao": "enviada", "de": usuario.nome})
    Conversa.objects.filter(pk=c.pk).update(nao_lida=False, responsavel=c.responsavel or usuario)
    registrar_atividade(empresa, titulo=f"{ROTULO[c.canal]}: mensagem para {c.nome}", texto=texto[:600], tipo=c.canal,
                        modulo="conversas", link=f"/admin/conversas?c={c.id}", autor=usuario,
                        contato_id=c.contato_id, pessoa_id=c.pessoa_id)
    return m


def arquivo_do_link(assinado: str):
    from conversas.models import Arquivo

    try:
        aid = signing.loads(assinado, salt="conversas-arquivo", max_age=3600)
    except signing.BadSignature:
        return None
    return Arquivo.objects.filter(pk=aid).first()
