"""Microsoft 365 pela API Microsoft Graph (acesso de aplicativo, sem senha de usuário).

Configuração (uma vez por empresa, no Entra ID/Azure da empresa):
  1. Registrar um aplicativo; criar um segredo (client secret).
  2. Permissões de APLICATIVO no Microsoft Graph: Mail.Send e Mail.ReadWrite; dar consentimento do administrador.
  3. Recomendado: limitar o aplicativo às caixas dos vendedores (RBAC for Applications / Application Access
     Policy no Exchange), para ele não alcançar as outras caixas da empresa.
Os dados (tenant, client_id, client_secret) ficam no cofre, provedor "microsoft365".

Os ids pedidos são IMUTÁVEIS (não mudam quando o rascunho vai para Itens Enviados), o que permite
responder depois na mesma conversa.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from django.core.cache import cache

from integracoes import cofre

PROVEDOR = "microsoft365"
GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"


class ErroMicrosoft(Exception):
    def __init__(self, mensagem: str, status: int = 0, temporario: bool = False):
        super().__init__(mensagem)
        self.status, self.temporario = status, temporario


class NaoConfigurado(ErroMicrosoft):
    pass


def configurado(empresa) -> bool:
    d = cofre.ler(empresa, PROVEDOR) or {}
    return bool(d.get("tenant") and d.get("client_id") and d.get("client_secret"))


def _http(metodo: str, url: str, corpo=None, cabecalhos=None, formulario=False):
    dados = None
    cab = dict(cabecalhos or {})
    if corpo is not None:
        if formulario:
            dados = urllib.parse.urlencode(corpo).encode()
            cab["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            dados = json.dumps(corpo).encode()
            cab["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=dados, method=metodo, headers=cab)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (hosts fixos da Microsoft)
            texto = r.read().decode("utf-8", "replace")
            return json.loads(texto) if texto.strip() else {}
    except urllib.error.HTTPError as e:
        texto = e.read().decode("utf-8", "replace")[:2000]
        try:
            erro = json.loads(texto)
            msg = (erro.get("error") or {}).get("message") if isinstance(erro.get("error"), dict) else \
                erro.get("error_description") or erro.get("error")
        except ValueError:
            msg = texto
        raise ErroMicrosoft(f"Microsoft {e.code}: {msg or 'erro'}"[:500], status=e.code,
                            temporario=e.code in (429, 500, 502, 503, 504)) from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ErroMicrosoft(f"Sem conexão com a Microsoft: {e}"[:300], temporario=True) from e


def token(empresa) -> str:
    chave = f"ms365-token:{empresa.pk}"
    guardado = cache.get(chave)
    if guardado:
        return guardado
    d = cofre.ler(empresa, PROVEDOR) or {}
    if not (d.get("tenant") and d.get("client_id") and d.get("client_secret")):
        raise NaoConfigurado("Microsoft 365 não configurado na empresa.")
    r = _http("POST", f"{LOGIN}/{urllib.parse.quote(d['tenant'])}/oauth2/v2.0/token", {
        "client_id": d["client_id"], "client_secret": d["client_secret"],
        "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"}, formulario=True)
    tk = r.get("access_token")
    if not tk:
        raise ErroMicrosoft("A Microsoft não devolveu o token de acesso.")
    cache.set(chave, tk, max(int(r.get("expires_in") or 3600) - 300, 60))
    return tk


def chamar(empresa, metodo: str, caminho: str, corpo=None, params: dict | None = None):
    url = caminho if caminho.startswith("https://") else f"{GRAPH}{caminho}"
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    cab = {"Authorization": f"Bearer {token(empresa)}", "Prefer": 'IdType="ImmutableId"'}
    try:
        return _http(metodo, url, corpo, cab)
    except ErroMicrosoft as e:
        if e.status == 401:  # token vencido antes da hora: pega outro uma vez
            cache.delete(f"ms365-token:{empresa.pk}")
            cab["Authorization"] = f"Bearer {token(empresa)}"
            return _http(metodo, url, corpo, cab)
        raise


def _caixa(email: str) -> str:
    return f"/users/{urllib.parse.quote(email)}"


def _mensagem(assunto: str, html: str, para: str, nome_para: str = "") -> dict:
    return {"subject": assunto, "body": {"contentType": "HTML", "content": html},
            "toRecipients": [{"emailAddress": {"address": para, "name": nome_para or para}}]}


def enviar(empresa, caixa: str, assunto: str, html: str, para: str, nome_para: str = "",
           responder_a: str | None = None) -> dict:
    """Envia da caixa `caixa` (fica em Itens Enviados dela). Com `responder_a` (id imutável de uma mensagem
    enviada antes), sai como resposta na mesma conversa. Devolve {id, internetMessageId, conversationId}."""
    base = _caixa(caixa)
    if responder_a:
        try:
            rascunho = chamar(empresa, "POST", f"{base}/messages/{urllib.parse.quote(responder_a)}/createReply")
        except ErroMicrosoft as e:
            if e.status != 404:
                raise
            rascunho = None  # a mensagem anterior foi apagada: manda como conversa nova
        if rascunho:
            anterior = (rascunho.get("body") or {}).get("content") or ""
            chamar(empresa, "PATCH", f"{base}/messages/{urllib.parse.quote(rascunho['id'])}", {
                "body": {"contentType": "HTML", "content": _juntar(html, anterior)},
                "toRecipients": [{"emailAddress": {"address": para, "name": nome_para or para}}]})
            chamar(empresa, "POST", f"{base}/messages/{urllib.parse.quote(rascunho['id'])}/send")
            return {k: rascunho.get(k, "") for k in ("id", "internetMessageId", "conversationId")}
    rascunho = chamar(empresa, "POST", f"{base}/messages", _mensagem(assunto, html, para, nome_para))
    chamar(empresa, "POST", f"{base}/messages/{urllib.parse.quote(rascunho['id'])}/send")
    return {k: rascunho.get(k, "") for k in ("id", "internetMessageId", "conversationId")}


def _juntar(novo: str, anterior: str) -> str:
    """Põe o texto novo acima do histórico citado que o Outlook monta na resposta."""
    if "<body" in anterior.lower():
        i = anterior.lower().index("<body")
        j = anterior.index(">", i) + 1
        return anterior[:j] + novo + anterior[j:]
    return novo + anterior


CAMPOS_LEITURA = ("id,conversationId,internetMessageId,from,toRecipients,ccRecipients,subject,receivedDateTime,"
                  "sentDateTime,hasAttachments,bodyPreview,body,internetMessageHeaders")


def recebidas(empresa, caixa: str, desde: str, limite: int = 200) -> list[dict]:
    """Mensagens da Caixa de Entrada recebidas desde `desde` (ISO 8601, UTC)."""
    return mensagens(empresa, caixa, "inbox", desde, limite)


def enviadas(empresa, caixa: str, desde: str, limite: int = 200) -> list[dict]:
    """Mensagens de Itens Enviados desde `desde` (ISO 8601, UTC): o que o vendedor mandou pelo Outlook."""
    return mensagens(empresa, caixa, "sentitems", desde, limite, campo="sentDateTime")


def mensagens(empresa, caixa: str, pasta: str, desde: str, limite: int = 200, campo: str = "receivedDateTime") -> list[dict]:
    url = f"{_caixa(caixa)}/mailFolders/{pasta}/messages"
    params = {"$filter": f"{campo} ge {desde}", "$orderby": f"{campo} asc", "$top": "50",
              "$select": CAMPOS_LEITURA}
    saida, paginas = [], 0
    r = chamar(empresa, "GET", url, params=params)
    while True:
        saida.extend(r.get("value") or [])
        proximo = r.get("@odata.nextLink")
        paginas += 1
        if not proximo or len(saida) >= limite or paginas >= 10:
            break
        if not proximo.startswith(GRAPH):
            break
        r = chamar(empresa, "GET", proximo)
    return saida[:limite]


def testar(empresa, caixa: str) -> str:
    """Confere credenciais e acesso à caixa (lê a Caixa de Entrada: basta Mail.ReadWrite; consultar o
    usuário em si exigiria User.Read.All, que o aplicativo não precisa ter). Devolve o nome da pasta."""
    r = chamar(empresa, "GET", f"{_caixa(caixa)}/mailFolders/inbox", params={"$select": "displayName,totalItemCount"})
    return r.get("displayName") or "Caixa de Entrada"


def papeis(tk: str) -> list[str]:
    """Permissões de aplicativo concedidas, lidas do próprio token (claim "roles")."""
    import base64

    try:
        meio = tk.split(".")[1]
        dados = json.loads(base64.urlsafe_b64decode(meio + "=" * (-len(meio) % 4)))
        return sorted(dados.get("roles") or [])
    except (IndexError, ValueError):
        return []


ERROS_LOGIN = {
    "AADSTS7000215": "O segredo está errado. Copie o campo **Valor** do segredo (não o \"ID do segredo\").",
    "AADSTS7000222": "O segredo venceu. Crie um novo em Certificados e segredos e informe aqui.",
    "AADSTS700016": "O ID do aplicativo não existe neste locatário. Confira o \"ID do aplicativo (cliente)\".",
    "AADSTS90002": "Locatário não encontrado. Confira o \"ID do diretório (locatário)\".",
    "AADSTS900023": "O ID do locatário está em formato inválido.",
    "AADSTS90014": "Faltou um dado (locatário, aplicativo ou segredo).",
    "AADSTS7000112": "O aplicativo está desativado no Entra ID.",
    "AADSTS50034": "Locatário ou conta não encontrado.",
}


def explicar(e: ErroMicrosoft) -> str:
    texto = str(e)
    for codigo, explicacao in ERROS_LOGIN.items():
        if codigo in texto:
            return f"{explicacao} ({codigo})"
    if "ErrorAccessDenied" in texto or "Access is denied" in texto or e.status == 403:
        return ("Acesso negado à caixa: falta a permissão Mail.ReadWrite/Mail.Send com consentimento do "
                "administrador, ou a política de acesso do aplicativo não inclui esta caixa.")
    if "MailboxNotEnabledForRESTAPI" in texto or "MailboxNotFound" in texto:
        return "Este usuário não tem caixa no Exchange Online (licença sem e-mail, ou a caixa ainda é local)."
    if e.status == 404 or "ResourceNotFound" in texto or "ErrorInvalidUser" in texto:
        return "Usuário não encontrado no Microsoft 365. O e-mail dele no sistema é o mesmo do Microsoft 365?"
    if e.temporario:
        return f"A Microsoft não respondeu agora ({texto[:120]}). Tente de novo em alguns minutos."
    return texto[:300]
