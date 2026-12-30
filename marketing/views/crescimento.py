"""Leads quentes (pontuação de interesse) e retorno do marketing (vendas por campanha e por origem)."""

from datetime import timedelta

from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from contatos.models import Contato, Pessoa
from marketing import pontuacao as pt
from marketing import retorno as rt
from marketing.views import registrar
from nucleo.auth import exige_sessao, pode_agir
from nucleo.limite import permitir

PERIODOS = {"30": 30, "90": 90, "180": 180, "365": 365}


@exige_sessao("emails")
def leads_quentes(request):
    empresa = request.empresa
    a = pt.ajustes(empresa)
    faixa = request.GET.get("faixa") if request.GET.get("faixa") in ("quente", "morno", "todos") else "quente"
    meus = request.GET.get("meus") == "1"
    minimo = {"quente": a.quente, "morno": a.morno, "todos": 1}[faixa]
    pessoas = Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True, pontuacao__gte=minimo)
    empresas = Contato.objects.filter(empresa=empresa, excluido_em__isnull=True, pontuacao__gte=minimo)
    if meus:
        pessoas = pessoas.filter(Q(dono=request.usuario) | Q(organizacao__dono=request.usuario))
        empresas = empresas.filter(dono=request.usuario)
    linhas = []
    for p in pessoas.select_related("organizacao", "dono", "organizacao__dono").order_by("-pontuacao")[:100]:
        linhas.append({"tipo": "pessoa", "obj": p, "nome": p.nome, "sub": p.organizacao.organizacao if p.organizacao else "",
                       "link": f"/admin/contatos/pessoas/{p.id}", "pontos": p.pontuacao,
                       "dono": p.dono or (p.organizacao.dono if p.organizacao else None)})
    for c in empresas.select_related("dono").order_by("-pontuacao")[:100]:
        linhas.append({"tipo": "empresa", "obj": c, "nome": c.organizacao, "sub": "Empresa",
                       "link": f"/admin/contatos/empresas/{c.id}", "pontos": c.pontuacao, "dono": c.dono})
    linhas.sort(key=lambda x: -x["pontos"])
    linhas = linhas[:100]
    for x in linhas[:30]:  # o porquê dos primeiros (os demais abrem no perfil)
        x["motivos"] = pt.explicar(empresa, pessoa=x["obj"]) if x["tipo"] == "pessoa" else \
            pt.explicar(empresa, contato=x["obj"])
        x["faixa"] = pt.faixa(x["pontos"], a)
    for x in linhas[30:]:
        x["faixa"] = pt.faixa(x["pontos"], a)
    contagem = {
        "quente": Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True, pontuacao__gte=a.quente).count()
        + Contato.objects.filter(empresa=empresa, excluido_em__isnull=True, pontuacao__gte=a.quente).count(),
        "morno": Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True, pontuacao__gte=a.morno,
                                       pontuacao__lt=a.quente).count()
        + Contato.objects.filter(empresa=empresa, excluido_em__isnull=True, pontuacao__gte=a.morno,
                                 pontuacao__lt=a.quente).count(),
    }
    return render(request, "marketing/leads_quentes.html", {
        "linhas": linhas, "faixa": faixa, "meus": meus, "a": a, "pesos": pt.pesos_de(a), "nomes": pt.NOMES,
        "limites": pt.LIMITES, "contagem": contagem, "pode_ajustar": pode_agir(request, "emails", "editar"),
        "aviso": request.session.pop("pontuacao_aviso", ""),
    })


@require_POST
@exige_sessao("emails", "editar")
def ajustar_pontuacao(request):
    f, a = request.POST, pt.ajustes(request.empresa)
    if f.get("acao") == "recalcular":
        if permitir(f"pontuacao:{request.empresa.pk}", 6, 3600):
            r = pt.recalcular(request.empresa)
            request.session["pontuacao_aviso"] = (f"Pontuação recalculada: {r['pessoas']} pessoa(s) e "
                                                  f"{r['empresas']} empresa(s) com sinais.")
        return redirect("/admin/marketing/leads-quentes")

    def numero(nome, padrao, minimo, maximo):
        try:
            return max(minimo, min(maximo, int(f.get(nome) or padrao)))
        except ValueError:
            return padrao

    a.pesos = {k: numero(f"peso_{k}", v, 0, 50) for k, v in pt.PESOS.items()}
    a.janela_dias = numero("janela_dias", 30, 7, 180)
    a.quente = numero("quente", 50, 5, 100)
    a.morno = min(numero("morno", 20, 1, 99), a.quente - 1)
    a.save()
    registrar(request, "EDITAR", "Pontuação de leads", f"Pesos {a.pesos}, janela {a.janela_dias} dias")
    pt.recalcular(request.empresa)
    request.session["pontuacao_aviso"] = "Regras salvas e pontuação recalculada."
    return redirect("/admin/marketing/leads-quentes")


@exige_sessao("emails")
def retorno(request):
    empresa = request.empresa
    periodo = request.GET.get("periodo") if request.GET.get("periodo") in PERIODOS else "180"
    desde = timezone.now() - timedelta(days=PERIODOS[periodo])
    campanhas = rt.por_campanha(empresa, desde)
    origens = rt.por_origem(empresa, desde)
    tot = {"negocios": sum(x["negocios"] for x in campanhas), "ganhos": sum(x["ganhos"] for x in campanhas),
           "valor_ganho": sum(x["valor_ganho"] for x in campanhas),
           "valor_aberto": sum(x["valor_aberto"] for x in campanhas)}
    maior = max([x["valor_ganho"] for x in origens] + [1])
    for x in origens:
        x["pct"] = round(100 * x["valor_ganho"] / maior)
    return render(request, "marketing/retorno.html", {
        "campanhas": campanhas, "origens": origens, "tot": tot, "periodo": periodo,
        "periodos": [("30", "30 dias"), ("90", "90 dias"), ("180", "6 meses"), ("365", "12 meses")],
        "janela": rt.JANELA_DIAS, "tem_comercial": _ligado(empresa, "comercial"),
    })


def _ligado(empresa, modulo):
    from nucleo.modulos import ligado

    return ligado(empresa, modulo)
