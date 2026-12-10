"""PDF da proposta (ReportLab, sem navegador) para anexar no D4Sign.

Gera um documento limpo com o conteúdo comercial da proposta: identificação,
investimento (com o detalhamento das fases quando for o Ecossistema), escopo
contratado e condições comerciais. Não reproduz o visual da proposta web; é um
registro textual fiel dos valores e condições.
"""

from __future__ import annotations

import io

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from nucleo.formato import brl, data_br


def _cor(hex_str: str, padrao: str = "#0B1829") -> colors.Color:
    try:
        return colors.HexColor(hex_str or padrao)
    except (ValueError, AttributeError):
        return colors.HexColor(padrao)


def _estilos(primaria: colors.Color):
    base = getSampleStyleSheet()
    cinza = colors.HexColor("#5B6B7F")
    return {
        "titulo": ParagraphStyle("t", parent=base["Title"], fontSize=20, leading=24,
                                 textColor=primaria, spaceAfter=2),
        "sub": ParagraphStyle("s", parent=base["Normal"], fontSize=10, leading=14, textColor=cinza),
        "secao": ParagraphStyle("h", parent=base["Heading2"], fontSize=13, leading=16,
                                textColor=primaria, spaceBefore=12, spaceAfter=5),
        "corpo": ParagraphStyle("c", parent=base["Normal"], fontSize=10, leading=14,
                               textColor=colors.HexColor("#1F2A37")),
        "rotulo": ParagraphStyle("r", parent=base["Normal"], fontSize=9, leading=12, textColor=cinza),
        "valorDir": ParagraphStyle("vd", parent=base["Normal"], fontSize=10, leading=13, alignment=TA_RIGHT),
        "total": ParagraphStyle("tt", parent=base["Normal"], fontSize=13, leading=16,
                               textColor=primaria, alignment=TA_RIGHT),
    }


def _secao_ecossistema(secoes: list[dict]) -> dict | None:
    return next((s for s in (secoes or []) if s.get("tipo") == "investimentoEcossistema"), None)


def _tabela(dados: list[list], larguras, estilo_extra=None):
    t = Table(dados, colWidths=larguras, hAlign="LEFT")
    estilo = [
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#1F2A37")),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, colors.HexColor("#E3E9F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    if estilo_extra:
        estilo += estilo_extra
    t.setStyle(TableStyle(estilo))
    return t


def gerar_pdf_proposta(p) -> bytes:
    """Monta o PDF da proposta e devolve os bytes."""
    tema = (p.empresa.tema or {}) if p.empresa else {}
    primaria = _cor(tema.get("primaria"))
    st = _estilos(primaria)
    dados = p.dados or {}
    snap = p.snapshot or {}
    secoes = snap.get("secoes") or []

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title=f"Proposta {p.codigo}", author=(p.empresa.razao_social if p.empresa else ""))
    el = []

    # Cabeçalho / identificação
    empresa_nome = (p.empresa.razao_social or p.empresa.nome) if p.empresa else ""
    el.append(Paragraph(empresa_nome, st["titulo"]))
    el.append(Paragraph(f"Proposta Nº {p.codigo}", st["sub"]))
    el.append(Spacer(1, 10))

    emissao = data_br(timezone.localtime(p.publicada_em).date().isoformat()) if p.publicada_em else data_br(timezone.localdate().isoformat())
    validade = data_br(timezone.localtime(p.valida_ate).date().isoformat()) if p.valida_ate else "sem data"
    ident = [
        ["Cliente", p.cliente_nome or ""],
        ["Proposta", p.titulo or ""],
        ["Emissão", emissao],
        ["Válida até", validade],
    ]
    el.append(_tabela([[Paragraph(r, st["rotulo"]), Paragraph(str(v), st["corpo"])] for r, v in ident],
                      [35 * mm, None]))

    # Investimento
    el.append(Paragraph("Investimento", st["secao"]))
    ie = _secao_ecossistema(secoes)
    if ie:
        from propostas.regras.ecossistema import calcular_ecossistema
        eco = calcular_ecossistema(dados.get(ie.get("campo")) or {})
        linhas = [[Paragraph("<b>Módulo</b>", st["corpo"]), Paragraph("<b>Carteira</b>", st["valorDir"]),
                   Paragraph("<b>Valor no pacote</b>", st["valorDir"])]]
        for l in eco.get("linhas", []):
            nome = ("+ " if l.get("adicional") else "") + f"Fase {l.get('fase', '')} · {l.get('nome', '')}"
            carteira = f"{l.get('cnpj', '')} {l.get('unidade', '')}".strip()
            linhas.append([Paragraph(nome, st["corpo"]), Paragraph(carteira, st["valorDir"]),
                           Paragraph(brl(l.get("final", 0)), st["valorDir"])])
        el.append(_tabela(linhas, [None, 30 * mm, 35 * mm],
                          [("LINEABOVE", (0, 1), (-1, 1), 0.6, primaria)]))
        el.append(Spacer(1, 6))
        el.append(Paragraph(f"<b>Valor mensal total: {brl(eco.get('totalMensal', 0))}</b>", st["total"]))
        if eco.get("implantacao"):
            el.append(Paragraph(f"Implantação e treinamento (única): {brl(eco['implantacao'])}", st["valorDir"]))
    else:
        if p.valor_mensal:
            el.append(Paragraph(f"<b>Valor mensal: {brl(p.valor_mensal)}</b>", st["corpo"]))
        if p.valor_unico:
            el.append(Paragraph(f"Valor único: {brl(p.valor_unico)}", st["corpo"]))
        if not p.valor_mensal and not p.valor_unico:
            el.append(Paragraph("Valores conforme proposta.", st["corpo"]))

    # Condições comerciais (campo lista)
    cond = _condicoes(secoes, dados)
    if cond:
        el.append(Paragraph("Condições comerciais", st["secao"]))
        linhas = [[Paragraph(f"<b>{it['titulo']}</b>", st["corpo"]), Paragraph(it["descricao"], st["corpo"])]
                  for it in cond]
        el.append(_tabela(linhas, [55 * mm, None]))

    el.append(Spacer(1, 12))
    el.append(Paragraph(f"{empresa_nome} · Proposta Nº {p.codigo} · Emitida em {emissao}", st["rotulo"]))

    doc.build(el)
    return buf.getvalue()


def _condicoes(secoes: list[dict], dados: dict) -> list[dict]:
    sec = next((s for s in (secoes or []) if s.get("tipo") == "campoLista" and s.get("campo")), None)
    if not sec:
        return []
    itens = dados.get(sec["campo"]) or []
    out = []
    for it in itens:
        if isinstance(it, dict) and (it.get("titulo") or it.get("descricao")):
            out.append({"titulo": str(it.get("titulo") or ""), "descricao": str(it.get("descricao") or "")})
    return out
