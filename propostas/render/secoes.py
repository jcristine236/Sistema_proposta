"""Renderiza uma proposta completa (capa + seções), igual ao PropostaView do Next.

Cada tipo de seção tem um template em propostas/templates/proposta/secoes/<tipo>.html.
Aqui fica só o que é cálculo de apresentação (classes, atributos, listas derivadas).
"""

import re

from django.template.loader import render_to_string
from django.utils.html import format_html

from nucleo.tema import variaveis_css
from propostas.regras.contexto import condicao, preencher

FUNDOS = {"branco": "white", "tinta": "tint", "escuro": "navy"}

# tipo -> (fundo padrão, classe extra)
PADROES = {
    "abertura": ("white", "intro"),
    "sobre": ("tint", ""),
    "confianca": ("white", ""),
    "marcas": ("tint", "ecos"),
    "comparativo": ("white", ""),
    "especificacoes": ("tint", ""),
    "investimento": ("navy", ""),
    "resultados": ("tint", ""),
    "cronograma": ("white", ""),
    "texto": ("white", ""),
    "fechamento": ("navy", "cta"),
    "titulo": ("white", "bloco-titulo"),
    "imagem": ("white", "bloco-imagem"),
    "imagemTexto": ("white", "bloco-imgtxt"),
    "tabela": ("tint", ""),
    "planos": ("tint", ""),
    "video": ("white", ""),
    "faq": ("white", ""),
    "campoLista": ("white", ""),
    "fasesEcossistema": ("white", "secao-fases"),
    "investimentoEcossistema": ("navy", "inv-ecos"),
    "visaoEcossistema": ("tint", "visao-ecos"),
    "sobreFase": ("navy", "sobre-fase"),
}

TIPOS_SECAO = ["capa", *PADROES]


def atributos_secao(s: dict, padrao: str, extra: str = "") -> str:
    fundo = FUNDOS.get(s.get("fundo") or "") or padrao
    classe = f"ch {fundo} {extra}".strip()
    attrs = format_html('class="{}" id="{}" data-secao="{}"', classe, s["id"], s["id"])
    if s.get("capitulo") is not None:  # React só omite null/undefined
        attrs += format_html(' data-chapter="{}"', s["capitulo"])
    if s.get("efeito") and s["efeito"] != "padrao":
        attrs += format_html(' data-efeito="{}"', s["efeito"])
    return attrs


def _capitulo(s: dict) -> str:
    """`s.capitulo ?? "Início"`: só cai no padrão quando é null/ausente (texto vazio fica)."""
    return "Início" if s.get("capitulo") is None else s["capitulo"]


def _preparar(s: dict, ctx: dict) -> dict:
    """Valores derivados que o template precisa, por tipo de seção."""
    t = s["tipo"]
    p: dict = {}
    if t != "capa":
        padrao, extra = PADROES[t]
        base = s
        if t == "fechamento":
            base = {**s, "capitulo": "Fechamento" if s.get("capitulo") is None else s["capitulo"]}
        if t == "imagem":
            extra = f"bloco-imagem {'total' if s.get('largura') == 'total' else ''}"
        p["attrs"] = atributos_secao(base, padrao, extra)
    if t == "sobre":
        letras = (s.get("letras") or ctx["empresa"]["nome"]).upper()
        p["valores"] = [
            {**v, "letra": letras[i] if i < len(letras) else (v.get("palavra") or " ")[0]}
            for i, v in enumerate(s.get("valores") or [])
        ]
    elif t == "confianca":
        grupos = s.get("grupos") or []
        p["selos"] = grupos[0].get("selos", []) if grupos else []
    elif t == "marcas":
        itens = s.get("itens") or []
        meio = -(-len(itens) // 2)
        p["linha1"] = itens[:meio] * 4
        p["linha2"] = list(reversed(itens[meio:])) * 4
    elif t == "planos":
        campo = s.get("destacarCampo")
        valor = ctx.get(campo) if campo else None
        escolhido = str((valor or {}).get("nome") or "").lower() if campo and isinstance(valor, dict) else ""
        if campo and valor is not None and not isinstance(valor, dict):
            escolhido = ""
        planos = []
        for pl in s.get("planos") or []:
            on = pl.get("nome", "").lower() == escolhido if escolhido else bool(pl.get("destaque"))
            planos.append({**pl, "on": on, "selo_txt": "Plano proposto" if on and escolhido else (pl.get("selo") or "Recomendado"),
                           "mostra_selo": on or bool(pl.get("selo")),
                           "ancora_limpa": re.sub(r"[^\w-]", "", pl.get("ancora") or "", flags=re.ASCII),
                           "itens_validos": [x for x in pl.get("itens") or [] if x]})
        p["planos"] = planos
    elif t == "tabela":
        tabela = s.get("tabela") or {}
        colunas = tabela.get("colunas") or []
        p["colunas"] = colunas
        p["tem_cabecalho"] = any(colunas)
        p["linhas"] = [[(l[j] if j < len(l) and l[j] is not None else "") for j in range(len(colunas))] for l in tabela.get("linhas") or []]
    elif t == "campoLista":
        p["itens"] = ctx.get(s.get("campo")) or []
    elif t == "visaoEcossistema":
        from propostas.regras.ecossistema import carregar_conteudo

        cont = carregar_conteudo()
        p["fases"] = [{"fase": f, "nome": cont[f].get("cardNome") or f, "tag": cont[f].get("card", ""),
                       "cor": cont[f].get("cor", "#334155")} for f in "CDGINSX" if f in cont]
    elif t == "fasesEcossistema":
        from propostas.regras.ecossistema import carregar_conteudo

        sel = ctx.get(s.get("campo")) or {}
        cont = carregar_conteudo()
        paginas = []
        for m in sel.get("modulos") or []:
            if not m.get("ligado"):
                continue
            c = cont.get(m.get("fase"))
            if not c:
                continue
            defs = {a["id"]: a for a in (c.get("adicionais") or [])}
            ativos_ad = [defs[aid] for aid in (m.get("adicionais") or []) if aid in defs]
            paginas.append({**c, "fase": m.get("fase"),
                            "destaques": [{"n": d[0], "l": d[1]} for d in c.get("destaques") or []],
                            "incluso": [{"t": i[0], "d": i[1]} for i in c.get("incluso") or []],
                            "comoFunciona": [{"n": f"{i+1:02d}", "t": p0[0], "d": p0[1]} for i, p0 in enumerate(c.get("comoFunciona") or [])],
                            "adicionais": [{"nome": a["nome"], "descricao": a.get("descricao", "")} for a in ativos_ad]})
        p["fases"] = paginas
    elif t == "investimentoEcossistema":
        from propostas.regras.ecossistema import calcular_ecossistema, carregar_conteudo

        sel = ctx.get(s.get("campo")) or {}
        calc = calcular_ecossistema(sel)
        cont = carregar_conteudo()
        for l in calc["linhas"]:
            c = cont.get(l["fase"], {})
            l["cor"] = c.get("cor", "#334155")
            l["temDesconto"] = l["desconto"] > 0
        p["calc"] = calc
    elif t == "resultados":
        p["blocos"] = [
            {**b, "itens_txt": [x if isinstance(x, str) else (x or {}).get("titulo") for x in b.get("itens") or []]}
            for b in s.get("blocos") or []
        ]
    elif t in ("imagem", "imagemTexto"):
        from propostas.regras.urls import url_imagem, url_link

        p["src"] = url_imagem(s.get("imagem"))
        p["link"] = url_link(s.get("botaoUrl")) if t == "imagemTexto" else None
    elif t == "video":
        from propostas.regras.urls import url_video

        p["src"] = url_video(s.get("url"))
    elif t == "capa":
        p["linhas_titulo"] = preencher(s.get("titulo"), ctx).split("\n")
        p["capitulo"] = _capitulo(s)
    if t in ("texto", "imagemTexto"):
        # React filtra os parágrafos vazios antes de numerar o atraso da animação
        p["paragrafos"] = [x for x in s.get("paragrafos") or [] if x]
    return p


def renderizar_proposta(secoes, ctx, tema, modo="publico", slug=None, decisao=None, codigo=None, aviso_previa=None,
                        extras: dict | None = None) -> str:
    """HTML do div.pp inteiro (o que o PropostaView gera no servidor).

    `extras` vira atributos data-* do div.pp para o JS (motivos de recusa e valores
    formatados que aparecem no modal de aceite).
    """
    visiveis = [s for s in secoes if condicao(s.get("mostrarSe"), ctx)]
    blocos = []
    for s in visiveis:
        if s["tipo"] == "campoLista" and not (ctx.get(s.get("campo")) or []):
            continue  # CampoLista vazio não renderiza (mas o dot continua)
        blocos.append({"s": s, "p": _preparar(s, ctx), "template": f"proposta/secoes/{s['tipo']}.html",
                       "logo": (tema.get("logoClaro") or tema.get("logo")) if s["tipo"] == "capa" else None})
    return render_to_string("proposta/proposta.html", {
        "ctx": ctx,
        "tema": tema,
        "estilo": variaveis_css(tema),
        "modo": modo,
        "slug": slug,
        "decisao": decisao,
        "codigo": codigo,
        "aviso_previa": aviso_previa,
        "dots": [{"id": s["id"], "rotulo": _capitulo(s)} for s in visiveis if s.get("capitulo") or s["tipo"] == "capa"],
        "blocos": blocos,
        "extras": extras or {},
    })


def renderizar_bloco(s: dict, ctx: dict, tema: dict) -> str:
    """Um bloco sozinho, como no canvas do editor (`<div class="pp previa"><C s ctx logo/></div>`).

    Ao contrário da página, ignora `mostrarSe`; a Lista preenchível vazia deixa a moldura vazia.
    """
    if s["tipo"] == "campoLista" and not (ctx.get(s.get("campo")) or []):
        b = None
    else:
        b = {"s": s, "p": _preparar(s, ctx), "template": f"proposta/secoes/{s['tipo']}.html",
             "logo": (tema.get("logoClaro") or tema.get("logo")) if s["tipo"] == "capa" else None}
    return render_to_string("proposta/_bloco.html", {"b": b, "ctx": ctx, "tema": tema, "estilo": variaveis_css(tema)}).strip()
