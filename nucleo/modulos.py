"""Registro de módulos da plataforma.

Cada app de módulo tem um arquivo `modulo.py` com `MODULO = Modulo(...)`. O registro é feito
no `ready()` do app (ver `registrar_de`). A plataforma monta menu, permissões e perfis lendo
os módulos registrados, e esconde o que a empresa ativa não contratou (`Empresa.modulos`).

Regras (docs/03-escopo.md, seção 2):
- um módulo nunca importa models de outro módulo (só de `nucleo`);
- integração entre módulos é feita por eventos (`nucleo.eventos`);
- desligar um módulo esconde menu e permissões dele, sem apagar dados.
"""

from dataclasses import dataclass, field
from importlib import import_module


@dataclass
class ItemMenu:
    href: str
    rotulo: str
    icone: str  # path(s) SVG em viewBox 0 0 24 24
    permissao: str | None = None  # chave de permissão; "super" = só superadmin; None = todos
    acao: str = "ver"
    # Onde aparece no menu: departamento (ver DEPARTAMENTOS) e seção dentro dele
    departamento: str = "config"
    secao: str = "acoes"
    ordem: int = 100
    ativo_prefixo: str | None = None  # prefixo de caminho que marca o item (padrão: href)
    ativo_exato: bool = False
    favorito_padrao: bool = False  # entra nos Favoritos de quem ainda não escolheu os seus


@dataclass
class Departamento:
    chave: str
    rotulo: str
    icone: str
    # Itens que ainda não existem, mostrados como "em breve"
    em_breve: list[str] = field(default_factory=list)


# Os grandes temas do menu, nesta ordem. Os módulos penduram os itens deles aqui.
DEPARTAMENTOS = [
    Departamento("favoritos", "Favoritos", '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"></path>'),
    Departamento("leads", "Leads", '<path d="M3 4h18l-7 8v6l-4 2v-8z"></path>'),
    Departamento("comercial", "Comercial", '<path d="M3 17l6-6 4 4 8-8"></path><path d="M15 7h6v6"></path>'),
    Departamento("conversas", "Conversas", '<path d="M21 12a8 8 0 01-11.6 7.1L4 20l1-4.4A8 8 0 1121 12z"></path>',
                 em_breve=[]),
    Departamento("propostas", "Propostas", '<path d="M7 3h7l5 5v13H7z"></path><path d="M14 3v5h5M10 13h6M10 17h6"></path>'),
    Departamento("marketing", "Marketing", '<path d="M3 11v2a1 1 0 001 1h3l5 4V6L7 10H4a1 1 0 00-1 1z"></path><path d="M16 8.5a5 5 0 010 7M19 6a8.5 8.5 0 010 12"></path>',
                 em_breve=[]),
    Departamento("automacoes", "Automações", '<path d="M13 2L4 14h7l-1 8 9-12h-7z"></path>'),
    Departamento("config", "Configurações", '<circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"></path>'),
]
# Seções padrão dentro de cada departamento (Configurações usa as suas próprias)
SECOES = {"cadastro": "Cadastro", "acoes": "Ações", "relatorios": "Relatórios"}


@dataclass
class Passo:
    """Um item do assistente de primeiros passos (painel/views/passos.py).

    `feito(empresa, usuario) -> bool` diz se já está pronto olhando os dados; sem ele, quem faz marca "Já fiz".
    `pessoal=True`: cada usuário faz o seu (caixa de e-mail, calendário, assinatura).
    `href` pode ser uma função `(empresa) -> str`.
    """

    chave: str
    titulo: str
    porque: str
    href: object
    botao: str = "Fazer agora"
    permissao: str | None = None  # None = todos que usam o módulo
    acao: str = "ver"
    feito: object = None
    pessoal: bool = False
    ordem: int = 100


@dataclass
class Permissao:
    nome: str
    acoes: list[str]
    # True: a tela de usuários pergunta "quais registros vê" (próprios, da equipe ou todos)
    escopo: bool = False


@dataclass
class Modulo:
    chave: str
    nome: str
    descricao: str = ""
    # False = parte da plataforma (sempre ligado). True = a empresa precisa ter contratado.
    contratavel: bool = True
    ordem: int = 100
    permissoes: dict[str, Permissao] = field(default_factory=dict)
    menu: list[ItemMenu] = field(default_factory=list)
    # Permissões de cada perfil pronto: {"vendedor": {"chave": ["ver", "criar"]}, ...}.
    # "*" = todas as ações. Perfis sem entrada não recebem nada deste módulo.
    perfis: dict[str, dict[str, list[str] | str]] = field(default_factory=dict)
    # Escopo padrão de cada perfil para as permissões com escopo: {"vendedor": "proprios"}
    escopo_perfis: dict[str, str] = field(default_factory=dict)
    # Itens do assistente de primeiros passos deste módulo
    passos: list[Passo] = field(default_factory=list)


REGISTRO: dict[str, Modulo] = {}


def registrar(modulo: Modulo) -> None:
    """Registra o módulo e publica as permissões dele em nucleo.permissoes."""
    from nucleo import permissoes

    REGISTRO[modulo.chave] = modulo
    for chave, p in modulo.permissoes.items():
        permissoes.registrar_permissao(chave, p, modulo)
    permissoes.aplicar_perfis(modulo)


def registrar_de(app_name: str) -> None:
    """Chamado no AppConfig.ready() do app: importa `<app>.modulo` e registra MODULO."""
    registrar(import_module(f"{app_name}.modulo").MODULO)


def contrataveis() -> list[Modulo]:
    return sorted((m for m in REGISTRO.values() if m.contratavel), key=lambda m: m.ordem)


def ligado(empresa, chave: str) -> bool:
    """O módulo está disponível para a empresa? Módulos da plataforma estão sempre."""
    m = REGISTRO.get(chave)
    if m is None:
        return False
    if not m.contratavel:
        return True
    return empresa is not None and chave in (empresa.modulos or [])


def modulo_da_permissao(chave_permissao: str) -> Modulo | None:
    for m in REGISTRO.values():
        if chave_permissao in m.permissoes:
            return m
    return None


def permissao_ligada(empresa, chave_permissao: str) -> bool:
    m = modulo_da_permissao(chave_permissao)
    return m is not None and ligado(empresa, m.chave)


def itens_menu() -> list[tuple[Modulo, ItemMenu]]:
    itens = [(m, i) for m in REGISTRO.values() for i in m.menu]
    return sorted(itens, key=lambda x: (x[1].ordem, x[0].ordem))
