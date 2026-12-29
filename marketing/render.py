"""Monta o e-mail a partir dos blocos: HTML compatível com clientes de e-mail (tabelas e estilos
em linha), versão em texto, variáveis do contato e rastreio (abertura, cliques, descadastro).

Blocos aceitos (nada de HTML livre vindo do usuário):
    {"tipo": "titulo", "texto": "Olá, {{contato.primeiro_nome|tudo bem}}?"}
    {"tipo": "texto", "texto": "Parágrafos separados por linha em branco. **negrito** e [link](https://...)"}
    {"tipo": "botao", "texto": "Agendar conversa", "url": "https://..."}
    {"tipo": "imagem", "url": "https://.../foto.png", "link": "", "alt": ""}
    {"tipo": "divisor"} / {"tipo": "espaco"}
"""

import re
from dataclasses import dataclass, field

from django.conf import settings
from django.utils.html import escape

from nucleo.tema import tema_de

TIPOS = {"titulo": "Título", "texto": "Texto", "botao": "Botão", "imagem": "Imagem", "divisor": "Divisor", "espaco": "Espaço"}
VARIAVEIS = [
    ("contato.nome", "Nome do contato"),
    ("contato.primeiro_nome", "Primeiro nome"),
    ("contato.empresa", "Empresa do contato"),
    ("contato.cargo", "Cargo"),
    ("contato.cidade", "Cidade"),
    ("remetente.nome", "Seu nome"),
    ("remetente.email", "Seu e-mail"),
    ("empresa.nome", "Nome da sua empresa"),
]
_VAR = re.compile(r"\{\{\s*([a-z_]+\.[a-z_]+)\s*(?:\|([^}]*))?\}\}")
_LINK_MD = re.compile(r"\[([^\]\n]{1,200})\]\(((?:https?://|mailto:)[^)\s]{1,800})\)")
_NEGRITO = re.compile(r"\*\*(.+?)\*\*")
_URL_OK = re.compile(r"^(https?://|mailto:)[^\s<>\"']{1,800}$", re.I)
_IMG_OK = re.compile(r"^(https://[^\s<>\"']{1,800}|/(uploads|empresas)/[A-Za-z0-9_./-]{1,200})$")
MAX_BLOCOS = 40


class BlocoInvalido(ValueError):
    pass


def validar_blocos(blocos) -> list[dict]:
    """Normaliza o que veio do editor. Levanta BlocoInvalido com mensagem para o usuário."""
    if not isinstance(blocos, list) or not blocos:
        raise BlocoInvalido("Adicione pelo menos um bloco ao e-mail.")
    if len(blocos) > MAX_BLOCOS:
        raise BlocoInvalido(f"No máximo {MAX_BLOCOS} blocos.")
    saida = []
    for i, b in enumerate(blocos, 1):
        if not isinstance(b, dict) or b.get("tipo") not in TIPOS:
            raise BlocoInvalido(f"Bloco {i}: tipo desconhecido.")
        t = b["tipo"]
        texto = str(b.get("texto") or "").strip()
        if t in ("titulo", "texto", "botao") and not texto:
            raise BlocoInvalido(f"Bloco {i} ({TIPOS[t]}): escreva o texto.")
        if len(texto) > (5000 if t == "texto" else 200):
            raise BlocoInvalido(f"Bloco {i} ({TIPOS[t]}): texto longo demais.")
        n = {"tipo": t}
        if t in ("titulo", "texto", "botao"):
            n["texto"] = texto
        if t == "botao":
            url = str(b.get("url") or "").strip()
            if not _URL_OK.match(url):
                raise BlocoInvalido(f"Bloco {i} (Botão): informe um endereço começando com https://")
            n["url"] = url
        if t == "imagem":
            url, link = str(b.get("url") or "").strip(), str(b.get("link") or "").strip()
            if not _IMG_OK.match(url):
                raise BlocoInvalido(f"Bloco {i} (Imagem): use um endereço https:// ou envie a imagem.")
            if link and not _URL_OK.match(link):
                raise BlocoInvalido(f"Bloco {i} (Imagem): o link precisa começar com https://")
            n.update(url=url, link=link, alt=str(b.get("alt") or "")[:150])
        saida.append(n)
    return saida


def links(blocos: list[dict]) -> list[str]:
    """Endereços clicáveis, na ordem em que aparecem (o índice vai no link rastreado)."""
    saida = []
    for b in blocos or []:
        if b.get("tipo") == "botao":
            saida.append(b["url"])
        elif b.get("tipo") == "imagem" and b.get("link"):
            saida.append(b["link"])
        elif b.get("tipo") == "texto":
            saida.extend(m.group(2) for m in _LINK_MD.finditer(b.get("texto", "")))
    return saida


@dataclass
class Destino:
    """Para quem é o e-mail e quem envia (preenche as variáveis)."""

    nome: str = ""
    empresa: str = ""
    cargo: str = ""
    cidade: str = ""
    remetente_nome: str = ""
    remetente_email: str = ""
    extra: dict = field(default_factory=dict)

    def valores(self, empresa) -> dict:
        primeiro = (self.nome or "").strip().split(" ")[0] if self.nome else ""
        return {"contato.nome": self.nome, "contato.primeiro_nome": primeiro, "contato.empresa": self.empresa,
                "contato.cargo": self.cargo, "contato.cidade": self.cidade, "remetente.nome": self.remetente_nome,
                "remetente.email": self.remetente_email, "empresa.nome": empresa.nome, **self.extra}


def preencher(texto: str, valores: dict) -> str:
    def troca(m):
        v = valores.get(m.group(1))
        return str(v) if v else (m.group(2) or "").strip()

    return _VAR.sub(troca, texto or "")


def url_base(empresa) -> str:
    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{settings.PUBLIC_PROTOCOL}://{empresa.dominio_propostas}"


def _absoluta(url: str, base: str) -> str:
    return f"{base}{url}" if url.startswith("/") else url


def _inline(texto: str, valores: dict, link_de) -> str:
    """Texto do usuário -> HTML seguro: escapa tudo e só então aplica **negrito** e [links](...)."""
    partes, pos = [], 0
    for m in _LINK_MD.finditer(texto):
        partes.append(_NEGRITO.sub(r"<strong>\1</strong>", escape(preencher(texto[pos:m.start()], valores))))
        partes.append(f'<a href="{escape(link_de(m.group(2)))}" style="color:inherit;text-decoration:underline">'
                      f"{escape(preencher(m.group(1), valores))}</a>")
        pos = m.end()
    partes.append(_NEGRITO.sub(r"<strong>\1</strong>", escape(preencher(texto[pos:], valores))))
    return "".join(partes).replace("\n", "<br>")


@dataclass
class Montado:
    assunto: str
    html: str
    texto: str


def montar(empresa, assunto: str, blocos: list[dict], destino: Destino, token: str | None = None,
           pre_cabecalho: str = "", endereco: str = "", rastrear: bool = True, previa: bool = False) -> Montado:
    """Gera assunto, HTML e texto. Com `token`, links e abertura passam pelo rastreio e o rodapé
    leva o descadastro; sem token (prévia, teste) os links vão direto. Na prévia do painel as
    imagens do próprio sistema ficam com endereço relativo (abrem em qualquer ambiente)."""
    tema = tema_de(empresa.tema)
    base = url_base(empresa)
    base_img = "" if previa else base
    valores = destino.valores(empresa)
    cor, destaque, fundo = tema["primaria"], tema["destaque"], tema["tinta"]
    todos = links(blocos)

    def link_de(url):
        if not token or not rastrear or url.startswith("mailto:"):
            return url
        try:
            return f"{base}/e/c/{token}/{todos.index(url)}"
        except ValueError:
            return url

    corpo, texto = [], []
    for b in blocos:
        t = b["tipo"]
        if t == "titulo":
            v = escape(preencher(b["texto"], valores))
            corpo.append(f'<h1 style="margin:0 0 16px;font-size:24px;line-height:1.3;color:{cor};font-weight:700">{v}</h1>')
            texto.append(preencher(b["texto"], valores).upper())
        elif t == "texto":
            for par in re.split(r"\n\s*\n", b["texto"]):
                corpo.append(f'<p style="margin:0 0 14px;font-size:15px;line-height:1.6;color:#1f2937">'
                             f"{_inline(par.strip(), valores, link_de)}</p>")
            texto.append(_LINK_MD.sub(r"\1 (\2)", _NEGRITO.sub(r"\1", preencher(b["texto"], valores))))
        elif t == "botao":
            v = escape(preencher(b["texto"], valores))
            corpo.append(f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:8px 0 20px"><tr>'
                         f'<td style="background:{destaque};border-radius:8px"><a href="{escape(link_de(b["url"]))}" '
                         f'style="display:inline-block;padding:13px 26px;font-size:15px;font-weight:700;color:{cor};'
                         f'text-decoration:none">{v}</a></td></tr></table>')
            texto.append(f'{preencher(b["texto"], valores)}: {b["url"]}')
        elif t == "imagem":
            img = (f'<img src="{escape(_absoluta(b["url"], base_img))}" alt="{escape(b.get("alt", ""))}" width="536" '
                   f'style="display:block;width:100%;max-width:536px;height:auto;border:0;border-radius:8px">')
            if b.get("link"):
                img = f'<a href="{escape(link_de(b["link"]))}">{img}</a>'
            corpo.append(f'<div style="margin:0 0 18px">{img}</div>')
        elif t == "divisor":
            corpo.append('<hr style="border:0;border-top:1px solid #e5e7eb;margin:22px 0">')
            texto.append("-" * 20)
        elif t == "espaco":
            corpo.append('<div style="height:20px;line-height:20px">&nbsp;</div>')

    assunto_final = preencher(assunto, valores)[:250]
    logo = next((x for x in (tema.get("logoClaro"), tema.get("logo")) if isinstance(x, str) and _IMG_OK.match(x)), "")
    cabeca = (f'<img src="{escape(_absoluta(logo, base_img))}" alt="{escape(empresa.nome)}" height="34" '
              f'style="display:block;height:34px;width:auto;border:0">' if logo else
              f'<span style="font-size:18px;font-weight:700;color:#fff">{escape(empresa.nome)}</span>')
    rodape = [escape(empresa.nome)]
    if endereco:
        rodape.append(escape(endereco))
    if token:
        rodape.append(f'<a href="{base}/e/sair/{token}" style="color:#6b7280">Não quero mais receber estes e-mails</a>')
        texto.append(f"\n--\nPara não receber mais: {base}/e/sair/{token}")
    pixel = f'<img src="{base}/e/a/{token}.gif" width="1" height="1" alt="" style="display:block;border:0">' \
        if token and rastrear else ""
    pre = escape(preencher(pre_cabecalho, valores))
    html = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(assunto_final)}</title></head>
<body style="margin:0;padding:0;background:{fundo};font-family:Arial,Helvetica,sans-serif">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{pre}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{fundo}"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;background:#ffffff;border-radius:12px;overflow:hidden">
<tr><td style="background:{cor};padding:18px 32px">{cabeca}</td></tr>
<tr><td style="padding:32px">{"".join(corpo)}</td></tr>
<tr><td style="padding:18px 32px;background:#f9fafb;font-size:12px;line-height:1.6;color:#6b7280">{"<br>".join(rodape)}</td></tr>
</table>{pixel}</td></tr></table></body></html>"""
    return Montado(assunto_final, html, "\n\n".join(x for x in texto if x).strip())


def _paragrafos_pessoais(texto: str, valores: dict, link_de) -> list[str]:
    return [f'<p style="margin:0 0 12px">{_inline(par.strip(), valores, link_de)}</p>'
            for par in re.split(r"\n\s*\n", texto) if par.strip()]


def montar_pessoal(empresa, assunto: str, blocos: list[dict], destino: Destino, assinatura: str | dict = "",
                   token: str | None = None, rastrear_cliques: bool = False, rastrear_aberturas: bool = False,
                   texto_saida: str = "", previa: bool = False) -> Montado:
    """E-mail com cara de escrito no Outlook: só texto, fonte padrão, sem cabeçalho, logo, cores, rodapé de
    marketing, pixel nem links trocados (salvo se a cadência pedir rastreio). Botão vira link no texto,
    título vira frase em negrito. É o formato que menos aciona filtro de spam em prospecção 1 a 1."""
    base = url_base(empresa)
    base_img = "" if previa else base
    valores = destino.valores(empresa)
    todos = links(blocos)

    def link_de(url):
        if not (token and rastrear_cliques) or url.startswith("mailto:"):
            return url
        try:
            return f"{base}/e/c/{token}/{todos.index(url)}"
        except ValueError:
            return url

    corpo, texto = [], []
    for b in blocos:
        t = b["tipo"]
        if t == "titulo":
            corpo.append(f'<p style="margin:0 0 12px"><b>{escape(preencher(b["texto"], valores))}</b></p>')
            texto.append(preencher(b["texto"], valores))
        elif t == "texto":
            corpo.extend(_paragrafos_pessoais(b["texto"], valores, link_de))
            texto.append(_LINK_MD.sub(r"\1 (\2)", _NEGRITO.sub(r"\1", preencher(b["texto"], valores))))
        elif t == "botao":
            corpo.append(f'<p style="margin:0 0 12px"><a href="{escape(link_de(b["url"]))}">'
                         f'{escape(preencher(b["texto"], valores))}</a></p>')
            texto.append(f'{preencher(b["texto"], valores)}: {b["url"]}')
        elif t == "imagem":
            img = (f'<img src="{escape(_absoluta(b["url"], base_img))}" alt="{escape(b.get("alt", ""))}" '
                   f'style="max-width:100%;height:auto;border:0">')
            if b.get("link"):
                img = f'<a href="{escape(link_de(b["link"]))}">{img}</a>'
            corpo.append(f'<p style="margin:0 0 12px">{img}</p>')
        elif t == "divisor":
            corpo.append("<p style=\"margin:0 0 12px\">&nbsp;</p>")
    if isinstance(assinatura, dict):
        from marketing import assinatura as visual

        corpo.append(visual.html(assinatura, base_img))
        texto.append("--\n" + visual.texto(assinatura))
    elif assinatura.strip():
        corpo.append('<div style="margin-top:16px">' + "".join(_paragrafos_pessoais(assinatura, valores, lambda u: u))
                     + "</div>")
        texto.append("--\n" + _LINK_MD.sub(r"\1 (\2)", _NEGRITO.sub(r"\1", preencher(assinatura, valores))))
    if texto_saida.strip():
        corpo.append(f'<p style="margin:16px 0 0;font-size:9pt;color:#777777">{escape(texto_saida)}</p>')
        texto.append(texto_saida)
    pixel = f'<img src="{base}/e/a/{token}.gif" width="1" height="1" alt="">' if token and rastrear_aberturas else ""
    html = ('<html><head><meta charset="utf-8"></head><body>'
            '<div style="font-family:Calibri,Aptos,Arial,sans-serif;font-size:11pt;color:#000000;line-height:1.4">'
            + "".join(corpo) + "</div>" + pixel + "</body></html>")
    return Montado(preencher(assunto, valores)[:250], html, "\n\n".join(x for x in texto if x).strip())
