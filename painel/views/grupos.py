"""Grupos (equipes) da empresa: quem está em cada um, quem lidera e as permissões que o grupo soma aos membros.

O grupo também define quem é "da equipe" para quem tem esse escopo de visibilidade. Ninguém concede ao grupo
mais do que tem, nem mexe num grupo que dá mais poder do que o seu.
"""

import re

from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from nucleo.models import Equipe, Usuario
from nucleo.permissoes import (ESCOPOS, MODULOS, NOMES_ACOES, efetivas, escopo_nas_permissoes, ler_permissoes, pode,
                               sanitizar_permissoes)
from painel.views.usuarios import ACOES_MATRIZ, _limitar_ao_concedente, contidas

_COR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _usuarios(empresa):
    return list(Usuario.objects.filter(Q(membros__empresa=empresa) | Q(todas_empresas=True), ativo=True,
                                       super_admin=False).distinct().order_by("nome"))


def _gerenciavel(eu, g: Equipe) -> bool:
    return eu.super_admin or contidas(ler_permissoes(g.permissoes), efetivas(eu))


def _resumo(p: dict) -> list[str]:
    return [MODULOS[m]["nome"] for m in MODULOS if p["modulos"].get(m)]


@exige_sessao("usuarios")
def lista(request):
    grupos = list(Equipe.objects.filter(empresa=request.empresa).prefetch_related("membros").select_related("lider"))
    for g in grupos:
        g.resumo = _resumo(ler_permissoes(g.permissoes))
    return render(request, "painel/cadastros/grupos.html", {
        "grupos": grupos, "pode_editar": pode(request.usuario, "usuarios", "editar"),
        "ok": request.session.pop("grupos_ok", "")})


@exige_sessao("usuarios", "editar")
def editar(request, gid):
    eu, empresa = request.usuario, request.empresa
    g = Equipe(empresa=empresa) if gid == "novo" else Equipe.objects.filter(empresa=empresa, id=gid).first()
    if g is None:
        raise Http404
    if not g._state.adding and not _gerenciavel(eu, g):
        request.session["grupos_ok"] = "Este grupo dá permissões que você não tem: só quem tem esse acesso pode alterá-lo."
        return redirect("/admin/grupos")
    usuarios = _usuarios(empresa)
    erro = ""
    if request.method == "POST":
        nome = " ".join((request.POST.get("nome") or "").split())[:80]
        cor = request.POST.get("cor") or ""
        ids = set(request.POST.getlist("membros"))
        validos = {u.id: u for u in usuarios}
        membros = [validos[i] for i in ids if i in validos]
        lider = validos.get(request.POST.get("lider") or "")
        entrada = {"modulos": {}, "escopo": {}}
        for m, info in MODULOS.items():
            acoes = {a: True for a in info["acoes"] if request.POST.get(f"p:{m}:{a}")}
            if acoes:
                entrada["modulos"][m] = acoes
            if info["escopo"] and request.POST.get(f"e:{m}") in ESCOPOS:
                entrada["escopo"][m] = request.POST.get(f"e:{m}")
        if entrada["escopo"].get("propostas") == "todos":
            entrada["propostasDeTodos"] = True
        permissoes = _limitar_ao_concedente(sanitizar_permissoes(entrada), eu)
        if not permissoes["modulos"]:
            permissoes = {}
        if not nome:
            erro = "Dê um nome ao grupo."
        elif Equipe.objects.filter(empresa=empresa, nome__iexact=nome).exclude(pk=g.pk).exists():
            erro = "Já existe um grupo com esse nome."
        else:
            novo = g._state.adding
            g.nome, g.descricao = nome, " ".join((request.POST.get("descricao") or "").split())[:200]
            g.cor = cor if _COR.match(cor) else "#2563eb"
            g.lider = lider
            if lider and lider not in membros:
                membros.append(g.lider)
            g.permissoes = permissoes
            g.save()
            g.membros.set(membros)
            auditar(request, usuario=eu, empresa_id=empresa.id, acao="CRIAR" if novo else "EDITAR", entidade="Grupo",
                    entidade_id=str(g.pk), descricao=f"{g.nome}: {len(membros)} membro(s), "
                                                     f"permissões: {', '.join(_resumo(ler_permissoes(permissoes))) or 'nenhuma'}")
            request.session["grupos_ok"] = f"Grupo “{g.nome}” salvo."
            return redirect("/admin/grupos")
    p = ler_permissoes(g.permissoes)
    meu = efetivas(eu)
    matriz = [{"chave": m, "nome": info["nome"], "celulas": [
        {"acao": a, "existe": a in info["acoes"], "marcado": bool((p["modulos"].get(m) or {}).get(a)),
         "pode": eu.super_admin or bool((meu["modulos"].get(m) or {}).get(a))} for a in ACOES_MATRIZ]}
        for m, info in MODULOS.items()]
    escopos = [{"chave": m, "nome": info["nome"], "valor": escopo_nas_permissoes(p, m) if p["modulos"].get(m) else ""}
               for m, info in MODULOS.items() if info["escopo"]]
    membros = set(g.membros.values_list("id", flat=True)) if not g._state.adding else set()
    return render(request, "painel/cadastros/grupo.html", {
        "g": g, "novo": g._state.adding, "usuarios": usuarios, "membros": membros, "matriz": matriz, "escopos": escopos,
        "opcoes_escopo": ESCOPOS, "acoes": [NOMES_ACOES[a] for a in ACOES_MATRIZ], "erro": erro})


@exige_sessao("usuarios", "editar")
@require_POST
def excluir(request, gid):
    g = Equipe.objects.filter(empresa=request.empresa, id=gid).first()
    if g is None:
        raise Http404
    if _gerenciavel(request.usuario, g):
        auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXCLUIR", entidade="Grupo",
                entidade_id=str(g.pk), descricao=g.nome)
        g.delete()
        request.session["grupos_ok"] = "Grupo excluído."
    return redirect("/admin/grupos")
