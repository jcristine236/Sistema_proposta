"""Campos personalizados: definição (criada pela empresa) e validação dos valores.

Os valores ficam no JSON `campos` do registro ({chave: valor}). O mesmo código serve
para pessoas, empresas clientes e negócios do Comercial (entidade "negocio").
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.utils.text import slugify

from contatos.models import CampoPersonalizado, TipoCampo
from propostas.regras.documentos import email_valido

MAX_TEXTO = 500
MAX_TEXTO_LONGO = 5000
MAX_OPCOES = 50


def definicoes(empresa, entidade: str, funil_id: str | None = None) -> list[CampoPersonalizado]:
    """Campos ativos da entidade. Para negócios, os gerais mais os do funil."""
    q = Q(empresa=empresa, entidade=entidade, ativo=True)
    q &= Q(funil_id__isnull=True) | Q(funil_id=funil_id) if funil_id else Q(funil_id__isnull=True)
    return list(CampoPersonalizado.objects.filter(q))


def nova_chave(rotulo: str, existentes: set[str]) -> str:
    base = (slugify(rotulo)[:34] or "campo").replace("-", "_")
    chave, n = base, 2
    while chave in existentes:
        chave, n = f"{base}_{n}", n + 1
    return chave


def ler_opcoes(texto: str) -> list[str]:
    """Uma opção por linha (ou separadas por vírgula), sem repetir."""
    vistas, opcoes = set(), []
    for o in re.split(r"[\n,;]", texto or ""):
        o = o.strip()[:80]
        if o and o.lower() not in vistas:
            vistas.add(o.lower())
            opcoes.append(o)
    return opcoes[:MAX_OPCOES]


def _converter(campo: CampoPersonalizado, bruto):
    """Valor limpo ou ValueError com a mensagem para o usuário."""
    t = campo.tipo
    if t == TipoCampo.BOOL:
        return bruto in (True, "1", "on", "true", "sim")
    if t == TipoCampo.MULTI:
        lista = bruto if isinstance(bruto, list) else [bruto]
        return [o for o in campo.opcoes if o in lista]
    v = (bruto or "").strip() if isinstance(bruto, str) else ("" if bruto is None else str(bruto))
    if not v:
        return None
    if t == TipoCampo.TEXTO_LONGO:
        return v[:MAX_TEXTO_LONGO]
    if t in (TipoCampo.NUMERO, TipoCampo.MOEDA):
        normal = v.replace("R$", "").replace(" ", "")
        if "," in normal or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", normal):
            normal = normal.replace(".", "").replace(",", ".")  # formato brasileiro: 1.250,50
        try:
            n = Decimal(normal)
        except InvalidOperation:
            raise ValueError(f"{campo.rotulo}: informe um número.")
        if not n.is_finite() or abs(n) >= Decimal("1e13"):
            raise ValueError(f"{campo.rotulo}: número fora do limite.")
        return float(n.quantize(Decimal("0.01"))) if t == TipoCampo.MOEDA else float(n)
    if t == TipoCampo.DATA:
        try:
            return date.fromisoformat(v[:10]).isoformat()
        except ValueError:
            raise ValueError(f"{campo.rotulo}: data inválida.")
    if t == TipoCampo.SELECT:
        if v not in campo.opcoes:
            raise ValueError(f"{campo.rotulo}: escolha uma das opções.")
        return v
    if t == TipoCampo.EMAIL and not email_valido(v):
        raise ValueError(f"{campo.rotulo}: e-mail inválido.")
    if t == TipoCampo.URL:
        if not re.match(r"^https?://", v, re.I):
            v = "https://" + v
        if not re.fullmatch(r"https?://[^\s<>\"']+\.[^\s<>\"']+", v, re.I):
            raise ValueError(f"{campo.rotulo}: link inválido.")
    if t == TipoCampo.TELEFONE:
        v = re.sub(r"[^\d+]", "", v)[:20]
    return v[:MAX_TEXTO]


def validar(defs: list[CampoPersonalizado], entrada, atuais: dict | None = None) -> tuple[dict, str | None]:
    """Lê os campos do formulário (POST com nomes `campo_<chave>`) ou de um dict.

    Devolve (valores, erro). Valores de campos desativados que já existiam são mantidos.
    """
    valores = dict(atuais or {})
    pega_lista = getattr(entrada, "getlist", None)
    for c in defs:
        nome = f"campo_{c.chave}"
        if c.tipo == TipoCampo.MULTI and pega_lista:
            bruto = pega_lista(nome)
        elif c.tipo == TipoCampo.BOOL and pega_lista:
            bruto = entrada.get(nome)
        else:
            bruto = entrada.get(nome, entrada.get(c.chave) if not pega_lista else None)
        try:
            v = _converter(c, bruto)
        except ValueError as e:
            return valores, str(e)
        if c.obrigatorio and v in (None, "", []):
            return valores, f"Preencha o campo {c.rotulo}."
        if v in (None, "", []):
            valores.pop(c.chave, None)
        else:
            valores[c.chave] = v
    return valores, None


def para_exibir(defs: list[CampoPersonalizado], valores: dict) -> list[dict]:
    """Lista para templates: rótulo, valor formatado e dados do input."""
    saida = []
    for c in defs:
        v = (valores or {}).get(c.chave)
        if c.tipo == TipoCampo.BOOL:
            texto = "Sim" if v else "Não"
        elif c.tipo == TipoCampo.MULTI:
            texto = ", ".join(v or [])
        elif c.tipo == TipoCampo.DATA and v:
            texto = "/".join(reversed(v.split("-")))
        elif c.tipo == TipoCampo.MOEDA and v is not None:
            texto = "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        else:
            texto = "" if v is None else str(v)
        saida.append({"campo": c, "valor": v, "texto": texto, "nome": f"campo_{c.chave}"})
    return saida
