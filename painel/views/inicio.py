"""Início (dashboard geral), dashboards por departamento e página sem-permissão."""

from datetime import datetime, time, timedelta

from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone

from nucleo import indicadores as ind
from nucleo.auth import exige_sessao
from nucleo.eventos import consultar
from nucleo.modulos import DEPARTAMENTOS

# Departamentos com dashboard, na ordem em que aparecem no Início
COM_PAINEL = ["leads", "comercial", "conversas", "propostas", "marketing"]


def _blocos(request, periodo):
    blocos = []
    for chave in COM_PAINEL:
        b = consultar(f"indicadores.{chave}", request.empresa, padrao=False, request=request, periodo=periodo)
        if b:
            blocos.append(b)
    return blocos


def _meu_dia(request) -> dict | None:
    """Resumo da agenda do usuário para o Início."""
    from agenda.models import Compromisso, Tarefa
    from nucleo.permissoes import pode

    if not pode(request.usuario, "agenda", "ver"):
        return None
    eu, empresa = request.usuario, request.empresa
    inicio = timezone.make_aware(datetime.combine(timezone.localdate(), time.min))
    fim = inicio + timedelta(days=1)
    abertas = Tarefa.objects.filter(empresa=empresa, responsavel=eu, concluida_em__isnull=True)
    return {
        "hoje": abertas.filter(prazo__gte=inicio, prazo__lt=fim).count(),
        "atrasadas": abertas.filter(prazo__lt=inicio).count(),
        "feitas": Tarefa.objects.filter(empresa=empresa, responsavel=eu, concluida_em__gte=inicio).count(),
        "compromissos": list(Compromisso.objects.filter(Q(responsavel=eu) | Q(participantes=eu), empresa=empresa,
                                                        cancelado=False, inicio__gte=timezone.now(), inicio__lt=fim)
                             .distinct().order_by("inicio")[:3]),
    }


def _saudacao() -> str:
    h = timezone.localtime().hour
    return "Bom dia" if h < 12 else "Boa tarde" if h < 18 else "Boa noite"


@exige_sessao()
def inicio(request):
    from nucleo.primeiros_passos import resumo

    periodo = ind.periodo_de(request)
    blocos = _blocos(request, periodo)
    if not blocos:  # nenhum painel para este usuário: vai direto para a primeira tela que ele usa
        from painel.context_processors import itens_visiveis

        hrefs = [i["href"] for i in itens_visiveis(request.usuario, "", request.empresa)
                 if i["href"] not in ("/admin", "/admin/empresas") and "?" not in i["href"]]
        return redirect("/admin/meu-dia" if "/admin/meu-dia" in hrefs else next(iter(hrefs), "/admin/conta"))
    return render(request, "painel/inicio.html", {
        "saudacao": _saudacao(), "periodo": periodo, "periodos": ind.PERIODOS, "blocos": blocos,
        "dia": _meu_dia(request), "hoje": timezone.localdate(),
        "primeiro_nome": (request.usuario.nome or "").split(" ")[0], "pp": resumo(request),
    })


@exige_sessao()
def departamento(request, chave):
    """Dashboard completa de um departamento (os dados vêm do módulo dono)."""
    depto = next((d for d in DEPARTAMENTOS if d.chave == chave), None)
    if depto is None or chave not in COM_PAINEL:
        raise Http404
    periodo = ind.periodo_de(request)
    bloco = consultar(f"indicadores.{chave}", request.empresa, padrao=False, request=request, periodo=periodo)
    if not bloco:
        return redirect("/admin/sem-permissao")
    return render(request, "painel/departamento.html", {"b": bloco, "periodo": periodo, "periodos": ind.PERIODOS})


@exige_sessao(permitir_troca_senha=True)
def sem_permissao(request):
    return render(request, "painel/sem_permissao.html")

