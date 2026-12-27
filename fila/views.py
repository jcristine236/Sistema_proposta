"""Acompanhamento da fila de tarefas (só super administrador)."""

from datetime import timedelta

from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from fila.models import Estado, Trabalho
from nucleo.auth import exige_sessao

CLASSES = {"pendente": "PUBLICADA", "executando": "ABERTA", "feito": "ACEITA", "falhou": "RECUSADA", "cancelado": "EXPIRADA"}


@exige_sessao()
def lista(request):
    if not request.usuario.super_admin:
        return redirect("/admin/sem-permissao")
    estado = request.GET.get("estado") if request.GET.get("estado") in Estado.values else ""
    qs = Trabalho.objects.select_related("empresa")
    if estado:
        qs = qs.filter(estado=estado)
    trabalhos = list(qs.order_by("-criado_em")[:200])
    for t in trabalhos:
        t.classe, t.rotulo = CLASSES[t.estado], Estado(t.estado).label
    contagem = dict(Trabalho.objects.values_list("estado").annotate(n=Count("id")).order_by())
    atrasados = Trabalho.objects.filter(estado=Estado.PENDENTE,
                                        executar_em__lt=timezone.now() - timedelta(minutes=5)).count()
    return render(request, "fila/lista.html", {
        "trabalhos": trabalhos, "estado": estado,
        "estados": [(k, r, contagem.get(k, 0)) for k, r in Estado.choices], "atrasados": atrasados,
    })


@exige_sessao()
@require_POST
def tentar_de_novo(request, trabalho_id):
    if not request.usuario.super_admin:
        return redirect("/admin/sem-permissao")
    t = get_object_or_404(Trabalho, pk=trabalho_id, estado__in=[Estado.FALHOU, Estado.CANCELADO])
    t.estado, t.executar_em, t.tentativas, t.erro = Estado.PENDENTE, timezone.now(), 0, ""
    t.save(update_fields=["estado", "executar_em", "tentativas", "erro"])
    return redirect("/admin/sistema/fila?estado=pendente")
