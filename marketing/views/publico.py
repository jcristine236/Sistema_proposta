"""Rotas públicas do e-mail: pixel de abertura, links rastreados e descadastro (sem login)."""

import base64

from django.db.models import F
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from contatos.servicos import registrar_atividade
from marketing import envio as sv
from marketing import render as rd
from marketing.cadencias import sair_por_evento
from marketing.models import Envio, Supressao
from nucleo.eventos import publicar
from nucleo.tema import tema_de, variaveis_css

PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


def _envio(token) -> Envio | None:
    if not token or len(token) > 40:
        return None
    return Envio.objects.filter(token=token).select_related("empresa", "campanha").first()


@require_GET
def abertura(request, token):
    e = _envio(token)
    if e is not None:
        primeira = e.aberto_em is None
        Envio.objects.filter(pk=e.pk).update(aberturas=F("aberturas") + 1,
                                             aberto_em=e.aberto_em or timezone.now())
        if primeira:
            registrar_atividade(e.empresa, titulo=f"Abriu o e-mail: {e.assunto}", tipo="email", modulo="marketing",
                                contato_id=e.contato_id, pessoa_id=e.pessoa_id)
            publicar("marketing.email_aberto", e.empresa, envio_id=e.id, contato_id=e.contato_id,
                     pessoa_id=e.pessoa_id, campanha_id=e.campanha_id)
    r = HttpResponse(PIXEL, content_type="image/gif")
    r["Cache-Control"] = "no-store, private"
    return r


@require_GET
def clique(request, token, indice):
    e = _envio(token)
    if e is None:
        raise Http404
    blocos = e.blocos if e.blocos is not None else (e.campanha.blocos if e.campanha else [])
    todos = rd.links(blocos)
    if indice >= len(todos):  # só redireciona para links que estão no e-mail (nada de redirecionamento aberto)
        raise Http404
    agora = timezone.now()
    primeiro = e.clicado_em is None
    Envio.objects.filter(pk=e.pk).update(cliques=F("cliques") + 1, clicado_em=e.clicado_em or agora,
                                         aberto_em=e.aberto_em or agora)
    if primeiro:
        registrar_atividade(e.empresa, titulo=f"Clicou no e-mail: {e.assunto}", texto=todos[indice], tipo="email",
                            modulo="marketing", contato_id=e.contato_id, pessoa_id=e.pessoa_id)
        publicar("marketing.email_clicado", e.empresa, envio_id=e.id, contato_id=e.contato_id,
                 pessoa_id=e.pessoa_id, campanha_id=e.campanha_id, url=todos[indice])
    return HttpResponseRedirect(todos[indice])


def _descadastrar(e: Envio) -> None:
    if sv.suprimir(e.empresa, e.email, Supressao.Motivo.DESCADASTRO, envio=e):
        registrar_atividade(e.empresa, titulo="Pediu para não receber mais e-mails", tipo="email",
                            modulo="marketing", contato_id=e.contato_id, pessoa_id=e.pessoa_id)
        sair_por_evento(e.empresa, "descadastro", contato_id=e.contato_id, pessoa_id=e.pessoa_id, email=e.email)
        publicar("marketing.descadastro", e.empresa, email=e.email, contato_id=e.contato_id, pessoa_id=e.pessoa_id)


@csrf_exempt  # descadastro em um clique (RFC 8058): o provedor de e-mail faz POST sem cookie
def sair(request, token):
    e = _envio(token)
    if e is None:
        raise Http404
    feito = Supressao.objects.filter(empresa=e.empresa, email=e.email).exists()
    if request.method == "POST":
        _descadastrar(e)
        if request.POST.get("List-Unsubscribe") == "One-Click":
            return HttpResponse("ok")
        feito = True
    t = tema_de(e.empresa.tema)
    return render(request, "marketing/sair.html", {"empresa": e.empresa, "email": e.email, "feito": feito,
                                                   "estilo_tema": variaveis_css(t)})
