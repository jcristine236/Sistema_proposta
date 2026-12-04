"""Páginas públicas: a proposta, os arquivos enviados e a 404 da proposta."""

import re

from django.conf import settings
from django.http import FileResponse, HttpResponse
from django.shortcuts import render

from django.utils import timezone

from nucleo.formato import brl, data_br
from nucleo.tema import FONTES_PAINEL_URL, FONTES_URL
from propostas.regras import contrato as contrato_regras
from propostas.render.secoes import renderizar_proposta
from publico import servico

NOME_ARQUIVO = re.compile(r"^[a-f0-9]{32}\.(png|jpg|webp|gif)$")
MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}


def _nao_encontrada(request):
    return render(request, "publico/nao_encontrada.html", status=404)


def proposta(request, slug):
    p = servico.proposta_publica(request, slug)
    if p is None:
        return _nao_encontrada(request)
    ctx = servico.contexto_da_proposta(p)
    ctx["emissao"] = data_br(timezone.localtime(p.publicada_em).date().isoformat())
    tema = servico.tema_da_empresa(p.empresa)
    decisao = p.status if p.status in ("ACEITA", "RECUSADA") else None
    secoes = (p.snapshot or {}).get("secoes") or []
    # Total do aceite: do motor do ecossistema quando a proposta o usa; senão, do motor de plano único.
    mensal = ctx["calc"].get("totalMensal", 0)
    unico = ctx["calc"].get("totalUnico", 0)
    ie = next((s for s in secoes if s.get("tipo") == "investimentoEcossistema"), None)
    if ie:
        from propostas.regras.ecossistema import calcular_ecossistema

        eco = calcular_ecossistema(ctx.get(ie.get("campo")) or {})
        mensal, unico = eco["totalMensal"], eco["implantacao"]
    html = renderizar_proposta(
        secoes, ctx, tema, modo="publico", slug=p.slug, decisao=decisao, codigo=p.codigo,
        extras={
            "motivos": servico.motivos_da_empresa(p.empresa),
            "mensal": brl(mensal),
            "unico": brl(unico) if unico > 0 else "",
            "contratoCampos": contrato_regras.campos_do_modelo((p.snapshot or {}).get("contrato")),
        },
    )
    return render(request, "publico/proposta.html", {
        "titulo": f"Proposta para {p.cliente_nome} · {p.empresa.nome}",
        "icone": tema.get("logo") or "",
        "fontes_painel": FONTES_PAINEL_URL,
        "fontes": FONTES_URL,
        "html": html,
    })


def upload(request, arquivo):
    """Serve as imagens enviadas (nome aleatório; tipo conferido no envio)."""
    if not NOME_ARQUIVO.match(arquivo):
        return HttpResponse("Não encontrado", status=404)
    caminho = settings.UPLOAD_DIR / arquivo
    if not caminho.is_file():
        return HttpResponse("Não encontrado", status=404)
    r = FileResponse(open(caminho, "rb"), content_type=MIME[arquivo.rsplit(".", 1)[1]])
    r["Cache-Control"] = "public, max-age=31536000, immutable"
    r["X-Content-Type-Options"] = "nosniff"
    r["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return r
