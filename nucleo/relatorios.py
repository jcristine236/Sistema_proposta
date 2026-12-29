"""Relatórios por setor: cada módulo registra os seus e a plataforma monta as telas e as exportações.

Cada relatório devolve um `Resultado`: os números de resumo (o relatório "resumido", que aparece na
lista do setor) e a tabela completa (o relatório "completo", com filtros e exportação para Excel/CSV).

    @relatorio("comercial", "vendas", "Vendas ganhas", "Cada negócio ganho no período...", permissao=("negocios", "ver"))
    def vendas(ctx):   # ctx: Contexto (empresa, usuário, período, filtros escolhidos)
        return Resultado(colunas=[...], linhas=[...], resumo=[...])

Regras: o módulo só lê os próprios models; os dados de outro módulo vêm por `nucleo.eventos.consultar`.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Callable

from django.utils import timezone

from nucleo.formato import brl

# Tipos de coluna: definem o formato na tela e o tipo da célula no Excel
TIPOS = ("texto", "inteiro", "numero", "dinheiro", "pct", "data", "datahora", "dias", "horas", "link")


@dataclass
class Coluna:
    chave: str
    titulo: str
    tipo: str = "texto"
    total: bool = False  # soma na linha de totais (inteiro, numero, dinheiro)


@dataclass
class Filtro:
    chave: str
    rotulo: str
    opcoes: Callable  # (empresa) -> [(valor, rótulo)]


@dataclass
class Resultado:
    colunas: list[Coluna]
    linhas: list[dict]
    resumo: list[tuple[str, str]] = field(default_factory=list)  # (rótulo, valor já formatado)
    nota: str = ""


@dataclass
class Relatorio:
    depto: str
    chave: str
    titulo: str
    descricao: str
    gerar: Callable
    permissao: tuple[str, str] = ("", "ver")
    modulo: str = ""
    filtros: list[Filtro] = field(default_factory=list)
    por_responsavel: bool = True  # mostra o filtro "Responsável"
    ordem: int = 100


REGISTRO: dict[str, list[Relatorio]] = {}

DEPTOS = {"leads": "Leads", "comercial": "Comercial", "conversas": "Conversas", "propostas": "Propostas",
          "marketing": "Marketing"}


def relatorio(depto, chave, titulo, descricao, permissao, modulo, filtros=None, por_responsavel=True, ordem=100):
    def registrar(funcao):
        r = Relatorio(depto, chave, titulo, descricao, funcao, permissao, modulo, filtros or [], por_responsavel, ordem)
        lista = REGISTRO.setdefault(depto, [])
        lista[:] = [x for x in lista if x.chave != chave] + [r]
        lista.sort(key=lambda x: (x.ordem, x.titulo))
        return funcao
    return registrar


def do_setor(depto, empresa, usuario) -> list[Relatorio]:
    from nucleo.modulos import ligado
    from nucleo.permissoes import pode

    return [r for r in REGISTRO.get(depto, []) if ligado(empresa, r.modulo) and pode(usuario, *r.permissao)]


# ---- Período e contexto ------------------------------------------------------------

PERIODOS = {"7": "Últimos 7 dias", "30": "Últimos 30 dias", "90": "Últimos 90 dias", "365": "Últimos 12 meses",
            "mes": "Este mês", "mes_passado": "Mês passado", "ano": "Este ano", "tudo": "Desde o início",
            "datas": "Escolher datas"}


@dataclass
class Contexto:
    empresa: object
    usuario: object
    request: object
    inicio: datetime
    fim: datetime
    periodo: str
    responsavel: str = ""  # id do usuário escolhido no filtro ("" = todos que ele pode ver)
    valores: dict = field(default_factory=dict)  # filtros próprios do relatório

    def no_periodo(self, campo: str) -> dict:
        return {f"{campo}__gte": self.inicio, f"{campo}__lt": self.fim}


def _dia(d: date) -> datetime:
    return timezone.make_aware(datetime.combine(d, time.min))


def ler_periodo(get) -> tuple[str, datetime, datetime, str, str]:
    """(chave, início, fim, de, até) a partir de ?periodo=...&de=AAAA-MM-DD&ate=AAAA-MM-DD."""
    hoje = timezone.localdate()
    chave = get.get("periodo") if get.get("periodo") in PERIODOS else "30"
    fim = _dia(hoje + timedelta(days=1))
    if chave.isdigit():
        inicio = _dia(hoje - timedelta(days=int(chave) - 1))
    elif chave == "mes":
        inicio = _dia(hoje.replace(day=1))
    elif chave == "mes_passado":
        primeiro = hoje.replace(day=1)
        fim = _dia(primeiro)
        inicio = _dia((primeiro - timedelta(days=1)).replace(day=1))
    elif chave == "ano":
        inicio = _dia(hoje.replace(month=1, day=1))
    elif chave == "tudo":
        inicio = _dia(date(2000, 1, 1))
    else:
        try:
            de = date.fromisoformat(get.get("de") or "")
            ate = date.fromisoformat(get.get("ate") or "")
        except ValueError:
            de, ate = hoje - timedelta(days=29), hoje
        if ate < de:
            de, ate = ate, de
        inicio, fim = _dia(de), _dia(ate + timedelta(days=1))
    return chave, inicio, fim, inicio.date().isoformat(), (fim - timedelta(days=1)).date().isoformat()


# ---- Formatação ---------------------------------------------------------------------

def _num_br(v, casas=0) -> str:
    texto = f"{float(v):,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def formatar(valor, tipo: str) -> str:
    if valor is None or valor == "":
        return "—" if tipo not in ("texto", "link") else ""
    if tipo == "dinheiro":
        return brl(float(valor))
    if tipo == "inteiro":
        return _num_br(valor)
    if tipo == "numero":
        return _num_br(valor, 2)
    if tipo == "pct":
        return f"{_num_br(valor, 1)}%"
    if tipo == "dias":
        return f"{_num_br(valor, 1)} dias"
    if tipo == "horas":
        h = float(valor)
        return f"{max(1, round(h * 60))} min" if h < 1 else f"{_num_br(h, 1)} h"
    if tipo == "data":
        d = valor.date() if isinstance(valor, datetime) else valor
        if isinstance(valor, datetime):
            d = timezone.localtime(valor).date()
        return d.strftime("%d/%m/%Y")
    if tipo == "datahora":
        return timezone.localtime(valor).strftime("%d/%m/%Y %H:%M")
    if tipo == "link":
        return valor[0] if isinstance(valor, (list, tuple)) else str(valor)
    return str(valor)


def totais(resultado: Resultado) -> dict | None:
    somar = [c for c in resultado.colunas if c.total]
    if not somar or not resultado.linhas:
        return None
    return {c.chave: sum((Decimal(str(li.get(c.chave) or 0)) for li in resultado.linhas), Decimal("0")) for c in somar}


def pct(a, b) -> float:
    return round(100 * float(a or 0) / float(b), 1) if b else 0.0


def media(valores) -> float | None:
    valores = [float(v) for v in valores if v is not None]
    return sum(valores) / len(valores) if valores else None


def contar(itens, chave) -> list[tuple[str, int]]:
    """[(valor, quantidade)] do mais comum para o menos."""
    saida = {}
    for i in itens:
        k = (i.get(chave) if isinstance(i, dict) else getattr(i, chave)) or "Não informado"
        saida[k] = saida.get(k, 0) + 1
    return sorted(saida.items(), key=lambda x: -x[1])
