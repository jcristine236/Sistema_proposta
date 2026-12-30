"""Posts agendados no Facebook e no Instagram: calendário, editor e publicação."""

import calendar
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from marketing import redes
from marketing.models import Campanha, Pauta, Post, PostDestino, PostMidia, SituacaoPost, StatusCampanha
from nucleo.auth import exige_sessao, pode_agir

MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro"]
CLASSE = {"rascunho": "", "agendado": "info", "publicando": "info", "publicado": "ok", "parcial": "alerta",
          "falhou": "erro"}


def _post(request, pid) -> Post:
    p = Post.objects.filter(empresa=request.empresa, id=pid).prefetch_related("midias", "destinos").first()
    if p is None:
        raise Http404
    return p


@exige_sessao("redes")
def calendario(request):
    hoje = timezone.localdate()
    opcoes = redes.destinos_possiveis(request.empresa)
    try:
        ano, mes = (int(x) for x in (request.GET.get("mes") or f"{hoje.year}-{hoje.month}").split("-"))
        inicio = date(ano, mes, 1)
    except ValueError:
        inicio = date(hoje.year, hoje.month, 1)
    semanas = calendar.Calendar(firstweekday=6).monthdatescalendar(inicio.year, inicio.month)
    de = timezone.make_aware(datetime.combine(semanas[0][0], time.min))
    ate = timezone.make_aware(datetime.combine(semanas[-1][-1], time.max))
    ver = request.GET.get("ver") if request.GET.get("ver") in ("redes", "email", "pautas") else ""
    ve_email = pode_agir(request, "emails", "ver")
    por_dia, campanhas_dia, pautas_dia = {}, {}, {}
    if ver in ("", "redes"):
        for p in (Post.objects.filter(empresa=request.empresa, agendado_para__range=(de, ate))
                  .prefetch_related("destinos", "midias").order_by("agendado_para")):
            p.classe = CLASSE.get(p.situacao, "")
            por_dia.setdefault(timezone.localtime(p.agendado_para).date(), []).append(p)
    if ver in ("", "email") and ve_email:
        for c in (Campanha.objects.filter(empresa=request.empresa).exclude(status=StatusCampanha.CANCELADA)
                  .filter(Q(agendada_para__range=(de, ate)) | Q(agendada_para__isnull=True, iniciada_em__range=(de, ate)))):
            quando = c.agendada_para or c.iniciada_em
            campanhas_dia.setdefault(timezone.localtime(quando).date(), []).append(c)
    if ver in ("", "pautas"):
        for pa in Pauta.objects.filter(empresa=request.empresa, dia__range=(semanas[0][0], semanas[-1][-1])) \
                .select_related("responsavel"):
            pautas_dia.setdefault(pa.dia, []).append(pa)
    grade = [[{"dia": d, "fora": d.month != inicio.month, "hoje": d == hoje, "posts": por_dia.get(d, []),
               "campanhas": campanhas_dia.get(d, []), "pautas": pautas_dia.get(d, [])}
              for d in semana] for semana in semanas]
    anterior = inicio - timedelta(days=1)
    proximo = date(inicio.year + (inicio.month == 12), inicio.month % 12 + 1, 1)
    rascunhos = Post.objects.filter(empresa=request.empresa, situacao=SituacaoPost.RASCUNHO,
                                    agendado_para__isnull=True).prefetch_related("destinos")[:30]
    return render(request, "marketing/redes_calendario.html", {
        "grade": grade, "titulo": f"{MESES[inicio.month - 1]} de {inicio.year}",
        "anterior": f"{anterior.year}-{anterior.month}", "proximo": f"{proximo.year}-{proximo.month}",
        "rascunhos": rascunhos, "pode_criar": pode_agir(request, "redes", "criar"),
        "sem_contas": not opcoes,
        "redes_legenda": list(dict.fromkeys((o["rede"], o["rede_nome"]) for o in opcoes)) or
        [("facebook", "Facebook"), ("instagram", "Instagram")],
        "semana": ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"],
        "ver": ver, "ve_email": ve_email, "mes": f"{inicio.year}-{inicio.month}",
        "canais": Pauta.Canal.choices, "situacoes_pauta": Pauta.Situacao.choices,
        "pode_pauta": pode_agir(request, "redes", "criar") or pode_agir(request, "emails", "criar"),
        "pode_campanha": pode_agir(request, "emails", "criar"),
        "equipe": _equipe(request),
    })


def _equipe(request):
    from nucleo.models import Usuario

    return list(Usuario.objects.filter(ativo=True).filter(
        Q(membros__empresa=request.empresa) | Q(super_admin=True) | Q(todas_empresas=True)).distinct().order_by("nome"))


def _pauta(request, pid) -> Pauta:
    p = Pauta.objects.filter(empresa=request.empresa, id=pid).first()
    if p is None:
        raise Http404
    return p


@require_POST
@exige_sessao("redes", "criar")
def salvar_pauta(request, pid=None):
    """Cria ou altera uma pauta do calendário editorial."""
    from painel.views.cadastros import txt

    f = request.POST
    pa = _pauta(request, pid) if pid else Pauta(empresa=request.empresa, criado_por=request.usuario)
    try:
        dia = date.fromisoformat(f.get("dia") or "")
    except ValueError:
        dia = None
    titulo = txt(f, "titulo", 160)
    mes = f"{dia.year}-{dia.month}" if dia else ""
    if not titulo or dia is None:
        return redirect(f"/admin/marketing/redes?mes={mes}&aviso=pauta")
    pa.dia, pa.titulo = dia, titulo
    pa.canal = f.get("canal") if f.get("canal") in Pauta.Canal.values else Pauta.Canal.REDES
    pa.situacao = f.get("situacao") if f.get("situacao") in Pauta.Situacao.values else pa.situacao or Pauta.Situacao.IDEIA
    pa.notas = (f.get("notas") or "")[:4000]
    resp = f.get("responsavel") or ""
    pa.responsavel = next((u for u in _equipe(request) if str(u.pk) == resp), None)
    pa.save()
    return redirect(f"/admin/marketing/redes?mes={mes}")


@exige_sessao("redes")
def pauta(request, pid):
    pa = _pauta(request, pid)
    return render(request, "marketing/pauta.html", {
        "pa": pa, "canais": Pauta.Canal.choices, "situacoes_pauta": Pauta.Situacao.choices, "equipe": _equipe(request),
        "pode": pode_agir(request, "redes", "criar"), "mes": f"{pa.dia.year}-{pa.dia.month}"})


@require_POST
@exige_sessao("redes", "criar")
def excluir_pauta(request, pid):
    pa = _pauta(request, pid)
    mes = f"{pa.dia.year}-{pa.dia.month}"
    pa.delete()
    return redirect(f"/admin/marketing/redes?mes={mes}")


def _ler_data(request):
    d, h = request.POST.get("data") or "", request.POST.get("hora") or ""
    if not d:
        return None
    try:
        return timezone.make_aware(datetime.combine(date.fromisoformat(d), time.fromisoformat(h or "09:00")))
    except ValueError as e:
        raise redes.ErroPost("Data ou hora inválida.") from e


@exige_sessao("redes", "ver")
def editor(request, pid=None):
    empresa = request.empresa
    post = _post(request, pid) if pid else None
    if request.method == "POST" and not pode_agir(request, "redes", "editar" if post else "criar"):
        return redirect("/admin/sem-permissao")
    opcoes = redes.destinos_possiveis(empresa)
    erro, avisos = "", []
    if request.method == "POST" and (post is None or post.editavel):
        acao = request.POST.get("acao", "rascunho")
        try:
            quando = _ler_data(request)
            if acao == "agendar" and quando is None:
                raise redes.ErroPost("Escolha a data e a hora, ou use Publicar agora.")
            if acao == "agendar" and quando < timezone.now() - timedelta(minutes=1):
                raise redes.ErroPost("Essa hora já passou. Escolha outra ou use Publicar agora.")
            novas = redes.ler_midias(request.FILES.getlist("midias"))
            if post is None:
                post = Post(empresa=empresa, autor=request.usuario)
            post.texto = (request.POST.get("texto") or "").strip()[:5000]
            post.agendado_para = timezone.now() if acao == "publicar" else quando
            post.situacao = SituacaoPost.RASCUNHO
            post.save()
            redes.guardar_midias(post, novas)
            for mid in request.POST.getlist("remover_midia"):
                m = post.midias.filter(id=mid).first()
                if m:
                    redes.apagar_midia(m)
            escolhidos = set(request.POST.getlist("destino"))
            validos = {o["valor"]: o for o in opcoes}
            for d in post.destinos.exclude(situacao="publicado"):
                if d.chave not in escolhidos:
                    d.delete()
            ja = {d.chave for d in post.destinos.all()}
            for v in escolhidos - ja:
                if v in validos:
                    o = validos[v]
                    PostDestino.objects.create(post=post, conta=o.get("conta"), conta_rede=o.get("conta_rede"),
                                               rede=o["rede"], nome=o["nome"])
            if acao in ("agendar", "publicar"):
                avisos = redes.problemas(post)
                if avisos:
                    raise redes.ErroPost("Corrija antes de agendar: " + " ".join(avisos))
                redes.agendar(post)
                request.session["redes_ok"] = ("Publicando agora: confira em instantes." if acao == "publicar" else
                                               f"Agendado para {timezone.localtime(post.agendado_para):%d/%m/%Y às %H:%M}.")
            else:
                request.session["redes_ok"] = "Rascunho salvo."
            return redirect(f"/admin/marketing/redes/{post.id}")
        except redes.ErroPost as e:
            erro = str(e)
            if post is not None and post.pk:
                post = _post(request, post.pk)
    escolhidos = {d.chave for d in post.destinos.all()} if post else (
        {opcoes[0]["valor"]} | ({opcoes[1]["valor"]} if len(opcoes) > 1 and opcoes[1]["rede"] == "instagram" else set())
        if opcoes else set())
    local = timezone.localtime(post.agendado_para) if post and post.agendado_para else None
    sugestao = timezone.localtime() + timedelta(days=1)
    return render(request, "marketing/redes_post.html", {
        "post": post, "opcoes": opcoes, "escolhidos": escolhidos, "erro": erro,
        "ok": request.session.pop("redes_ok", ""),
        "data": local.date().isoformat() if local else request.GET.get("dia") or sugestao.date().isoformat(),
        "hora": local.strftime("%H:%M") if local else "09:00",
        "texto": request.POST.get("texto", post.texto if post else "") if erro else (post.texto if post else ""),
        "midias": list(post.midias.all()) if post else [], "destinos": _com_comentarios(empresa, post),
        "problemas": redes.problemas(post) if post and post.editavel and post.pk else [],
        "pode_editar": pode_agir(request, "redes", "editar" if post else "criar"),
        "pode_excluir": pode_agir(request, "redes", "excluir"),
        "classe": CLASSE.get(post.situacao, "") if post else "",
        "limite_ig": redes.LEGENDA_IG,
    })


def _com_comentarios(empresa, post):
    """Destinos do post com a contagem de comentários recebidos (de Conversas → Comentários)."""
    if post is None:
        return []
    destinos = list(post.destinos.all())
    ids = [d.publicado_id for d in destinos if d.publicado_id]
    if ids:
        from django.db.models import Count, Q

        from conversas.models import PublicacaoRede

        pubs = {p.externo_id: p for p in PublicacaoRede.objects.filter(empresa=empresa, externo_id__in=ids).annotate(
            n=Count("comentarios", filter=Q(comentarios__nosso=False, comentarios__apagado=False)))}
        for d in destinos:
            p = pubs.get(d.publicado_id)
            d.comentarios, d.pub_id = (p.n, p.id) if p else (0, "")
    return destinos


@exige_sessao("redes", "editar")
@require_POST
def acao(request, pid):
    post = _post(request, pid)
    a = request.POST.get("acao")
    if a == "cancelar" and post.situacao == SituacaoPost.AGENDADO:
        redes.cancelar(post)
        request.session["redes_ok"] = "Agendamento cancelado: o post voltou a rascunho."
    elif a == "tentar" and post.situacao in (SituacaoPost.FALHOU, SituacaoPost.PARCIAL):
        post.agendado_para = timezone.now()
        redes.agendar(post)
        request.session["redes_ok"] = "Tentando de novo nos destinos que falharam."
    elif a == "duplicar":
        novo = Post.objects.create(empresa=post.empresa, autor=request.usuario, texto=post.texto)
        arquivos = []
        for m in post.midias.all():
            caminho = redes.pasta() / m.arquivo
            if caminho.exists():
                arquivos.append({"nome": m.nome, "mime": m.mime, "conteudo": caminho.read_bytes()})
        redes.guardar_midias(novo, arquivos)
        for d in post.destinos.filter(Q(conta__isnull=False) | Q(conta_rede__isnull=False)):
            PostDestino.objects.create(post=novo, conta=d.conta, conta_rede=d.conta_rede, rede=d.rede, nome=d.nome)
        request.session["redes_ok"] = "Cópia criada como rascunho. Escolha a nova data."
        return redirect(f"/admin/marketing/redes/{novo.id}")
    elif a == "excluir" and pode_agir(request, "redes", "excluir") and post.situacao != SituacaoPost.PUBLICANDO:
        for m in post.midias.all():
            redes.apagar_midia(m)
        post.delete()
        request.session["redes_ok"] = "Post excluído do CRM (o que já foi publicado continua nas redes)."
        return redirect("/admin/marketing/redes")
    return redirect(f"/admin/marketing/redes/{post.id}")


@exige_sessao("redes")
def midia(request, mid):
    m = PostMidia.objects.filter(id=mid, post__empresa=request.empresa).first()
    if m is None:
        raise Http404
    return _arquivo(m)


def midia_publica(request, assinado):
    """A Meta busca as imagens e vídeos do post por aqui (link assinado, 24 horas)."""
    m = redes.midia_do_link(assinado)
    if m is None:
        raise Http404
    return _arquivo(m)


def _arquivo(m: PostMidia):
    caminho = redes.pasta() / m.arquivo
    if not caminho.exists():
        raise Http404
    r = FileResponse(open(caminho, "rb"), content_type=m.mime)  # noqa: SIM115
    r["X-Content-Type-Options"] = "nosniff"
    r["Cache-Control"] = "private, max-age=3600"
    return r


@exige_sessao("redes")
def central(request):
    """Central das redes sociais (no jeito do Meta Business Suite): contas ligadas, o que está agendado,
    o que já saiu, comentários e mensagens esperando, e como conectar cada rede."""
    from nucleo.eventos import consultar
    from nucleo.permissoes import pode

    empresa, agora = request.empresa, timezone.now()
    redes_lista = consultar("conversas.redes_conectadas", empresa, padrao=[]) or []
    ligadas = [r for r in redes_lista if r["contas"]]
    posts = Post.objects.filter(empresa=empresa).prefetch_related("destinos")
    agendados = list(posts.filter(situacao=SituacaoPost.AGENDADO, agendado_para__gte=agora).order_by("agendado_para")[:6])
    publicados = list(posts.filter(situacao__in=(SituacaoPost.PUBLICADO, SituacaoPost.PARCIAL))
                      .order_by("-publicado_em")[:6])
    kpis = [
        ("Contas conectadas", sum(len(r["contas"]) for r in redes_lista), f"em {len(ligadas)} rede{'s' if len(ligadas) != 1 else ''}",
         "#contas"),
        ("Posts agendados", posts.filter(situacao=SituacaoPost.AGENDADO, agendado_para__gte=agora).count(), "a publicar",
         "/admin/marketing/redes"),
        ("Publicados em 30 dias", posts.filter(situacao__in=(SituacaoPost.PUBLICADO, SituacaoPost.PARCIAL),
                                               publicado_em__gte=agora - timedelta(days=30)).count(), "posts", "/admin/marketing/redes"),
        ("Comentários sem resposta", sum(r["comentarios"] for r in redes_lista), "nas publicações", "/admin/conversas/comentarios"),
        ("Mensagens não lidas", sum(r["nao_lidas"] for r in redes_lista if r["rede"] in ("facebook", "instagram", "telegram")),
         "Direct, Messenger e Telegram", "/admin/conversas?ver=nao_lidas"),
    ]
    for lista in (agendados, publicados):
        for p in lista:
            p.redes = sorted({d.rede for d in p.destinos.all()})
    return render(request, "marketing/redes_central.html", {
        "redes": redes_lista, "ligadas": ligadas, "kpis": kpis, "agendados": agendados, "publicados": publicados,
        "pode_criar": pode(request.usuario, "redes", "criar"),
        "pode_conectar": pode(request.usuario, "conversas", "gerenciar"),
        "sem_conversas": not redes_lista})
