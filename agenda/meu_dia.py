"""Meu dia: a primeira tela do vendedor. Junta a agenda com o que os módulos ligados fornecem."""

from datetime import datetime, time, timedelta

from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone

from agenda.models import Compromisso, Tarefa, TipoCompromisso, TipoTarefa
from nucleo.auth import exige_sessao
from nucleo.eventos import consultar


@exige_sessao("agenda")
def meu_dia(request):
    empresa, eu = request.empresa, request.usuario
    hoje = timezone.localdate()
    inicio = timezone.make_aware(datetime.combine(hoje, time.min))
    fim = inicio + timedelta(days=1)
    abertas = Tarefa.objects.filter(empresa=empresa, responsavel=eu, concluida_em__isnull=True) \
        .select_related("contato", "pessoa")
    atrasadas = list(abertas.filter(prazo__lt=inicio))
    de_hoje = list(abertas.filter(prazo__gte=inicio, prazo__lt=fim))
    proximas = list(abertas.filter(prazo__gte=fim, prazo__lt=fim + timedelta(days=7))[:10])
    feitas_hoje = Tarefa.objects.filter(empresa=empresa, responsavel=eu, concluida_em__gte=inicio).count()
    compromissos = list(Compromisso.objects.filter(Q(responsavel=eu) | Q(participantes=eu), empresa=empresa,
                                                   cancelado=False, inicio__gte=inicio, inicio__lt=fim)
                        .distinct().select_related("contato", "pessoa"))
    links = {}
    for x in atrasadas + de_hoje + proximas + compromissos:
        if x.modulo and x.registro_id and (x.modulo, x.registro_id) not in links:
            reg = consultar(f"{x.modulo}.registro", empresa, padrao={}, registro_id=x.registro_id)
            links[(x.modulo, x.registro_id)] = reg
        x.reg = links.get((x.modulo, x.registro_id)) or {}
    from agenda.calendario import ocupados as _ocupados

    ocupados = _ocupados(empresa, eu, inicio, fim)
    alertas = consultar("comercial.alertas", empresa, padrao={}, usuario=eu)
    sinais = consultar("propostas.sinais", empresa, usuario=eu)
    from nucleo.primeiros_passos import resumo

    quentes = consultar("marketing.leads_quentes", empresa, usuario=eu)
    toques = consultar("assistente.toques", empresa, usuario=eu)
    total = len(de_hoje) + len(atrasadas) + feitas_hoje
    return render(request, "agenda/meu_dia.html", {
        "atrasadas": atrasadas, "de_hoje": de_hoje, "proximas": proximas, "compromissos": compromissos,
        "ocupados": ocupados, "quentes": quentes, "pp": resumo(request),
        "feitas_hoje": feitas_hoje, "progresso": round(100 * feitas_hoje / total) if total else 0,
        "esfriando": alertas.get("esfriando", []), "sem_acao": alertas.get("sem_acao", []),
        "sinais": sinais, "toques": toques, "hoje": hoje, "amanha": hoje + timedelta(days=1), "agora": timezone.now(),
        "tipos_tarefa": TipoTarefa.choices, "tipos_compromisso": TipoCompromisso.choices,
        "voltar": "/admin/meu-dia", "vinculo": {},
    })
