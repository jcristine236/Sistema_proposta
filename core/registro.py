"""Pontos de extensão do portal.

Cada módulo (app Django) se registra aqui no seu AppConfig.ready(), sem que o núcleo precise
conhecê-lo:

- menu:      itens da barra lateral, agrupados em seções
- busca:     resultados da busca global do topo
- abas:      abas do painel do cliente
- inicio:    blocos da tela inicial
- avisos:    fontes de itens para o e-mail diário de vencimentos
"""
from dataclasses import dataclass, field
from typing import Callable

# ---------------------------------------------------------------- menu


@dataclass
class ItemMenu:
    rotulo: str
    url: str                       # nome da URL com namespace, ex.: "licencas:lista"
    icone: str
    ativo_em: tuple = ()           # view_names que deixam o item marcado
    perm: str | None = None        # permissão necessária para ver o item
    contador: Callable | None = None  # f(request) -> int | None (bolinha vermelha)
    ordem: int = 0


@dataclass
class SecaoMenu:
    chave: str
    rotulo: str
    ordem: int
    itens: list = field(default_factory=list)


_secoes: dict[str, SecaoMenu] = {}


def secao_menu(chave: str, rotulo: str, ordem: int):
    if chave not in _secoes:
        _secoes[chave] = SecaoMenu(chave, rotulo, ordem)
    return _secoes[chave]


def item_menu(secao: str, item: ItemMenu):
    s = _secoes[secao]
    if not any(i.url == item.url for i in s.itens):
        s.itens.append(item)


def menu() -> list[SecaoMenu]:
    out = sorted(_secoes.values(), key=lambda s: s.ordem)
    for s in out:
        s.itens.sort(key=lambda i: i.ordem)
    return out


# ---------------------------------------------------------------- busca global


@dataclass
class Resultado:
    grupo: str
    titulo: str
    url: str
    subtitulo: str = ""
    icone: str = "bi-search"


_buscas: list[tuple[str | None, Callable]] = []


def busca(perm: str | None = None):
    """Decorador: registra f(q) -> list[Resultado]."""
    def deco(f):
        _buscas.append((perm, f))
        return f
    return deco


def buscar(q: str, user) -> list[Resultado]:
    out = []
    for perm, f in _buscas:
        if perm is None or user.has_perm(perm):
            out.extend(f(q))
    return out


# ---------------------------------------------------------------- abas do painel do cliente


@dataclass
class AbaCliente:
    chave: str
    rotulo: str
    icone: str
    ordem: int
    template: str
    contexto: Callable                       # f(request, cliente) -> dict
    contador: Callable | None = None         # f(cliente) -> int | None
    resumo: Callable | None = None           # f(cliente) -> list[dict] (cartões da aba Resumo)
    perm: str | None = None


_abas: dict[str, AbaCliente] = {}


def aba_cliente(aba: AbaCliente):
    _abas[aba.chave] = aba


def abas_cliente(user) -> list[AbaCliente]:
    return sorted((a for a in _abas.values() if a.perm is None or user.has_perm(a.perm)), key=lambda a: a.ordem)


# ---------------------------------------------------------------- blocos da tela inicial


@dataclass
class BlocoInicio:
    chave: str
    ordem: int
    template: str
    contexto: Callable                       # f(request) -> dict
    perm: str | None = None


_blocos: dict[str, BlocoInicio] = {}


def bloco_inicio(bloco: BlocoInicio):
    _blocos[bloco.chave] = bloco


def blocos_inicio(user) -> list[BlocoInicio]:
    return sorted((b for b in _blocos.values() if b.perm is None or user.has_perm(b.perm)), key=lambda b: b.ordem)


# ---------------------------------------------------------------- fontes de aviso por e-mail


@dataclass
class ItemAviso:
    origem: str          # "Vencimento", "Licença"…
    cliente: str
    titulo: str
    detalhe: str
    vencimento: object   # date
    dias: int
    url: str
    obj: object = None   # objeto de origem (para registrar o envio)
    marco: str = ""


@dataclass
class FonteAviso:
    chave: str
    pendentes: Callable      # f(ref: date, marcos: list[int]) -> list[ItemAviso]
    registrar: Callable      # f(itens: list[ItemAviso]) -> None  (marca como enviados)


_fontes: dict[str, FonteAviso] = {}


def fonte_aviso(fonte: FonteAviso):
    _fontes[fonte.chave] = fonte


def fontes_aviso() -> list[FonteAviso]:
    return list(_fontes.values())


# ---------------------------------------------------------------- indicadores na lista de clientes

_indicadores: list[Callable] = []


def indicador_cliente(f):
    """Decorador: registra f(ids, ref) -> {cliente_id: {"itens": n, "vencidas": n, "proximas": n, "proximo": date}}."""
    _indicadores.append(f)
    return f


def indicadores_clientes(ids, ref) -> dict:
    out = {i: {"itens": 0, "vencidas": 0, "proximas": 0, "sem_data": 0, "proximo": None} for i in ids}
    for f in _indicadores:
        for cid, d in f(ids, ref).items():
            o = out.setdefault(cid, {"itens": 0, "vencidas": 0, "proximas": 0, "sem_data": 0, "proximo": None})
            for k in ("itens", "vencidas", "proximas", "sem_data"):
                o[k] += d.get(k, 0)
            p = d.get("proximo")
            if p and (o["proximo"] is None or p < o["proximo"]):
                o["proximo"] = p
    return out
