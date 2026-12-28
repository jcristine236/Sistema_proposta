"""Telegram: o bot da empresa (criado no @BotFather) recebe e responde mensagens na Caixa de entrada e, se tiver um
canal ligado, publica os posts agendados nele. Não tem app da plataforma: o cliente cola o token do bot."""

import hmac
import json
import secrets
from datetime import UTC, datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from contatos.servicos import registrar_atividade
from conversas.models import Canal, Conversa, Direcao, Mensagem, Origem
from conversas.provedores.base import ErroRede, Provedor, http, multipart

API = "https://api.telegram.org"
TEXTO_MAX = 4096
LEGENDA_MAX = 1024
ARQUIVO_MAX = 20 * 1024 * 1024  # o bot só baixa arquivos de até 20 MB


def chamar(token: str, metodo: str, dados: dict | None = None, arquivos: list | None = None, timeout=60) -> dict:
    url = f"{API}/bot{token}/{metodo}"
    try:
        if arquivos:
            corpo, tipo = multipart({k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                                     for k, v in (dados or {}).items()}, arquivos)
            r = http("POST", url, bruto=corpo, tipo=tipo, timeout=timeout)
        else:
            r = http("POST", url, corpo=dados or {}, timeout=timeout)
    except ErroRede as e:
        if e.status == 401:
            raise ErroRede("o token do bot não vale mais: gere outro no @BotFather e conecte de novo",
                           permissao=True) from e
        raise
    if not r.dados.get("ok", True):
        raise ErroRede(r.dados.get("description") or "o Telegram recusou")
    return r.dados.get("result")


class Telegram(Provedor):
    chave, nome = "telegram", "Telegram"
    descricao = "Bot da empresa: mensagens na Caixa de entrada; canal: publicar posts."
    recursos = frozenset({"publicar", "mensagens"})
    oauth = False
    rotulo_conta = "bot"

    def configurado(self):
        return True

    def conectar(self, token_bot: str, canal: str = "") -> dict:
        token_bot = (token_bot or "").strip()
        if ":" not in token_bot:
            raise ErroRede("cole o token que o @BotFather mostrou (parece com 123456:ABC...)")
        eu = chamar(token_bot, "getMe")
        extra = {}
        canal = (canal or "").strip()
        if canal:
            if canal.startswith("https://t.me/"):
                canal = "@" + canal.rsplit("/", 1)[-1]
            if not canal.startswith(("@", "-")):
                canal = "@" + canal
            chat = chamar(token_bot, "getChat", {"chat_id": canal})
            membro = chamar(token_bot, "getChatMember", {"chat_id": chat["id"], "user_id": eu["id"]})
            if membro.get("status") not in ("administrator", "creator") or membro.get("can_post_messages") is False:
                raise ErroRede(f"adicione o bot @{eu.get('username')} como administrador do canal, com permissão "
                               "de publicar mensagens")
            extra = {"canal_id": chat["id"], "canal_nome": chat.get("title") or canal,
                     "canal_usuario": chat.get("username") or ""}
        return {"externo_id": str(eu["id"]), "nome": eu.get("first_name") or eu.get("username", "Bot"),
                "usuario": eu.get("username", ""), "extra": extra}

    def ativar_webhook(self, conta, token_bot: str, url: str) -> str:
        segredo = secrets.token_urlsafe(32)
        chamar(token_bot, "setWebhook", {"url": url, "secret_token": segredo, "allowed_updates": ["message"],
                                         "drop_pending_updates": False})
        return segredo

    def desligar(self, conta, cred):
        if cred.get("access"):
            chamar(cred["access"], "deleteWebhook")

    # --- publicar no canal
    def limites(self, texto, midias):
        erros = []
        if midias and len(texto) > LEGENDA_MAX:
            erros.append(f"com imagem ou vídeo, o texto vai até {LEGENDA_MAX} caracteres")
        if len(texto) > TEXTO_MAX:
            erros.append(f"o texto vai até {TEXTO_MAX} caracteres")
        if not texto.strip() and not midias:
            erros.append("escreva o texto")
        return erros

    def publicar(self, ctx):
        chat = ctx.conta.extra.get("canal_id")
        if not chat:
            raise ErroRede("ligue um canal ao bot em Configurações → Redes sociais")
        m = ctx.midias
        if not m:
            r = chamar(ctx.token, "sendMessage", {"chat_id": chat, "text": ctx.texto})
        elif len(m) == 1:
            metodo, campo = ("sendVideo", "video") if m[0].video else ("sendPhoto", "photo")
            r = chamar(ctx.token, metodo, {"chat_id": chat, "caption": ctx.texto},
                       [(campo, m[0].nome or campo, m[0].mime, ctx.ler(m[0]))], timeout=300)
        else:
            grupo, arquivos = [], []
            for i, x in enumerate(m):
                item = {"type": "video" if x.video else "photo", "media": f"attach://f{i}"}
                if i == 0:
                    item["caption"] = ctx.texto
                grupo.append(item)
                arquivos.append((f"f{i}", x.nome or f"f{i}", x.mime, ctx.ler(x)))
            r = chamar(ctx.token, "sendMediaGroup", {"chat_id": chat, "media": grupo}, arquivos, timeout=300)
            r = r[0] if isinstance(r, list) and r else {}
        mid = (r or {}).get("message_id", "")
        usuario = ctx.conta.extra.get("canal_usuario")
        return {"id": f"{chat}:{mid}", "link": f"https://t.me/{usuario}/{mid}" if usuario and mid else ""}


# ------------------------------------------------------------------ mensagens (bot)

def segredo_ok(cred: dict, cabecalho: str) -> bool:
    return bool(cred.get("segredo")) and hmac.compare_digest(cred["segredo"], cabecalho or "")


def _conversa(conta, chat: dict, de: dict) -> Conversa:
    chave = str(chat["id"])
    c = Conversa.objects.filter(empresa=conta.empresa, canal=Canal.TELEGRAM, caixa=conta.externo_id, chave=chave).first()
    nome = " ".join(x for x in (de.get("first_name"), de.get("last_name")) if x).strip()
    usuario = de.get("username") or ""
    if c is None:
        try:
            with transaction.atomic():
                c = Conversa.objects.create(empresa=conta.empresa, canal=Canal.TELEGRAM, caixa=conta.externo_id,
                                            chave=chave, assunto="Telegram", nome=(nome or f"@{usuario}")[:200],
                                            email=f"@{usuario}"[:160] if usuario else "")
        except IntegrityError:
            return Conversa.objects.get(empresa=conta.empresa, canal=Canal.TELEGRAM, caixa=conta.externo_id,
                                        chave=chave)
        if conta.criar_leads:
            from conversas import social

            c.contato, c.pessoa = social.novo_lead(conta.empresa, Canal.TELEGRAM, nome, usuario)
            c.save(update_fields=["contato", "pessoa"])
            social.ligar_na_linha_do_tempo(c)
    return c


def receber(conta, update: dict) -> bool:
    from conversas import social

    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    if chat.get("type") != "private" or not conta.mensagens:
        return False
    de = msg.get("from") or {}
    c = _conversa(conta, chat, de)
    texto = msg.get("text") or msg.get("caption") or ""
    arquivos = []
    if msg.get("photo"):
        foto = max(msg["photo"], key=lambda p: p.get("file_size") or 0)
        arquivos.append({"file_id": foto["file_id"], "nome": "", "mime": "image/jpeg", "tamanho": foto.get("file_size")})
    for tipo, mime in (("document", ""), ("video", "video/mp4"), ("voice", "audio/ogg"), ("audio", "audio/mpeg"),
                       ("video_note", "video/mp4")):
        if msg.get(tipo):
            a = msg[tipo]
            arquivos.append({"file_id": a["file_id"], "nome": a.get("file_name", ""), "mime": a.get("mime_type") or mime,
                             "tamanho": a.get("file_size")})
    extras = []
    if msg.get("sticker"):
        extras.append(f"(figurinha {msg['sticker'].get('emoji', '')})".strip())
    if msg.get("location"):
        extras.append("(localização)")
    if msg.get("contact"):
        ct = msg["contact"]
        extras.append(f"(contato: {ct.get('first_name', '')} {ct.get('phone_number', '')})".strip())
    texto = "\n".join(t for t in [texto, *extras] if t)
    data = datetime.fromtimestamp(int(msg.get("date") or 0), tz=UTC) if msg.get("date") else timezone.now()
    m = social._guardar(c, direcao=Direcao.ENTRADA, origem=Origem.RECEBIDA, de=c.nome, texto=texto, data=data,
                        chave=f"tg:{conta.externo_id}:{chat['id']}:{msg.get('message_id')}")
    if m is None:
        return False
    if arquivos:
        from fila.tarefas import enfileirar

        Mensagem.objects.filter(pk=m.pk).update(anexos=True, anexos_obs="baixando")
        enfileirar("conversas.baixar_midia_telegram", empresa=conta.empresa, chave=f"tgmidia:{m.id}",
                   mensagem_id=m.id, conta_id=conta.id, arquivos=arquivos)
    return True


def baixar(conta, m: Mensagem, arquivos: list) -> int:
    from conversas import correio, provedores

    tk = provedores.token(conta)
    salvos, grandes = [], 0
    for i, a in enumerate(arquivos[:10]):
        if (a.get("tamanho") or 0) > ARQUIVO_MAX:
            grandes += 1
            continue
        info = chamar(tk, "getFile", {"file_id": a["file_id"]})
        caminho = (info or {}).get("file_path", "")
        if not caminho:
            continue
        bruto = http("GET", f"{API}/file/bot{tk}/{caminho}", timeout=120).bruto
        ext = caminho.rsplit(".", 1)[-1][:6] if "." in caminho else "bin"
        nome = a.get("nome") or f"arquivo-{timezone.localtime(m.data):%Y%m%d-%H%M%S}{'-' + str(i + 1) if i else ''}.{ext}"
        salvos.append({"nome": nome[:120], "mime": a.get("mime") or "application/octet-stream", "conteudo": bruto})
    if salvos:
        correio.guardar_arquivos(m, salvos)
    Mensagem.objects.filter(pk=m.pk).update(anexos_obs="Arquivo maior que 20 MB: veja no app do Telegram"
                                            if grandes else "")
    return len(salvos)


def enviar(request, c: Conversa, texto: str, anexos: list | None = None) -> Mensagem:
    from conversas import correio, provedores, social
    from conversas.models import ContaRede
    from nucleo.limite import permitir

    texto = (texto or "").strip()[:TEXTO_MAX]
    anexos = anexos or []
    if not texto and not anexos:
        raise social.ErroEnvio("Escreva a mensagem.")
    conta = ContaRede.objects.filter(empresa=request.empresa, rede="telegram", externo_id=c.caixa).first()
    if conta is None:
        raise social.ErroEnvio("O bot dessa conversa não está mais ligado ao CRM.")
    if not permitir(f"telegram:{request.usuario.pk}", social.LIMITE_DIA_USUARIO, 86400):
        raise social.ErroEnvio("Limite diário de mensagens atingido.")
    m = social._guardar(c, direcao=Direcao.SAIDA, origem=Origem.CRM, de=request.usuario.nome, texto=texto,
                        data=timezone.now(), chave=f"tg:crm:{secrets.token_hex(8)}", autor=request.usuario,
                        situacao="", arquivos=anexos)
    enviados = 0
    try:
        tk = provedores.token(conta)
        if texto:
            chamar(tk, "sendMessage", {"chat_id": c.chave, "text": texto})
            enviados += 1
        for a in m.arquivos.all() if anexos else []:
            metodo, campo = ("sendPhoto", "photo") if a.mime in ("image/jpeg", "image/png") else ("sendDocument", "document")
            chamar(tk, metodo, {"chat_id": c.chave}, [(campo, a.nome, a.mime, (correio.pasta_arquivos() / a.arquivo).read_bytes())],
                   timeout=120)
            enviados += 1
    except ErroRede as e:
        if not enviados:
            correio.apagar_mensagem(m)
            raise social.ErroEnvio(f"Não enviou: {e}") from e
        Mensagem.objects.filter(pk=m.pk).update(anexos_obs=f"Parte não foi enviada: {e}"[:200])
    Mensagem.objects.filter(pk=m.pk).update(situacao="enviada")
    Conversa.objects.filter(pk=c.pk).update(nao_lida=False, responsavel=c.responsavel or request.usuario)
    registrar_atividade(request.empresa, titulo=f"Telegram: mensagem para {c.nome}", texto=texto[:600], tipo="telegram",
                        modulo="conversas", link=f"/admin/conversas?c={c.id}", autor=request.usuario,
                        contato_id=c.contato_id, pessoa_id=c.pessoa_id)
    return m
