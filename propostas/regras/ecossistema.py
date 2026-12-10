"""Motor de preço do Ecossistema Contábil Fase.

Diferente do motor de plano único (precificacao.py), aqui a proposta é um
conjunto de módulos (fases) ligáveis. Cada fase ativa tem um preço por faixa de
CNPJ (tabela importada da planilha oficial — seed/precos/fase-ecossistema.json),
e o desconto de pacote incide só sobre a parte não-protegida do preço.

Regra de desconto (fiel à planilha):
- cada fase recebe a taxa da SUA curva, pelo nº total de módulos ativos:
  fases de {C, I, N, X} usam a curva "cinx"; fases de {D, G, S} usam a "geral";
- a taxa incide sobre (preço − protegido) de cada fase;
- modos "modulo" (uma % por fase) e "total" (uma % ou R$ distribuída
  proporcionalmente) permitem desconto manual quando o vendedor quiser.
"""

import json
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from propostas.regras.js import js_round

# Fases cuja parte descontável usa a curva "cinx" (as demais usam a "geral").
CINX = {"C", "I", "N", "X"}


def _arred(v: float) -> float:
    return js_round(v * 100) / 100


@lru_cache(maxsize=1)
def carregar_catalogo() -> dict:
    """Catálogo de preços oficial (reimportável; ver manage.py importar_precos_fase)."""
    p = Path(settings.BASE_DIR) / "seed" / "precos" / "fase-ecossistema.json"
    return json.loads(p.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def carregar_conteudo() -> dict:
    """Conteúdo (textos) das páginas de cada fase."""
    p = Path(settings.BASE_DIR) / "seed" / "precos" / "fase-ecossistema-conteudo.json"
    return json.loads(p.read_text(encoding="utf-8")).get("fases", {})


def _faixa(tabela: list[dict], cnpj: int, filtro: dict) -> dict | None:
    """A faixa de CNPJ que cobre a carteira: menor faixa >= cnpj; senão a maior.
    Abaixo do mínimo cai na menor faixa (cobra o mínimo)."""
    linhas = [l for l in tabela if all(l.get(k) == v for k, v in filtro.items())]
    linhas.sort(key=lambda l: l["cnpj"])
    if not linhas:
        return None
    cobre = [l for l in linhas if l["cnpj"] >= cnpj]
    return cobre[0] if cobre else linhas[-1]


def preco_da_fase(catalogo: dict, fase: str, cnpj: int, contrato=None, consultas=None) -> dict | None:
    """Linha de preço (preco + protegido + faixa) de uma fase para a carteira dada."""
    f = catalogo["fases"].get(fase)
    if not f:
        return None
    filtro: dict = {}
    if f["dimensao"] == "serpro":
        filtro["contrato"] = contrato or "Interna"
    elif f["dimensao"] == "consultas":
        filtro["consultas"] = int(consultas or 1)
    return _faixa(f["tabela"], int(cnpj or 0), filtro)


def _taxa(curvas: dict, grupo: str, n: int) -> float:
    """Taxa de desconto da curva ('geral'/'cinx') para n módulos (clampa nas pontas)."""
    c = curvas.get(grupo, {})
    if not c or n <= 0:
        return 0.0
    chaves = sorted(int(k) for k in c)
    n = min(max(n, chaves[0]), chaves[-1])
    return float(c[str(n)])


def config_editor() -> dict:
    """Catálogo enxuto que o editor do painel usa para montar a UID das fases
    (nomes, dimensão, faixas de CNPJ, opções de contrato/consultas, cor e combos)."""
    cat = carregar_catalogo()
    cont = carregar_conteudo()
    fases = {}
    for f, info in cat["fases"].items():
        d = {"nome": info["nome"], "dimensao": info["dimensao"], "unidade": info["unidade"],
             "cor": cont.get(f, {}).get("cor", "#334155"),
             "faixas": sorted({l["cnpj"] for l in info["tabela"]})}
        if info["dimensao"] == "consultas":
            d["consultasOpcoes"] = sorted({l["consultas"] for l in info["tabela"]})
        if info["dimensao"] == "serpro":
            d["contratos"] = sorted({l["contrato"] for l in info["tabela"]}, reverse=True)  # Interna, Cliente
        adic = cont.get(f, {}).get("adicionais") or []
        if adic:
            d["adicionais"] = [{"id": a["id"], "nome": a["nome"], "precoPorCnpj": a.get("precoPorCnpj", 0)} for a in adic]
        fases[f] = d
    return {"fases": fases, "combos": cat["combos"]}


def calcular_ecossistema(selecao: dict, catalogo: dict | None = None, conteudo: dict | None = None) -> dict:
    """Investimento do ecossistema a partir da seleção de módulos.

    selecao = {
      "modulos": [
        {"fase":"C","ligado":True,"cnpj":100,"consultas":1},
        {"fase":"D","ligado":True,"cnpj":100,"contrato":"Interna"},
        {"fase":"Z","ligado":True,"cnpj":100,"precoManual":500,"protegidoManual":0},
        ...
      ],
      "desconto": {"modo":"automatico"|"modulo"|"total", "valor":.., "unidade":"pct"|"rs"},
      "implantacao": 800
    }
    """
    catalogo = catalogo or carregar_catalogo()
    curvas = catalogo["descontoModulos"]
    desc_cfg = selecao.get("desconto") or {}
    modo = desc_cfg.get("modo") or "automatico"

    ativos = [m for m in selecao.get("modulos", []) if m.get("ligado")]
    n = len(ativos)

    linhas = []
    for m in ativos:
        fase = m.get("fase")
        info = catalogo["fases"].get(fase, {})
        if m.get("precoManual") not in (None, ""):
            preco = float(m["precoManual"])
            protegido = float(m.get("protegidoManual") or 0)
            faixa = None
        else:
            l = preco_da_fase(catalogo, fase, m.get("cnpj"), m.get("contrato"), m.get("consultas"))
            if not l:
                continue
            preco = float(l["preco"])
            protegido = float(l.get("protegido") or 0)
            faixa = l["cnpj"]
        linhas.append({
            "fase": fase,
            "nome": info.get("nome", fase),
            "cnpj": m.get("cnpj"),
            "unidade": info.get("unidade", "CNPJs"),
            "contrato": m.get("contrato"),
            "consultas": m.get("consultas"),
            "preco": _arred(preco),
            "protegido": _arred(protegido),
            "descontavel": max(0.0, preco - protegido),
            "faixa": faixa,
        })

    soma_fases = _arred(sum(l["preco"] for l in linhas))
    descontavel_total = sum(l["descontavel"] for l in linhas)

    # desconto por linha (sem arredondar; arredonda só os totais, p/ bater com a planilha)
    if modo == "total":
        val = float(desc_cfg.get("valor") or 0)
        if (desc_cfg.get("unidade") or "pct") == "rs":
            alvo = min(val, descontavel_total)
        else:
            alvo = min(val, 100.0) / 100.0 * descontavel_total
        for l in linhas:
            l["_desc"] = (l["descontavel"] / descontavel_total * alvo) if descontavel_total else 0.0
    elif modo == "modulo":
        porfase = {m.get("fase"): m.get("desconto") for m in ativos}
        for l in linhas:
            pct = min(float(porfase.get(l["fase"]) or 0), 100.0) / 100.0
            l["_desc"] = l["descontavel"] * pct
    else:  # automatico
        for l in linhas:
            grupo = "cinx" if l["fase"] in CINX else "geral"
            l["_desc"] = l["descontavel"] * _taxa(curvas, grupo, n)

    desconto_total = _arred(sum(l["_desc"] for l in linhas))
    for l in linhas:
        l["desconto"] = _arred(l.pop("_desc"))
        l["final"] = _arred(l["preco"] - l["desconto"])

    # Adicionais por fase (ex.: Caixa Postal no Fase C): preço fixo por CNPJ, SEM desconto.
    conteudo = conteudo if conteudo is not None else carregar_conteudo()
    adicionais_linhas = []
    for m in ativos:
        defs = {a["id"]: a for a in (conteudo.get(m.get("fase"), {}).get("adicionais") or [])}
        for aid in m.get("adicionais") or []:
            ad = defs.get(aid)
            if not ad:
                continue
            cnpj = int(m.get("cnpj") or 0)
            preco = _arred(float(ad.get("precoPorCnpj") or 0) * cnpj)
            adicionais_linhas.append({
                "fase": m.get("fase"), "id": aid, "adicional": True, "nome": ad.get("nome", aid),
                "descricao": ad.get("descricao", ""), "cnpj": cnpj, "unidade": "CNPJs",
                "precoPorCnpj": float(ad.get("precoPorCnpj") or 0),
                "preco": preco, "protegido": preco, "descontavel": 0.0, "desconto": 0.0, "final": preco,
            })

    soma_adic = _arred(sum(l["preco"] for l in adicionais_linhas))
    soma = _arred(soma_fases + soma_adic)
    total = _arred(soma_fases - desconto_total + soma_adic)

    # Cada adicional aparece logo abaixo da sua fase
    por_fase: dict = {}
    for a in adicionais_linhas:
        por_fase.setdefault(a["fase"], []).append(a)
    linhas_final = []
    for l in linhas:
        linhas_final.append(l)
        linhas_final.extend(por_fase.get(l["fase"], []))

    implantacao = _arred(float(selecao.get("implantacao") or 0))
    return {
        "linhas": linhas_final,
        "nModulos": n,
        "soma": soma,
        "descontoTotal": desconto_total,
        "descontoPct": _arred(desconto_total / soma_fases * 100) if soma_fases else 0.0,
        "totalMensal": total,
        "implantacao": implantacao,
        "modoDesconto": modo,
    }
