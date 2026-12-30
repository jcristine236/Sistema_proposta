"""Assistente de primeiros passos: o que falta configurar para a empresa (e o usuário) começar a usar o CRM.

Os passos vêm dos módulos (`Modulo.passos`). Só aparecem os dos módulos ligados e que o usuário pode fazer.
"""

import logging

from django.db import transaction

from nucleo.auth import pode_agir
from nucleo.modulos import REGISTRO, ligado

log = logging.getLogger(__name__)

FEITO, PULADO, PENDENTE = "feito", "pulado", "pendente"


def _chave(passo, usuario) -> str:
    return f"{passo.chave}:{usuario.id}" if passo.pessoal else passo.chave


def _passos_visiveis(request):
    empresa = request.empresa
    for m in sorted(REGISTRO.values(), key=lambda m: m.ordem):
        if not m.passos or not ligado(empresa, m.chave):
            continue
        for p in m.passos:
            if p.permissao and not pode_agir(request, p.permissao, p.acao):
                continue
            yield p


def lista(request) -> list[dict]:
    empresa, eu = request.empresa, request.usuario
    marcados = (empresa.primeiros_passos or {}).get("marcados", {})
    saida = []
    for p in sorted(_passos_visiveis(request), key=lambda p: p.ordem):
        situacao = marcados.get(_chave(p, eu))
        automatico = False
        if p.feito is not None:
            try:
                automatico = bool(p.feito(empresa, eu))
            except Exception:  # um módulo com problema não derruba o Início
                log.exception("primeiros passos: falha ao checar %s", p.chave)
        if automatico:
            situacao = FEITO
        saida.append({"chave": p.chave, "titulo": p.titulo, "porque": p.porque, "botao": p.botao,
                      "href": p.href(empresa) if callable(p.href) else p.href, "pessoal": p.pessoal,
                      "situacao": situacao or PENDENTE, "automatico": automatico,
                      "manual": p.feito is None})
    return saida


def resumo(request, passos=None) -> dict | None:
    """Para o cartão do Início e do Meu dia. None = nada a mostrar (tudo pronto ou escondido)."""
    if request.usuario.id in (request.empresa.primeiros_passos or {}).get("ocultos", []):
        return None
    passos = lista(request) if passos is None else passos
    pendentes = [p for p in passos if p["situacao"] == PENDENTE]
    if not pendentes:
        return None
    resolvidos = len(passos) - len(pendentes)
    return {"total": len(passos), "resolvidos": resolvidos, "pct": round(100 * resolvidos / len(passos)),
            "proximos": pendentes[:3], "faltam": len(pendentes)}


def _alterar(empresa, funcao):
    from nucleo.models import Empresa

    with transaction.atomic():
        e = Empresa.objects.select_for_update().get(pk=empresa.pk)
        dados = dict(e.primeiros_passos or {})
        funcao(dados)
        e.primeiros_passos = dados
        e.save(update_fields=["primeiros_passos"])
    empresa.primeiros_passos = dados


def marcar(request, chave: str, situacao: str | None) -> bool:
    """Marca um passo como feito/pulado (situacao) ou volta a pendente (None). False se o passo não é do usuário."""
    passo = next((p for p in _passos_visiveis(request) if p.chave == chave), None)
    if passo is None or situacao not in (FEITO, PULADO, None):
        return False
    k = _chave(passo, request.usuario)

    def aplicar(d):
        m = dict(d.get("marcados") or {})
        if situacao:
            m[k] = situacao
        else:
            m.pop(k, None)
        d["marcados"] = m

    _alterar(request.empresa, aplicar)
    return True


def ocultar(request, ocultar_: bool) -> None:
    uid = request.usuario.id

    def aplicar(d):
        ids = [i for i in (d.get("ocultos") or []) if i != uid]
        d["ocultos"] = ids + [uid] if ocultar_ else ids

    _alterar(request.empresa, aplicar)
