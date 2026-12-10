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
    grupo: str | None = None
    ordem: int = 100
    ativo_prefixo: str | None = None  # prefixo de caminho que marca o item (padrão: href)
    ativo_exato: bool = False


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
