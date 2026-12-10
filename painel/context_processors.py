"""Dados da casca do painel (lateral, tema) — src/app/admin/layout.tsx e Lateral.tsx."""

import re

from nucleo.modulos import itens_menu, ligado
from nucleo.permissoes import pode
from nucleo.tema import tema_de, variaveis_css

_PROPOSTA_INTERNA = re.compile(r"^/admin/propostas/(?!nova)")


def _ativo(item, path: str) -> bool:
    if item.ativo_exato:
        return path == item.href
    if item.href == "/admin/propostas":
        return path == item.href or bool(_PROPOSTA_INTERNA.match(path))
    prefixo = item.ativo_prefixo or item.href
    return path == prefixo or path.startswith(prefixo + "/")


def _visivel(usuario, empresa, modulo, item) -> bool:
    if item.permissao == "super":
        return usuario.super_admin
    if usuario.trocar_senha:
        return item.permissao is None
    if not ligado(empresa, modulo.chave):
        return False
    if item.permissao is None:
        return True
    return pode(usuario, item.permissao, item.acao)


def montar_menu(usuario, path: str, empresa=None) -> list[dict]:
    """Itens do menu lateral: módulos registrados, ligados na empresa e permitidos ao usuário."""
    itens = [
        {"g": item.grupo, "href": item.href, "rotulo": item.rotulo, "icone": item.icone, "on": _ativo(item, path)}
        for modulo, item in itens_menu()
        if _visivel(usuario, empresa, modulo, item)
    ]
    anterior = None
    for item in itens:
        item["cabecalho"] = item["g"] if item["g"] and item["g"] != anterior else None
        anterior = item["g"]
    return itens


def painel(request):
    empresa = getattr(request, "empresa", None)
    usuario = getattr(request, "usuario", None)
    if empresa is None or usuario is None:
        return {}
    tema = tema_de(empresa.tema)
    return {
        "usuario": usuario,
        "empresa": empresa,
        "empresas": request.empresas,
        "tema": tema,
        "estilo_tema": variaveis_css(tema),
        "menu": montar_menu(usuario, request.path, empresa),
    }
