"""Assinatura de e-mail montada no editor visual: foto ou logo, nome, cargo, contatos, redes, banner e aviso.

O usuário nunca escreve HTML: os campos são validados aqui e o HTML (em tabelas, com estilos inline, do jeito
que Outlook e Gmail aceitam) é gerado com tudo escapado.
"""

import re
from html import escape

LAYOUTS = {"lado": "Foto ao lado do texto", "empilhado": "Logo em cima, texto embaixo", "compacto": "Compacta (faixa de cor)"}
REDES = [("linkedin", "LinkedIn", "#0a66c2"), ("instagram", "Instagram", "#c13584"), ("facebook", "Facebook", "#1877f2"),
         ("youtube", "YouTube", "#ff0000"), ("x", "X", "#000000"), ("tiktok", "TikTok", "#111111")]
TEXTOS = {"nome": 80, "cargo": 80, "empresa": 100, "telefone": 30, "celular": 30, "email": 120, "site": 200,
          "endereco": 200, "aviso": 400, "banner_alt": 120}
_COR = re.compile(r"^#[0-9a-fA-F]{6}$")
_UPLOAD = re.compile(r"^/uploads/[0-9a-f]{32}\.(png|jpg|webp|gif)$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _url(v: str) -> str:
    v = (v or "").strip()[:300]
    if not v:
        return ""
    if not re.match(r"^https?://", v, re.I):
        if re.match(r"^[a-z][a-z0-9+.-]*:", v, re.I):  # javascript:, data:, mailto:... não entram como link
            return ""
        v = "https://" + v
    return v if re.match(r"^https?://[^\s\"'<>]+$", v, re.I) else ""


def _imagem(v: str) -> str:
    v = (v or "").strip()
    return v if _UPLOAD.match(v) or re.match(r"^https://[^\s\"'<>]+$", v, re.I) else ""


def limpar(entrada) -> tuple[dict, list[str]]:
    """Campos do formulário -> dados guardados (só o que é válido) e os avisos do que foi recusado."""
    d, avisos = {}, []
    for k, n in TEXTOS.items():
        v = " ".join((entrada.get(k) or "").split()) if k != "aviso" else (entrada.get(k) or "").strip()
        if v:
            d[k] = v[:n]
    if d.get("email") and not _EMAIL.match(d["email"]):
        avisos.append("E-mail da assinatura inválido.")
        d.pop("email")
    if d.get("site"):
        d["site"] = _url(d["site"]) or ""
        if not d["site"]:
            avisos.append("Site inválido.")
            d.pop("site")
    d["layout"] = entrada.get("layout") if entrada.get("layout") in LAYOUTS else "lado"
    cor = (entrada.get("cor") or "").strip()
    d["cor"] = cor if _COR.match(cor) else "#1e3a8a"
    for k in ("foto", "logo", "banner"):
        v = _imagem(entrada.get(k) or "")
        if v:
            d[k] = v
        elif entrada.get(k):
            avisos.append("Imagem recusada: use o botão de enviar imagem ou um endereço https.")
    if d.get("banner"):
        link = _url(entrada.get("banner_link") or "")
        if link:
            d["banner_link"] = link
    d["whatsapp"] = bool(entrada.get("whatsapp")) and bool(d.get("celular"))
    redes = {}
    for k, _, _ in REDES:
        v = _url(entrada.get(f"rede_{k}") or "")
        if v:
            redes[k] = v
    d["redes"] = redes
    return d, avisos


def _abs(url: str, base: str) -> str:
    return f"{base}{url}" if url.startswith("/") else url


def _numero_wa(tel: str) -> str:
    n = re.sub(r"\D", "", tel)
    if len(n) in (10, 11):
        n = "55" + n
    return n


def html(d: dict, base: str = "") -> str:
    if not d:
        return ""
    cor = d.get("cor") if _COR.match(d.get("cor") or "") else "#1e3a8a"
    fonte = "font-family:Arial,Helvetica,sans-serif;"
    linhas = []
    if d.get("nome"):
        linhas.append(f'<div style="{fonte}font-size:15px;font-weight:bold;color:{cor};margin:0">{escape(d["nome"])}</div>')
    cargo = " · ".join(escape(x) for x in (d.get("cargo"), d.get("empresa")) if x)
    if cargo:
        linhas.append(f'<div style="{fonte}font-size:12px;color:#555555;margin:0 0 6px">{cargo}</div>')
    contatos = []
    if d.get("telefone"):
        contatos.append(f'Tel. {escape(d["telefone"])}')
    if d.get("celular"):
        cel = escape(d["celular"])
        if d.get("whatsapp"):
            cel = (f'<a href="https://wa.me/{_numero_wa(d["celular"])}" style="color:#333333;text-decoration:none">'
                   f'{cel} (WhatsApp)</a>')
        contatos.append(f"Cel. {cel}")
    if contatos:
        linhas.append(f'<div style="{fonte}font-size:12px;color:#333333">{" &nbsp;|&nbsp; ".join(contatos)}</div>')
    web = []
    if d.get("email"):
        e = escape(d["email"])
        web.append(f'<a href="mailto:{e}" style="color:{cor};text-decoration:none">{e}</a>')
    if d.get("site"):
        s = escape(d["site"])
        mostrar = escape(re.sub(r"^https?://(www\.)?", "", d["site"]).rstrip("/"))
        web.append(f'<a href="{s}" style="color:{cor};text-decoration:none">{mostrar}</a>')
    if web:
        linhas.append(f'<div style="{fonte}font-size:12px">{" &nbsp;|&nbsp; ".join(web)}</div>')
    if d.get("endereco"):
        linhas.append(f'<div style="{fonte}font-size:11px;color:#777777">{escape(d["endereco"])}</div>')
    redes = d.get("redes") or {}
    if redes:
        botoes = "".join(
            f'<a href="{escape(redes[k])}" style="display:inline-block;margin:6px 6px 0 0;padding:3px 8px;'
            f'border-radius:4px;background:{c};color:#ffffff;{fonte}font-size:11px;font-weight:bold;'
            f'text-decoration:none">{n}</a>' for k, n, c in REDES if k in redes)
        linhas.append(f"<div>{botoes}</div>")
    texto = "".join(linhas)
    imagem = d.get("foto") or d.get("logo")
    layout = d.get("layout") or "lado"
    if layout == "compacto":
        corpo = (f'<table cellpadding="0" cellspacing="0" border="0" role="presentation"><tr>'
                 f'<td style="border-left:4px solid {cor};padding:2px 0 2px 12px">{texto}</td></tr></table>')
    elif layout == "empilhado":
        topo = (f'<tr><td style="padding:0 0 8px"><img src="{escape(_abs(d.get("logo") or imagem, base))}" alt="" '
                f'height="48" style="height:48px;width:auto;border:0;display:block"></td></tr>') if imagem else ""
        corpo = (f'<table cellpadding="0" cellspacing="0" border="0" role="presentation">{topo}'
                 f'<tr><td style="border-top:2px solid {cor};padding:8px 0 0">{texto}</td></tr></table>')
    else:
        foto = ""
        if imagem:
            if d.get("foto"):
                tag = (f'<img src="{escape(_abs(imagem, base))}" alt="" width="80" height="80" '
                       f'style="width:80px;height:80px;border-radius:50%;border:0;display:block;object-fit:cover">')
            else:  # logo: mantém a proporção
                tag = (f'<img src="{escape(_abs(imagem, base))}" alt="" height="56" '
                       f'style="height:56px;width:auto;max-width:160px;border:0;display:block">')
            foto = f'<td valign="middle" style="padding:0 14px 0 0;border-right:2px solid {cor}">{tag}</td>'
        corpo = (f'<table cellpadding="0" cellspacing="0" border="0" role="presentation"><tr>{foto}'
                 f'<td valign="top" style="padding:0 0 0 {14 if foto else 0}px">{texto}</td></tr></table>')
    if d.get("logo") and d.get("foto") and layout == "lado":
        corpo += (f'<div style="margin-top:8px"><img src="{escape(_abs(d["logo"], base))}" alt="" height="32" '
                  f'style="height:32px;width:auto;border:0"></div>')
    if d.get("banner"):
        b = (f'<img src="{escape(_abs(d["banner"], base))}" alt="{escape(d.get("banner_alt", ""))}" width="480" '
             f'style="width:100%;max-width:480px;height:auto;border:0;display:block">')
        if d.get("banner_link"):
            b = f'<a href="{escape(d["banner_link"])}">{b}</a>'
        corpo += f'<div style="margin-top:10px">{b}</div>'
    if d.get("aviso"):
        corpo += (f'<div style="{fonte}margin-top:10px;font-size:10px;line-height:1.4;color:#999999;max-width:520px">'
                  f'{escape(d["aviso"]).replace(chr(10), "<br>")}</div>')
    return f'<div style="margin-top:16px">{corpo}</div>'


def texto(d: dict) -> str:
    """Versão só texto (a parte text/plain do e-mail)."""
    partes = [d.get("nome", ""), " · ".join(x for x in (d.get("cargo"), d.get("empresa")) if x),
              " | ".join(x for x in (d.get("telefone") and f"Tel. {d['telefone']}", d.get("celular") and
                                     f"Cel. {d['celular']}") if x),
              " | ".join(x for x in (d.get("email"), d.get("site")) if x), d.get("endereco", "")]
    partes += [f"{n}: {(d.get('redes') or {})[k]}" for k, n, _ in REDES if k in (d.get("redes") or {})]
    if d.get("aviso"):
        partes.append(d["aviso"])
    return "\n".join(p for p in partes if p)
