"""Conversas → Comentários: comentários das publicações do Facebook e do Instagram."""

from django.db.models import Count, Exists, F, OuterRef
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from conversas import comentarios as cm
from conversas.models import NOMES_REDES, Comentario, PublicacaoRede
from nucleo.auth import exige_sessao, pode_agir

FILTROS = [("pendentes", "Sem resposta"), ("todos", "Todos"), ("ocultos", "Ocultos")]


def pendentes(empresa):
    return Comentario.objects.filter(empresa=empresa, pai__isnull=True, nosso=False, respondido=False,
                                     resolvido=False, apagado=False)


@exige_sessao("conversas")
def lista(request):
    empresa = request.empresa
    ver = request.GET.get("ver") if request.GET.get("ver") in dict(FILTROS) else "pendentes"
    rede = request.GET.get("rede") if request.GET.get("rede") in NOMES_REDES else ""
    principais = Comentario.objects.filter(empresa=empresa, pai__isnull=True, apagado=False)
    if ver == "pendentes":
        principais = principais.filter(nosso=False, respondido=False, resolvido=False, oculto=False)
    elif ver == "ocultos":
        principais = principais.filter(oculto=True)
    if rede:
        principais = principais.filter(rede=rede)
    if request.GET.get("pub"):
        principais = principais.filter(publicacao_id=request.GET["pub"])
    pubs = PublicacaoRede.objects.filter(empresa=empresa).filter(
        Exists(principais.filter(publicacao=OuterRef("pk")))).select_related("conta", "conta_rede").order_by(
        F("data").desc(nulls_last=True))[:40]
    pubs = list(pubs)
    por_pub = {}
    for c in principais.filter(publicacao__in=pubs).select_related("pessoa", "publicacao").prefetch_related(
            "respostas__autor").order_by("-data" if any(p.rede == "google" for p in pubs) else "data"):
        c.pode = cm.acoes(c)
        por_pub.setdefault(c.publicacao_id, []).append(c)
    for p in pubs:
        p.lista = por_pub.get(p.id, [])
    return render(request, "conversas/comentarios.html", {
        "pubs": pubs, "ver": ver, "rede": rede, "filtros": FILTROS, "pub": request.GET.get("pub", ""),
        "n_pendentes": pendentes(empresa).count(),
        "redes_filtro": _redes_filtro(empresa),
        "pode_responder": pode_agir(request, "conversas", "responder"),
        "pode_gerenciar": pode_agir(request, "conversas", "gerenciar"),
        "erro": request.session.pop("coment_erro", ""), "ok": request.session.pop("coment_ok", ""),
        "volta": request.GET.urlencode(),
    })


def _redes_filtro(empresa):
    pend = dict(pendentes(empresa).values_list("rede").annotate(n=Count("id")).order_by())
    presentes = set(PublicacaoRede.objects.filter(empresa=empresa).values_list("rede", flat=True).distinct())
    return [(r, NOMES_REDES[r], pend.get(r, 0)) for r in NOMES_REDES if r in presentes or r in pend]


@exige_sessao("conversas", "responder")
@require_POST
def acao(request, cid):
    c = Comentario.objects.filter(empresa=request.empresa, id=cid).select_related(
        "publicacao", "publicacao__conta", "pai").first()
    if c is None:
        raise Http404
    a = request.POST.get("acao")
    try:
        if a == "responder":
            cm.responder(c, request.usuario, request.POST.get("texto", ""))
            request.session["coment_ok"] = "Resposta publicada."
        elif a == "privado":
            cm.responder_privado(c, request.usuario, request.POST.get("texto", ""))
            request.session["coment_ok"] = "Mensagem enviada no privado. Se a pessoa responder, a conversa aparece na Caixa de entrada."
        elif a in ("ocultar", "mostrar"):
            cm.ocultar(c, a == "ocultar")
        elif a == "excluir" and pode_agir(request, "conversas", "gerenciar"):
            cm.excluir(c)
            request.session["coment_ok"] = "Comentário excluído."
        elif a == "resolver":
            Comentario.objects.filter(pk=c.pk).update(resolvido=True)
        elif a == "reabrir":
            Comentario.objects.filter(pk=c.pk).update(resolvido=False, respondido=False)
        elif a == "lead":
            cm.criar_lead(c, request.usuario)
            request.session["coment_ok"] = "Lead criado."
    except cm.ErroComentario as e:
        request.session["coment_erro"] = str(e)
    volta = request.POST.get("volta", "")
    return redirect(f"/admin/conversas/comentarios{'?' + volta if volta else ''}#c{(c.pai_id or c.id)}")
