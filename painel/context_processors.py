"""Dados da casca do painel (lateral, tema) — src/app/admin/layout.tsx e Lateral.tsx."""

import re

from nucleo.modulos import DEPARTAMENTOS, SECOES, itens_menu, ligado
from nucleo.permissoes import pode
from nucleo.tema import tema_de, variaveis_css

_PROPOSTA_INTERNA = re.compile(r"^/admin/propostas/(?!nova|painel)")


def _casa(item, path: str) -> int:
    """Quanto o caminho combina com o item (0 = não é ele). O mais específico vence."""
    if "?" in item.href or "#" in item.href:
        return 0  # atalhos de ação (ex.: "Novo contato") nunca ficam marcados
    if item.ativo_exato:
        return 1000 if path == item.href else 0
    if item.href == "/admin/propostas":
        return 100 if path == item.href or _PROPOSTA_INTERNA.match(path) else 0
    prefixo = item.ativo_prefixo or item.href
    return len(prefixo) if path == prefixo or path.startswith(prefixo + "/") else 0


def _visivel(usuario, empresa, modulo, item) -> bool:
    if item.permissao == "super":
        return usuario.super_admin
    if item.permissao == "staff":
        from nucleo.plataforma import eh_staff

        return eh_staff(usuario)
    if usuario.trocar_senha:  # até trocar a senha, só a própria conta
        return item.permissao is None and item.href == "/admin/conta"
    if not ligado(empresa, modulo.chave):
        return False
    if item.permissao is None:
        return True
    return pode(usuario, item.permissao, item.acao)


def itens_visiveis(usuario, path: str, empresa=None) -> list[dict]:
    """Itens que o usuário pode ver, na ordem, com o item da página atual marcado."""
    itens = []
    for modulo, item in itens_menu():
        if _visivel(usuario, empresa, modulo, item):
            itens.append({"href": item.href, "rotulo": item.rotulo, "icone": item.icone, "depto": item.departamento,
                          "secao": item.secao, "padrao": item.favorito_padrao, "casa": _casa(item, path), "on": False})
    melhor = max(itens, key=lambda i: i["casa"], default=None)
    if melhor and melhor["casa"]:
        melhor["on"] = True
    return itens


def montar_menu(usuario, path: str, empresa=None) -> dict:
    """Menu por departamentos: cada um com as seções Cadastro, Ações, Relatórios (ou as próprias)."""
    itens = itens_visiveis(usuario, path, empresa)
    escolhidos = usuario.favoritos if isinstance(usuario.favoritos, list) else None
    por_href = {i["href"]: i for i in itens}
    if escolhidos is None:
        favoritos = [i for i in itens if i["padrao"]]
    else:
        favoritos = [por_href[h] for h in escolhidos if h in por_href]
    marcados = {i["href"] for i in favoritos}
    for i in itens:
        i["fav"] = i["href"] in marcados

    departamentos = []
    for d in DEPARTAMENTOS:
        if d.chave == "favoritos":
            departamentos.append({"chave": d.chave, "rotulo": d.rotulo, "icone": d.icone, "on": False,
                                  "secoes": [], "itens": favoritos, "em_breve": []})
            continue
        doxs = [i for i in itens if i["depto"] == d.chave]
        if not doxs and not (d.em_breve and not usuario.trocar_senha):
            continue
        ordem = list(SECOES) + [x for x in dict.fromkeys(i["secao"] for i in doxs) if x not in SECOES]
        secoes = [{"chave": k, "rotulo": SECOES.get(k, k), "itens": [i for i in doxs if i["secao"] == k]} for k in ordem]
        secoes = [s for s in secoes if s["itens"]]
        for s in secoes:
            s["aberta"] = any(i["on"] for i in s["itens"])
        painel_href = f"/admin/{d.chave}/painel"
        departamentos.append({"chave": d.chave, "rotulo": d.rotulo, "icone": d.icone, "on": any(i["on"] for i in doxs),
                              "secoes": secoes, "itens": doxs, "em_breve": d.em_breve,
                              # clicar no departamento abre o painel resumido dele, quando o usuário pode vê-lo
                              "painel": painel_href if any(i["href"] == painel_href for i in doxs) else ""})
    return {"departamentos": departamentos, "favoritos": favoritos, "inicio_on": path == "/admin"}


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
