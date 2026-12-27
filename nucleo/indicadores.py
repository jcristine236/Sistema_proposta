"""Peças comuns das dashboards: período, comparação com o período anterior, séries por
dia/semana/mês, minigráficos (sparkline) e gráficos montados como dados para o template
`painel/indicadores/_bloco.html`.

Cada departamento registra um fornecedor `indicadores.<depto>` (ver `nucleo.eventos.fornecer`)
que devolve um dicionário de painel ou None quando o usuário não pode ver aquele setor:

    {"chave": "comercial", "titulo": "Comercial", "link": "/admin/comercial/painel",
     "kpis": [kpi(...)], "graficos": [colunas(...), barras(...), tabela(...)],
     "destaque": <um dos gráficos, para a tela Início>}
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from nucleo.formato import brl

PERIODOS = {"7": "Últimos 7 dias", "30": "Últimos 30 dias", "90": "Últimos 90 dias", "365": "Últimos 12 meses"}
COR_1 = "var(--primary)"
COR_2 = "var(--accent)"
COR_RUIM = "#dc2626"
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


@dataclass
class Periodo:
    dias: int
    inicio: datetime
    fim: datetime
    anterior: datetime  # início do período anterior, de mesmo tamanho

    @property
    def chave(self) -> str:
        return str(self.dias)

    @property
    def rotulo(self) -> str:
        return PERIODOS[self.chave]


def periodo_de(request, padrao: str = "30") -> Periodo:
    p = request.GET.get("periodo")
    dias = int(p if p in PERIODOS else padrao)
    fim = timezone.now()
    inicio = timezone.make_aware(datetime.combine(timezone.localdate() - timedelta(days=dias - 1), time.min))
    return Periodo(dias, inicio, fim, inicio - (fim - inicio))


def baldes(p: Periodo) -> list[tuple[str, datetime, datetime]]:
    """Fatias do período: por dia (7), por semana (30 e 90) ou por mês (365)."""
    saida = []
    if p.dias <= 7:
        d = p.inicio
        while d < p.fim:
            saida.append((d.astimezone().strftime("%d/%m"), d, d + timedelta(days=1)))
            d += timedelta(days=1)
    elif p.dias <= 90:
        d = p.inicio
        while d < p.fim:
            saida.append((d.astimezone().strftime("%d/%m"), d, min(d + timedelta(days=7), p.fim)))
            d += timedelta(days=7)
    else:
        local = timezone.localdate()
        ano, mes = local.year, local.month
        meses = []
        for _ in range(12):
            meses.append((ano, mes))
            ano, mes = (ano, mes - 1) if mes > 1 else (ano - 1, 12)
        for ano, mes in reversed(meses):
            ini = timezone.make_aware(datetime(ano, mes, 1))
            prox = timezone.make_aware(datetime(ano + (mes == 12), mes % 12 + 1, 1))
            saida.append((f"{MESES[mes - 1]}/{str(ano)[2:]}", max(ini, p.inicio), prox))
    return saida


def contar_por_balde(datas, fatias, pesos=None) -> list[float]:
    """Soma (ou conta) as datas que caem em cada fatia."""
    total = [0.0] * len(fatias)
    for i, d in enumerate(datas):
        if d is None:
            continue
        for j, (_, ini, fim) in enumerate(fatias):
            if ini <= d < fim:
                total[j] += float(pesos[i]) if pesos is not None else 1
                break
    return total


def variacao(atual, anterior, maior_e_melhor: bool = True) -> dict | None:
    atual, anterior = float(atual or 0), float(anterior or 0)
    if not anterior:
        return None if not atual else {"pct": None, "texto": "novo", "bom": maior_e_melhor}
    pct = round(100 * (atual - anterior) / anterior)
    if pct == 0:
        return {"pct": 0, "texto": "igual ao período anterior", "bom": None}
    return {"pct": pct, "texto": f"{'+' if pct > 0 else ''}{pct}% vs período anterior",
            "bom": (pct > 0) == maior_e_melhor}


def sparkline(valores, largura: int = 96, altura: int = 28) -> str:
    """Pontos de um <polyline> SVG (vazio se não há variação a mostrar)."""
    valores = [float(v or 0) for v in valores]
    if len(valores) < 2 or not any(valores):
        return ""
    maior = max(valores) or 1
    passo = largura / (len(valores) - 1)
    return " ".join(f"{i * passo:.1f},{altura - 2 - (v / maior) * (altura - 4):.1f}" for i, v in enumerate(valores))


def kpi(rotulo, valor, sub="", atual=None, anterior=None, serie=None, maior_e_melhor=True, link=None) -> dict:
    return {"rotulo": rotulo, "valor": valor, "sub": sub, "link": link,
            "variacao": variacao(atual, anterior, maior_e_melhor) if atual is not None else None,
            "spark": sparkline(serie) if serie else ""}


def _css(v: float) -> str:
    """Número para CSS (com ponto): o template formataria 12.5 como "12,5", que o navegador ignora."""
    return f"{max(v, 1.5) if v > 0 else 0:.1f}"


def colunas(titulo, fatias, series: list[tuple[str, list[float], str]], formato=None, largura=2, nota="") -> dict:
    """Colunas por fatia de tempo (uma ou duas séries lado a lado)."""
    maior = max((v for _, vals, _ in series for v in vals), default=0) or 1
    fmt = formato or (lambda v: f"{v:.0f}")
    grupos = []
    for j, (rot, _, _) in enumerate(fatias):
        grupos.append({"rotulo": rot, "barras": [
            {"v": vals[j], "fmt": fmt(vals[j]), "pct": _css(100 * vals[j] / maior), "cor": cor, "serie": nome}
            for nome, vals, cor in series]})
    vazio = not any(v for _, vals, _ in series for v in vals)
    return {"tipo": "colunas", "titulo": titulo, "legenda": [(n, c) for n, _, c in series], "grupos": grupos,
            "largura": largura, "vazio": vazio, "nota": nota, "poucos": len(grupos) <= 8}


def barras(titulo, itens: list[tuple[str, float, str]], formato=None, largura=1, sub=None, nota="") -> dict:
    """Barras horizontais: (rótulo, valor, cor). `sub` = textos extras por item (ex.: conversão)."""
    maior = max((v for _, v, _ in itens), default=0) or 1
    fmt = formato or (lambda v: f"{v:.0f}")
    return {"tipo": "barras", "titulo": titulo, "largura": largura, "nota": nota,
            "vazio": not any(v for _, v, _ in itens),
            "itens": [{"rotulo": r, "fmt": fmt(v), "pct": _css(100 * v / maior), "cor": c,
                       "sub": (sub[i] if sub else "")} for i, (r, v, c) in enumerate(itens)]}


def tabela(titulo, colunas_: list[str], linhas: list[list], largura=1, vazio="Sem dados no período.") -> dict:
    return {"tipo": "tabela", "titulo": titulo, "colunas": colunas_, "linhas": linhas, "largura": largura,
            "vazio": not linhas, "texto_vazio": vazio}


def lista(titulo, itens: list[dict], largura=1, vazio="Nada por aqui.") -> dict:
    """Itens: {"quando": datetime|None, "texto": str, "link": str|None, "extra": str}."""
    return {"tipo": "lista", "titulo": titulo, "itens": itens, "largura": largura, "vazio": not itens,
            "texto_vazio": vazio}


def dinheiro(v) -> str:
    return brl(float(v or 0))


def dinheiro_curto(v) -> str:
    v = float(v or 0)
    if v >= 1_000_000:
        return f"R$ {v / 1_000_000:.1f} mi".replace(".", ",")
    if v >= 10_000:
        return f"R$ {v / 1000:.0f} mil"
    return brl(v)


def pct(a, b) -> int:
    return round(100 * float(a) / float(b)) if b else 0


def soma(valores) -> Decimal:
    return sum((Decimal(v or 0) for v in valores), Decimal("0"))


def hoje() -> date:
    return timezone.localdate()
