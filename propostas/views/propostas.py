"""Propostas: lista e escolha de modelo. Os indicadores ficam em propostas/indicadores.py."""

import re
from urllib.parse import urlencode

from django.db.models import Prefetch, Q
from django.shortcuts import redirect, render

from nucleo.auth import exige_sessao, filtro_propostas
from nucleo.formato import brl, duracao
from nucleo.permissoes import pode
from propostas.models import Modelo, Proposta, StatusProposta, Visualizacao

STATUS = dict(StatusProposta.choices)
EVENTOS = {
    "CRIADA": "Proposta criada",
    "ABERTA": "Cliente abriu a proposta",
    "REABERTA": "Cliente voltou à proposta",
    "ACEITA": "Proposta aceita",
    "RECUSADA": "Proposta recusada",
    "COMENTARIO": "Novo comentário",
    "EDITADA": "Proposta editada",
    "CONTRATO_ENVIADO": "Contrato enviado para assinatura (D4Sign)",
    "CONTRATO_ASSINADO": "Contrato assinado (D4Sign)",
    "CONTRATO_CANCELADO": "Contrato cancelado (D4Sign)",
}


@exige_sessao("propostas")
def lista(request):
    status = request.GET.get("status") or ""
    busca = (request.GET.get("q") or "").strip()[:80]
    qs = Proposta.objects.filter(filtro_propostas(request))
    if status in STATUS:
        qs = qs.filter(status=status)
    if busca:
        qs = qs.filter(Q(codigo__icontains=busca) | Q(cliente_nome__icontains=busca))
    qs = (qs.select_related("autor", "modelo")
          .prefetch_related(Prefetch("visualizacoes", queryset=Visualizacao.objects.only("proposta_id", "tempo_total_seg")))
          .order_by("-criado_em")[:300])

    def link(st=None):
        params = {}
        if st:
            params["status"] = st
        if busca:
            params["q"] = busca
        return "/admin/propostas?" + urlencode(params)

    linhas = []
    for p in qs:
        vis = list(p.visualizacoes.all())
        tempo = sum(v.tempo_total_seg for v in vis)
        mensal = float(p.valor_mensal or 0)
        linhas.append({
            "p": p,
            "valor": f"{brl(mensal)}/mês" if mensal > 0 else brl(float(p.valor_unico or 0)),
            "status": STATUS[p.status],
            "leitura": f"{len(vis)}× · {duracao(tempo)}" if vis else None,
        })
    filtros = [{"rotulo": v, "href": link(k), "ativo": status == k} for k, v in STATUS.items() if k != "RASCUNHO"]
    return render(request, "propostas/painel/lista.html", {
        "linhas": linhas, "status": status, "busca": busca, "todas": link(), "filtros": filtros,
        "pode_criar": pode(request.usuario, "propostas", "criar"),
    })


@exige_sessao("propostas", "criar")
def nova(request):
    modelos = list(Modelo.objects.filter(empresa=request.empresa, ativo=True).order_by("nome"))
    negocio = re.sub(r"[^0-9a-f]", "", (request.GET.get("negocio") or "").lower())[:32]
    qs = f"?negocio={negocio}" if negocio else ""
    if len(modelos) == 1:
        return redirect(f"/admin/propostas/nova/{modelos[0].pk}{qs}")
    return render(request, "propostas/painel/nova.html", {"modelos": modelos, "qs": qs})
