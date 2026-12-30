"""Assistente de primeiros passos (lista completa) e as ações de marcar e esconder o cartão."""

from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from nucleo import primeiros_passos as pp
from nucleo.auth import exige_sessao


def _voltar(request, padrao="/admin/primeiros-passos"):
    destino = request.POST.get("voltar") or padrao
    return redirect(destino if destino.startswith("/admin") and "//" not in destino else padrao)


@exige_sessao()
def primeiros_passos(request):
    passos = pp.lista(request)
    resolvidos = sum(1 for p in passos if p["situacao"] != pp.PENDENTE)
    return render(request, "painel/primeiros_passos.html", {
        "passos": passos, "resolvidos": resolvidos, "total": len(passos),
        "pct": round(100 * resolvidos / len(passos)) if passos else 100,
        "oculto": request.usuario.id in (request.empresa.primeiros_passos or {}).get("ocultos", []),
    })


@require_POST
@exige_sessao()
def marcar(request):
    acao = request.POST.get("acao")
    situacao = {"feito": pp.FEITO, "pular": pp.PULADO, "desfazer": None}.get(acao, "x")
    if situacao == "x" or not pp.marcar(request, request.POST.get("chave", ""), situacao):
        raise Http404
    return _voltar(request)


@require_POST
@exige_sessao()
def ocultar(request):
    pp.ocultar(request, request.POST.get("mostrar") != "1")
    return _voltar(request, "/admin")
