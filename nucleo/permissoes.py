"""Permissões por módulo e ação (src/lib/permissoes.ts). Guardadas em Usuario.permissoes.

Superadmin ignora tudo isto e acessa todos os módulos de todas as empresas.
"""

import json

# Preenchido pelos módulos registrados (nucleo/modulos.py): {chave: {"nome", "acoes", "escopo"}}
MODULOS: dict[str, dict] = {}
NOMES_ACOES = {"ver": "Ver", "criar": "Criar", "editar": "Editar", "excluir": "Excluir"}
# Lista viva (mesmo objeto) com as chaves de MODULOS, na ordem de exibição
TODOS: list[str] = []
ESCOPOS = {"proprios": "Só os próprios", "equipe": "Da equipe", "todos": "Todos"}
_ORDEM: dict[str, tuple] = {}

# Perfis prontos para preencher as permissões rapidamente (ordem da tela). Cada módulo
# registrado acrescenta as permissões dele (ver Modulo.perfis).
PERFIS = {
    "administrador": {
        "nome": "Administrador",
        "descricao": "Tudo nas empresas que acessa, inclusive usuários.",
        "permissoes": {"modulos": {}, "propostasDeTodos": True},
    },
    "gerente": {
        "nome": "Gerente comercial",
        "descricao": "Propostas e negócios de todo o time, modelos, catálogo e clientes.",
        "permissoes": {"modulos": {}, "propostasDeTodos": True},
    },
    "vendedor": {
        "nome": "Vendedor",
        "descricao": "Cria e acompanha as próprias propostas e negócios.",
        "permissoes": {"modulos": {}, "propostasDeTodos": False},
    },
    "leitura": {
        "nome": "Somente leitura",
        "descricao": "Visualiza tudo, sem alterar.",
        "permissoes": {"modulos": {}, "propostasDeTodos": True},
    },
}


def registrar_permissao(chave: str, p, modulo) -> None:
    MODULOS[chave] = {"nome": p.nome, "acoes": list(p.acoes), "escopo": bool(p.escopo)}
    _ORDEM[chave] = (modulo.ordem, len(_ORDEM))
    ordenadas = sorted(MODULOS, key=lambda k: _ORDEM[k])
    itens = {k: MODULOS[k] for k in ordenadas}
    MODULOS.clear()
    MODULOS.update(itens)
    TODOS[:] = ordenadas


def aplicar_perfis(modulo) -> None:
    """Acrescenta aos perfis prontos as permissões que o módulo define para cada um."""
    for perfil_id, por_chave in modulo.perfis.items():
        alvo = PERFIS[perfil_id]["permissoes"]
        for chave, acoes in por_chave.items():
            todas = MODULOS[chave]["acoes"]
            lista = todas if acoes == "*" else [a for a in todas if a in acoes]
            if lista:
                alvo["modulos"][chave] = {a: True for a in lista}
    for perfil_id, escopo in modulo.escopo_perfis.items():
        alvo = PERFIS[perfil_id]["permissoes"]
        for chave, p in modulo.permissoes.items():
            if p.escopo and chave != "propostas" and chave in alvo["modulos"]:
                alvo.setdefault("escopo", {})[chave] = escopo


def ler_permissoes(valor) -> dict:
    p = valor if isinstance(valor, dict) else {}
    lido = {"modulos": p.get("modulos") or {}, "propostasDeTodos": bool(p.get("propostasDeTodos"))}
    escopo = {k: v for k, v in (p.get("escopo") or {}).items() if v in ESCOPOS} if isinstance(p.get("escopo"), dict) else {}
    if escopo:
        lido["escopo"] = escopo
    return lido


def combinar(*lista: dict) -> dict:
    """Soma de permissões (já lidas): ações de qualquer uma e o escopo mais amplo."""
    saida = {"modulos": {}, "propostasDeTodos": False}
    escopo = {}
    for p in lista:
        for m, acoes in p["modulos"].items():
            alvo = saida["modulos"].setdefault(m, {})
            alvo.update({a: True for a, v in (acoes or {}).items() if v})
        saida["propostasDeTodos"] = saida["propostasDeTodos"] or p["propostasDeTodos"]
        for m, v in (p.get("escopo") or {}).items():
            if NIVEL_ESCOPO.get(v, 0) > NIVEL_ESCOPO.get(escopo.get(m, "proprios"), 0):
                escopo[m] = v
    if escopo:
        saida["escopo"] = escopo
    return saida


def efetivas(usuario) -> dict:
    """As do usuário somadas às dos grupos dele na empresa ativa (preenchidas no login da requisição)."""
    p = ler_permissoes(usuario.permissoes)
    extra = getattr(usuario, "_permissoes_grupos", None)
    return combinar(p, extra) if extra else p


def pode(usuario, modulo: str, acao: str = "ver") -> bool:
    if usuario.super_admin:
        return True
    return bool((efetivas(usuario)["modulos"].get(modulo) or {}).get(acao))


def ve_propostas_de_todos(usuario) -> bool:
    return escopo_de(usuario, "propostas") == "todos"


NIVEL_ESCOPO = {"proprios": 0, "equipe": 1, "todos": 2}


def escopo_de(usuario, chave: str) -> str:
    """Quais registros o usuário vê no módulo: "proprios", "equipe" ou "todos"."""
    if usuario.super_admin:
        return "todos"
    return escopo_nas_permissoes(efetivas(usuario), chave)


def escopo_nas_permissoes(p: dict, chave: str) -> str:
    """Propostas guardam o legado `propostasDeTodos`; "equipe" vem de `escopo["propostas"]`."""
    if chave == "propostas":
        if p["propostasDeTodos"]:
            return "todos"
        return "equipe" if p.get("escopo", {}).get("propostas") == "equipe" else "proprios"
    return p.get("escopo", {}).get(chave, "proprios")


def sanitizar_permissoes(p: dict) -> dict:
    """Normaliza permissões vindas de formulário (só módulos/ações conhecidos)."""
    entrada = (p or {}).get("modulos") or {}
    modulos = {}
    for m in TODOS:
        acoes = {a: True for a in MODULOS[m]["acoes"] if (entrada.get(m) or {}).get(a)}
        if acoes:
            # Qualquer ação implica poder ver o módulo
            modulos[m] = {"ver": True, **acoes}
    resultado = {"modulos": modulos, "propostasDeTodos": bool((p or {}).get("propostasDeTodos"))}
    pedido = (p or {}).get("escopo") if isinstance((p or {}).get("escopo"), dict) else {}
    escopo = {m: v for m, v in pedido.items() if m in modulos and MODULOS[m].get("escopo") and v in ESCOPOS}
    if resultado["propostasDeTodos"]:
        escopo.pop("propostas", None)
    if escopo:
        resultado["escopo"] = escopo
    return resultado


def _canonico(p) -> str:
    return json.dumps(p, sort_keys=True)


def perfil_de(usuario) -> str:
    """Nome do perfil cujas permissões são idênticas às do usuário."""
    if usuario.super_admin:
        return "Superadministrador"
    atual = _canonico(ler_permissoes(usuario.permissoes))
    for perfil in PERFIS.values():
        if _canonico(perfil["permissoes"]) == atual:
            return perfil["nome"]
    return "Personalizado"
