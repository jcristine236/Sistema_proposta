"""Campos do contrato por tipo de proposta (Modelo.contrato).

Cada modelo define quais dados o cliente preenche no aceite para o contrato do
D4Sign. Aqui ficam o catálogo de tipos de campo, a validação e a limpeza dos
valores enviados. O cofre e o signatário continuam em Empresa.d4sign; o template
e os campos ficam em Modelo.contrato = { template, campos: [...] }.
"""

from __future__ import annotations

from propostas.regras.documentos import (
    cnpj_valido,
    email_valido,
    formatar_cnpj,
    formatar_telefone,
    telefone_valido,
)

# tipo -> (rótulo do tipo, limite de caracteres)
TIPOS_CAMPO_CONTRATO = [
    {"tipo": "texto", "nome": "Texto", "max": 200},
    {"tipo": "textoLongo", "nome": "Texto longo", "max": 1000},
    {"tipo": "email", "nome": "E-mail", "max": 160},
    {"tipo": "cnpj", "nome": "CNPJ", "max": 20},
    {"tipo": "telefone", "nome": "Telefone/WhatsApp", "max": 20},
    {"tipo": "numero", "nome": "Número", "max": 20},
    {"tipo": "data", "nome": "Data", "max": 20},
]
_MAX = {t["tipo"]: t["max"] for t in TIPOS_CAMPO_CONTRATO}


def campos_do_modelo(contrato: dict | None) -> list[dict]:
    """Lista de campos do contrato declarada no modelo (normalizada)."""
    cont = contrato or {}
    out = []
    for c in cont.get("campos") or []:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        out.append({
            "id": str(c["id"]),
            "rotulo": str(c.get("rotulo") or c["id"]),
            "tipo": c["tipo"] if c.get("tipo") in _MAX else "texto",
            "obrigatorio": bool(c.get("obrigatorio", True)),
        })
    return out


def tem_contrato(contrato: dict | None) -> bool:
    """True quando o modelo tem template do D4Sign configurado."""
    return bool((contrato or {}).get("template"))


def validar(campos: list[dict], valores: dict) -> list[str]:
    """Mensagens de erro de preenchimento do contrato (lista vazia = ok)."""
    erros = []
    for c in campos:
        v = str((valores or {}).get(c["id"]) or "").strip()
        if not v:
            if c["obrigatorio"]:
                erros.append(f'Preencha "{c["rotulo"]}".')
            continue
        if len(v) > _MAX[c["tipo"]]:
            erros.append(f'"{c["rotulo"]}" é muito longo.')
        elif c["tipo"] == "email" and not email_valido(v):
            erros.append(f'"{c["rotulo"]}": e-mail inválido.')
        elif c["tipo"] == "cnpj" and not cnpj_valido(v):
            erros.append(f'"{c["rotulo"]}": CNPJ inválido.')
        elif c["tipo"] == "telefone" and not telefone_valido(v):
            erros.append(f'"{c["rotulo"]}": informe DDD + número.')
    return erros


def limpar(campos: list[dict], valores: dict) -> dict:
    """Valores normalizados (CNPJ/telefone formatados, e-mail em minúsculas)."""
    out = {}
    for c in campos:
        v = str((valores or {}).get(c["id"]) or "").strip()
        if not v:
            continue
        if c["tipo"] == "cnpj":
            v = formatar_cnpj(v)
        elif c["tipo"] == "telefone":
            v = formatar_telefone(v)
        elif c["tipo"] == "email":
            v = v.lower()
        out[c["id"]] = v
    return out


def email_do_cliente(campos: list[dict], valores: dict) -> str:
    """Primeiro campo de e-mail preenchido (para cadastrar o signatário)."""
    for c in campos:
        if c["tipo"] == "email":
            v = str((valores or {}).get(c["id"]) or "").strip().lower()
            if v:
                return v
    return ""
