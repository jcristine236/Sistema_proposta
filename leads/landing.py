"""Landing pages: página pública de captura (/lp/<slug>) ligada a um formulário, e o editor no painel."""

import re
import secrets

from django.conf import settings
from django.db.models import F
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from leads.models import FormularioCaptura, PaginaCaptura
from leads.publico import _receber
from nucleo.auth import exige_sessao, pode_agir
from nucleo.limite import ip_cliente, permitir
from nucleo.tema import tema_de, variaveis_css
from painel.views.cadastros import txt

MAX_DESTAQUES = 6
MAX_IMAGEM = 5 * 1024 * 1024


def _pagina(request, pid) -> PaginaCaptura:
    p = PaginaCaptura.objects.filter(empresa=request.empresa, id=pid).select_related("formulario").first()
    if p is None:
        raise Http404
    return p


def _slug_livre(base: str, atual: PaginaCaptura | None = None) -> str:
    base = slugify(base)[:60].strip("-") or "pagina"
    slug = base
    while PaginaCaptura.objects.filter(slug=slug).exclude(pk=atual.pk if atual else None).exists():
        slug = f"{base}-{secrets.token_hex(2)}"
    return slug


def _url_publica(request, p: PaginaCaptura) -> str:
    base = settings.PUBLIC_BASE_URL.rstrip("/") if settings.PUBLIC_BASE_URL else request.build_absolute_uri("/").rstrip("/")
    return f"{base}/lp/{p.slug}"


@exige_sessao("leads")
def lista(request):
    paginas = list(PaginaCaptura.objects.filter(empresa=request.empresa).select_related("formulario"))
    for p in paginas:
        p.url = _url_publica(request, p)
    return render(request, "leads/landing_lista.html", {
        "paginas": paginas, "pode": pode_agir(request, "leads", "configurar"),
        "tem_form": FormularioCaptura.objects.filter(empresa=request.empresa, ativo=True).exists()})


def _guardar_imagem(request, arq) -> tuple[str, str]:
    """(url, erro). Mesmas regras do envio de imagens do painel: tipo pelos bytes, até 5 MB."""
    from nucleo.models import Upload
    from painel.views.cadastros_uploads import tipo_imagem

    if arq.size > MAX_IMAGEM:
        return "", "Imagem maior que 5 MB."
    if not permitir(f"upload:{request.usuario.id}", 60, 3600):
        return "", "Muitos envios de imagem. Tente mais tarde."
    dados = arq.read()
    tipo = tipo_imagem(dados)
    if not tipo:
        return "", "Use uma imagem PNG, JPG, WebP ou GIF."
    nome = f"{secrets.token_hex(16)}.{tipo[1]}"
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with open(settings.UPLOAD_DIR / nome, "xb") as saida:
        saida.write(dados)
    Upload.objects.create(empresa=request.empresa, arquivo=nome, nome=(arq.name or "")[:200], mime=tipo[0],
                          tamanho=arq.size)
    return f"/uploads/{nome}", ""


@exige_sessao("leads", "configurar")
def editar(request, pid):
    empresa = request.empresa
    p = PaginaCaptura(empresa=empresa, criado_por=request.usuario, titulo="", estilo="escuro") if pid == "nova" \
        else _pagina(request, pid)
    formularios = FormularioCaptura.objects.filter(empresa=empresa, ativo=True)
    erro = ""
    if request.method == "POST":
        f = request.POST
        p.nome = txt(f, "nome", 80)
        p.titulo = txt(f, "titulo", 140)
        p.subtitulo = txt(f, "subtitulo", 300)
        p.destaques = [d.strip()[:120] for d in (f.get("destaques") or "").splitlines() if d.strip()][:MAX_DESTAQUES]
        p.texto = (f.get("texto") or "").strip()[:3000]
        p.chamada = txt(f, "chamada", 120)
        p.prova_texto, p.prova_autor = txt(f, "prova_texto", 400), txt(f, "prova_autor", 120)
        p.estilo = f.get("estilo") if f.get("estilo") in PaginaCaptura.ESTILOS else "escuro"
        p.formulario = formularios.filter(id=f.get("formulario")).first()
        p.publicada = bool(f.get("publicada"))
        if f.get("tirar_imagem"):
            p.imagem = ""
        if request.FILES.get("imagem"):
            url, erro = _guardar_imagem(request, request.FILES["imagem"])
            if url:
                p.imagem = url
        endereco = slugify(txt(f, "slug", 80))
        if not p.nome or not p.titulo:
            erro = "Dê um nome interno e um título para a página."
        elif p.publicada and p.formulario is None:
            erro = "Escolha o formulário antes de publicar: é ele que transforma a visita em lead."
        elif endereco and PaginaCaptura.objects.filter(slug=endereco).exclude(pk=p.pk).exists():
            erro = "Esse endereço já está em uso. Escolha outro."
        if not erro:
            p.slug = endereco or (p.slug if not p._state.adding else _slug_livre(p.titulo or p.nome))
            p.save()
            return redirect(f"/admin/leads/landing/{p.id}?salvo=1")
    return render(request, "leads/landing_editar.html", {
        "p": p, "novo": p._state.adding, "formularios": formularios, "estilos": PaginaCaptura.ESTILOS, "erro": erro,
        "salvo": request.GET.get("salvo"), "url": _url_publica(request, p) if p.slug else "",
        "destaques_txt": "\n".join(p.destaques or [])})


@require_POST
@exige_sessao("leads", "configurar")
def excluir(request, pid):
    _pagina(request, pid).delete()
    return redirect("/admin/leads/landing")


def _paragrafos(texto: str) -> list[str]:
    return [x.strip() for x in re.split(r"\n\s*\n", texto or "") if x.strip()]


def _da_equipe(request, p) -> bool:
    from nucleo.auth import empresas_do_usuario

    u = getattr(request, "usuario", None)
    return u is not None and any(e.pk == p.empresa_id for e in empresas_do_usuario(u))


@csrf_exempt  # página pública: o lead chega sem sessão. Protegida por isca e limite por IP, como o formulário.
def publica(request, slug):
    p = PaginaCaptura.objects.filter(slug=slug).select_related("empresa", "formulario").first()
    previa = p is not None and request.GET.get("previa") == "1" and _da_equipe(request, p)
    if p is None or not p.empresa.ativo or not (p.publicada or previa):
        raise Http404
    fm = p.formulario if p.formulario and p.formulario.ativo else None
    utm = {k: (request.GET.get(k) or request.POST.get(k) or "")[:80] for k in ("utm_source", "utm_medium", "utm_campaign")}
    ctx = {"p": p, "fm": fm, "empresa": p.empresa, "tema": variaveis_css(tema_de(p.empresa.tema)),
           "logo": tema_de(p.empresa.tema).get("logo", ""), "paragrafos": _paragrafos(p.texto), "utm": utm,
           "previa": previa}
    if fm:
        valores = {k: request.POST.get(k, "")[:400] for k in fm.campos} if request.method == "POST" else {}
        ctx["campos"] = [(k, FormularioCaptura.CAMPOS[k], k in fm.obrigatorios, valores.get(k, "")) for k in fm.campos]
    if request.method == "POST" and fm:
        f = request.POST
        if f.get("site_url"):  # isca para robôs
            ctx["enviado"] = True
            return render(request, "leads/landing_publica.html", ctx)
        if not permitir(f"lp:{p.id}:{ip_cliente(request)}", 8, 3600):
            ctx["erro"] = "Muitos envios seguidos. Tente de novo mais tarde."
            return render(request, "leads/landing_publica.html", ctx, status=429)
        veio = " / ".join(v for v in utm.values() if v)
        ok, problema = _receber(fm, f, consentiu=bool(f.get("consentimento")), origem=p.origem,
                                origem_extra=f"Landing page “{p.nome}”" + (f" (veio de {veio})" if veio else ""))
        if not ok:
            ctx["erro"] = problema
            return render(request, "leads/landing_publica.html", ctx, status=400)
        PaginaCaptura.objects.filter(pk=p.pk).update(conversoes=F("conversoes") + 1)
        ctx["enviado"] = True
    elif request.method == "GET" and not previa and permitir(f"lp-visita:{p.id}:{ip_cliente(request)}", 1, 1800):
        PaginaCaptura.objects.filter(pk=p.pk).update(visitas=F("visitas") + 1)
    return render(request, "leads/landing_publica.html", ctx)
