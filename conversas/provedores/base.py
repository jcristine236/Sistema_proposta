"""Base dos provedores de redes sociais: HTTP, credenciais no cofre (com renovação) e o contrato de cada rede.

Cada rede implementa só o que a API dela permite (veja `recursos` e `acoes_comentario`):
- publicar: posts agendados do Marketing;
- comentarios: comentários (ou avaliações) em Conversas → Comentários, buscados a cada 15 minutos;
- mensagens: conversas na Caixa de entrada (hoje só o Telegram, além da Meta e do WhatsApp).
"""

import base64
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field

from django.utils import timezone


class ErroRede(Exception):
    def __init__(self, mensagem: str, status: int = 0, temporario: bool = False, permissao: bool = False):
        super().__init__(mensagem)
        self.status, self.temporario, self.permissao = status, temporario, permissao


@dataclass
class Resposta:
    status: int
    dados: dict
    headers: dict
    bruto: bytes = b""


def _abrir(req: urllib.request.Request, timeout: int):
    """(status, headers, bytes). Separado para os testes substituírem."""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (URLs fixas das APIs)
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b""


def _mensagem_de_erro(dados) -> str:
    if not isinstance(dados, dict):
        return ""
    erro = dados.get("error")
    if isinstance(erro, dict):
        return str(erro.get("message") or erro.get("error_user_msg") or erro.get("code") or "")
    if isinstance(erro, str):
        return str(dados.get("error_description") or erro)
    if dados.get("errors"):
        e = dados["errors"][0]
        return str(e.get("message") or e.get("detail") or e) if isinstance(e, dict) else str(e)
    return str(dados.get("message") or dados.get("description") or dados.get("detail") or "")


def http(metodo: str, url: str, *, token: str = "", corpo=None, form: dict | None = None, bruto: bytes | None = None,
         tipo: str = "", headers: dict | None = None, params: dict | None = None, basic: tuple | None = None,
         timeout: int = 30) -> Resposta:
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    h = {"Accept": "application/json", **(headers or {})}
    dados_envio = None
    if corpo is not None:
        dados_envio, h["Content-Type"] = json.dumps(corpo).encode(), "application/json"
    elif form is not None:
        dados_envio, h["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    elif bruto is not None:
        dados_envio = bruto
        if tipo:
            h["Content-Type"] = tipo
    if token:
        h["Authorization"] = f"Bearer {token}"
    if basic:
        h["Authorization"] = "Basic " + base64.b64encode(f"{basic[0]}:{basic[1]}".encode()).decode()
    req = urllib.request.Request(url, data=dados_envio, method=metodo, headers=h)
    try:
        status, cab, conteudo = _abrir(req, timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ErroRede(f"sem resposta da rede ({e.__class__.__name__})", temporario=True) from e
    try:
        dados = json.loads(conteudo) if conteudo and conteudo.strip()[:1] in (b"{", b"[") else {}
    except ValueError:
        dados = {}
    if isinstance(dados, list):
        dados = {"lista": dados}
    if status >= 400:
        msg = _mensagem_de_erro(dados) or f"erro {status}"
        raise ErroRede(msg[:300], status, temporario=status == 429 or status >= 500, permissao=status in (401, 403))
    return Resposta(status, dados, cab, conteudo)


def multipart(campos: dict, arquivos: list[tuple]) -> tuple[bytes, str]:
    """arquivos: [(campo, nome, mime, bytes)]"""
    limite = uuid.uuid4().hex
    partes = []
    for k, v in campos.items():
        partes.append(f'--{limite}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for campo, nome, mime, conteudo in arquivos:
        partes.append(f'--{limite}\r\nContent-Disposition: form-data; name="{campo}"; filename="{nome}"\r\n'
                      f'Content-Type: {mime}\r\n\r\n'.encode() + conteudo + b"\r\n")
    partes.append(f"--{limite}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={limite}"


def pkce() -> tuple[str, str]:
    verificador = secrets.token_urlsafe(48)
    desafio = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).rstrip(b"=").decode()
    return verificador, desafio


def credencial_de_token(r: dict) -> dict:
    """Resposta OAuth → o que guardamos no cofre."""
    cred = {"access": r.get("access_token", ""), "refresh": r.get("refresh_token", "")}
    if r.get("expires_in"):
        cred["expira"] = int(time.time()) + int(r["expires_in"])
    return cred


@dataclass
class Contexto:
    """O que o provedor recebe para publicar um post num destino."""

    conta: object
    token: str
    texto: str
    midias: list  # PostMidia
    etapa: dict
    link_midia: object  # função(PostMidia) -> URL pública assinada
    ler: object  # função(PostMidia) -> bytes
    extra: dict = field(default_factory=dict)

    @property
    def imagens(self):
        return [m for m in self.midias if not m.video]

    @property
    def videos(self):
        return [m for m in self.midias if m.video]


class Provedor:
    chave = ""
    nome = ""
    descricao = ""
    recursos: frozenset = frozenset()
    acoes_comentario: frozenset = frozenset()
    oauth = True
    antecedencia = 300  # renova o acesso quando faltar isso (segundos) para vencer
    rotulo_conta = "conta"  # "página", "canal", "pasta"...

    # --- login
    def configurado(self) -> bool:
        return False

    def url_login(self, retorno: str, estado: str, desafio: str) -> str:
        raise NotImplementedError

    def trocar_codigo(self, codigo: str, retorno: str, verificador: str) -> dict:
        raise NotImplementedError

    def renovar(self, cred: dict) -> dict:
        raise ErroRede("o acesso venceu: conecte de novo", permissao=True)

    def contas(self, cred: dict) -> list[dict]:
        """[{externo_id, nome, usuario, extra}]"""
        raise NotImplementedError

    # --- publicar
    def limites(self, texto: str, midias: list) -> list[str]:
        return []

    def publicar(self, ctx: Contexto) -> dict:
        """{"id", "link"} quando publicou, ou {"esperar": etapa} enquanto a rede processa."""
        raise NotImplementedError

    # --- comentários
    def comentarios(self, conta, token: str) -> list[dict]:
        return []

    def responder(self, conta, token: str, comentario, texto: str) -> str:
        raise ErroRede("esta rede não deixa responder por aqui")

    def ocultar(self, conta, token: str, comentario, oculto: bool) -> None:
        raise ErroRede("esta rede não deixa ocultar comentários")

    def excluir(self, conta, token: str, comentario) -> None:
        raise ErroRede("esta rede não deixa excluir comentários")

    def desligar(self, conta, cred: dict) -> None:
        pass


def primeira_linha(texto: str, limite: int) -> str:
    for linha in (texto or "").splitlines():
        if linha.strip():
            return linha.strip()[:limite]
    return ""


def agora_iso() -> str:
    return timezone.now().isoformat()
