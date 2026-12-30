"""Campanhas de e-mail: criar, escolher público, enviar/agendar e acompanhar resultados."""

from datetime import datetime, timedelta

from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from contatos.models import Etiqueta, Segmento
from fila.tarefas import enfileirar
from marketing import ab
from marketing import envio as sv
from marketing.models import Campanha, Envio, EstadoEnvio, ModeloEmail, StatusCampanha, Supressao
from marketing.views import registrar
from nucleo.auth import exige_acao, exige_sessao, pode_agir
from painel.views.cadastros import txt

CLASSE = {"rascunho": "RASCUNHO", "agendada": "PUBLICADA", "enviando": "ABERTA", "enviada": "ACEITA", "cancelada": "EXPIRADA"}
QUEM = [("todos", "Pessoas e empresas"), ("pessoas", "Só pessoas"), ("empresas", "Só empresas (e-mail geral)")]


def _campanha(request, cid) -> Campanha:
    c = Campanha.objects.filter(id=cid, empresa=request.empresa).select_related("modelo").first()
    if c is None:
        raise Http404
    return c


def _publico(dados) -> dict:
    etiquetas = [e for e in dados.getlist("etiquetas") if e][:30] if hasattr(dados, "getlist") else []
    quem = dados.get("quem") if dados.get("quem") in dict(QUEM) else "todos"
    uf = txt(dados, "uf", 2).upper()
    return {"quem": quem, "etiquetas": etiquetas, "uf": uf if len(uf) == 2 else "", "cidade": txt(dados, "cidade", 80),
            "segmento": txt(dados, "segmento", 80), "origem": txt(dados, "origem", 60),
            "lista": txt(dados, "lista", 40)}


def resultados(qs) -> dict:
    r = qs.aggregate(total=Count("id"), enviados=Count("id", filter=Q(estado=EstadoEnvio.ENVIADO)),
                     abertos=Count("id", filter=Q(aberto_em__isnull=False)),
                     clicados=Count("id", filter=Q(clicado_em__isnull=False)),
                     falhas=Count("id", filter=Q(estado__in=[EstadoEnvio.FALHOU, EstadoEnvio.DEVOLVIDO])),
                     fila=Count("id", filter=Q(estado=EstadoEnvio.FILA)),
                     barrados=Count("id", filter=Q(estado=EstadoEnvio.INVALIDO)))
    base = r["enviados"] or 0
    r["taxa_abertura"] = round(100 * r["abertos"] / base) if base else 0
    r["taxa_clique"] = round(100 * r["clicados"] / base) if base else 0
    return r


@exige_sessao("emails")
def lista(request):
    campanhas = list(Campanha.objects.filter(empresa=request.empresa).order_by("-criado_em")[:200])
    contas = {r["campanha_id"]: r for r in Envio.objects.filter(campanha__in=campanhas).values("campanha_id").annotate(
        enviados=Count("id", filter=Q(estado=EstadoEnvio.ENVIADO)), abertos=Count("id", filter=Q(aberto_em__isnull=False)),
        clicados=Count("id", filter=Q(clicado_em__isnull=False))).order_by()}
    for c in campanhas:
        r = contas.get(c.id, {})
        c.enviados, c.abertos, c.clicados = r.get("enviados", 0), r.get("abertos", 0), r.get("clicados", 0)
        c.taxa = round(100 * c.abertos / c.enviados) if c.enviados else None
        c.classe = CLASSE[c.status]
    return render(request, "marketing/campanhas.html", {"campanhas": campanhas, "pode_criar": pode_agir(request, "emails", "criar")})


def _form(request, c=None, acao_url="/admin/marketing/campanhas/nova", **extra):
    empresa = request.empresa
    publico = (c.publico if c else None) or {"quem": "todos"}
    return render(request, "marketing/campanha_form.html", {
        "c": c, "publico": publico, "quem": QUEM, "acao_url": acao_url,
        "modelos": ModeloEmail.objects.filter(empresa=empresa, ativo=True),
        "etiquetas": Etiqueta.objects.filter(empresa=empresa).order_by("nome"),
        "segmentos": Segmento.objects.filter(empresa=empresa),
        "ab_amostras": ab.AMOSTRAS, "ab_criterios": ab.CRITERIOS, "ab_minimo": ab.MINIMO_PUBLICO,
        "configurado": sv.config_de(empresa) is not None, "dia_sugerido": _dia_sugerido(request), **extra})


def _dia_sugerido(request) -> str:
    try:
        return datetime.strptime(request.GET.get("dia") or "", "%Y-%m-%d").strftime("%Y-%m-%dT09:00")
    except ValueError:
        return ""


@exige_sessao("emails", "criar")
def nova(request):
    if request.method != "POST":
        return _form(request)
    return _salvar(request, None)


@exige_sessao("emails", "editar")
def editar(request, cid):
    c = _campanha(request, cid)
    if c.status not in (StatusCampanha.RASCUNHO, StatusCampanha.AGENDADA):
        return redirect(f"/admin/marketing/campanhas/{c.id}")
    if request.method != "POST":
        return _form(request, c, acao_url=f"/admin/marketing/campanhas/{c.id}/editar")
    return _salvar(request, c)


def _salvar(request, c):
    f, empresa = request.POST, request.empresa
    nome = txt(f, "nome", 120)
    modelo = ModeloEmail.objects.filter(id=f.get("modelo"), empresa=empresa, ativo=True).first()
    novo = c is None
    url = "/admin/marketing/campanhas/nova" if novo else f"/admin/marketing/campanhas/{c.id}/editar"
    c = c or Campanha(empresa=empresa, criado_por=request.usuario)
    c.nome, c.modelo, c.publico = nome, modelo, _publico(f)
    if not nome or modelo is None:
        return _form(request, c, acao_url=url, erro="Dê um nome à campanha e escolha o modelo de e-mail.")
    c.assunto, c.pre_cabecalho, c.blocos = modelo.assunto, modelo.pre_cabecalho, modelo.blocos
    erro_ab = _ler_ab(f, c)
    if erro_ab:
        return _form(request, c, acao_url=url, erro=erro_ab)
    acao = f.get("acao") or "rascunho"
    if acao in ("enviar", "agendar"):
        if sv.config_de(empresa) is None:
            return _form(request, c, acao_url=url, erro="Configure o envio de e-mail antes de enviar.")
        n = len(sv.destinatarios(empresa, c.publico))
        if not n:
            return _form(request, c, acao_url=url, erro="Ninguém neste público pode receber (precisa ter e-mail e ter aceitado marketing).")
        if c.tem_ab and n < ab.MINIMO_PUBLICO:
            return _form(request, c, acao_url=url, erro=f"O teste A/B precisa de pelo menos {ab.MINIMO_PUBLICO} pessoas "
                                                         f"no público (hoje são {n}). Desligue o teste ou amplie o público.")
    if acao == "agendar":
        try:
            quando = timezone.make_aware(datetime.strptime(f.get("agendada_para") or "", "%Y-%m-%dT%H:%M"))
        except ValueError:
            return _form(request, c, acao_url=url, erro="Informe data e hora do envio.")
        if quando < timezone.now():
            return _form(request, c, acao_url=url, erro="A data do envio já passou.")
        c.status, c.agendada_para = StatusCampanha.AGENDADA, quando
    elif acao == "enviar":
        c.status, c.agendada_para = StatusCampanha.AGENDADA, timezone.now()
    else:
        c.status, c.agendada_para = StatusCampanha.RASCUNHO, None
    c.save()
    registrar(request, "CRIAR" if novo else "EDITAR", "Campanha", f"{c.nome} ({c.get_status_display()})")
    if acao == "enviar":
        enfileirar("marketing.disparar_campanha", empresa=empresa, chave=f"campanha:{c.id}", campanha_id=c.id)
    return redirect(f"/admin/marketing/campanhas/{c.id}")


def _ler_ab(f, c) -> str:
    """Lê o teste A/B do formulário para a campanha. Devolve o erro, se houver."""
    c.ab_vencedor, c.ab_decidido_em = "", None
    if not f.get("ab"):
        c.assunto_b, c.ab_amostra = "", 0
        return ""
    c.assunto_b = txt(f, "assunto_b", 200)
    try:
        c.ab_amostra = int(f.get("ab_amostra") or 20)
        c.ab_horas = max(1, min(48, int(f.get("ab_horas") or 4)))
    except ValueError:
        return "Revise a amostra e o tempo do teste A/B."
    c.ab_amostra = c.ab_amostra if c.ab_amostra in ab.AMOSTRAS else 20
    c.ab_criterio = f.get("ab_criterio") if f.get("ab_criterio") in ab.CRITERIOS else "aberturas"
    if not c.assunto_b:
        return "Escreva o assunto B do teste."
    if c.assunto_b.strip().lower() == (c.assunto or "").strip().lower():
        return "O assunto B precisa ser diferente do assunto do modelo."
    return ""


@require_POST
@exige_sessao("emails", "editar")
def decidir_ab_agora(request, cid):
    c = _campanha(request, cid)
    v = ab.decidir(c)
    if v:
        registrar(request, "EDITAR", "Campanha", f"{c.nome}: teste A/B decidido ({v.upper()})")
    return redirect(f"/admin/marketing/campanhas/{c.id}")


@exige_acao("emails", "ver")
def contar_publico(request):
    n = len(sv.destinatarios(request.empresa, _publico(request.GET)))
    return JsonResponse({"total": n})


@exige_sessao("emails")
def detalhe(request, cid):
    c = _campanha(request, cid)
    envios = Envio.objects.filter(campanha=c)
    filtro = request.GET.get("filtro") or ""
    qs = envios.select_related("pessoa", "contato")
    if filtro == "abertos":
        qs = qs.filter(aberto_em__isnull=False)
    elif filtro == "clicados":
        qs = qs.filter(clicado_em__isnull=False)
    elif filtro == "falhas":
        qs = qs.filter(estado__in=[EstadoEnvio.FALHOU, EstadoEnvio.DEVOLVIDO, EstadoEnvio.SUPRIMIDO, EstadoEnvio.INVALIDO])
    saidas = Supressao.objects.filter(envio__campanha=c).count()
    return render(request, "marketing/campanha.html", {
        "c": c, "classe": CLASSE[c.status], "r": resultados(envios), "descadastros": saidas, "filtro": filtro,
        "envios": qs.order_by("-aberto_em", "email")[:500], "pode_editar": pode_agir(request, "emails", "editar"),
        "ab": ab.placar(c) if c.tem_ab and c.iniciada_em else None,
        "ab_decidir_em": (c.iniciada_em + timedelta(hours=c.ab_horas)) if c.tem_ab and c.iniciada_em else None,
        "publico_previsto": len(sv.destinatarios(request.empresa, c.publico or {})) if c.status in ("rascunho", "agendada") else None})


@require_POST
@exige_sessao("emails", "editar")
def cancelar(request, cid):
    c = _campanha(request, cid)
    if c.status in (StatusCampanha.AGENDADA, StatusCampanha.ENVIANDO):
        c.status = StatusCampanha.CANCELADA
        c.save(update_fields=["status"])
        Envio.objects.filter(campanha=c, estado=EstadoEnvio.FILA).delete()
        registrar(request, "EDITAR", "Campanha", f"{c.nome}: cancelada")
    return redirect(f"/admin/marketing/campanhas/{c.id}")


@require_POST
@exige_sessao("emails", "excluir")
def excluir(request, cid):
    c = _campanha(request, cid)
    if c.status == StatusCampanha.RASCUNHO:
        registrar(request, "EXCLUIR", "Campanha", c.nome)
        c.delete()
    return redirect("/admin/marketing/campanhas")


@exige_sessao("emails")
def descadastros(request):
    lista = Supressao.objects.filter(empresa=request.empresa).order_by("-criado_em")[:500]
    return render(request, "marketing/descadastros.html", {"lista": lista})


@exige_sessao("emails")
def escolher_tipo(request):
    """Nova campanha: primeiro o tipo (e-mail, redes sociais, cadência, anúncios), depois a tela de cada um."""
    from nucleo.modulos import ligado
    from nucleo.permissoes import pode

    u, emp = request.usuario, request.empresa
    tipos = [
        {"chave": "email", "nome": "E-mail marketing", "cor": "#0f766e", "sigla": "@",
         "texto": "Um e-mail para uma lista ou segmento de contatos, com aberturas, cliques e descadastro automático.",
         "url": "/admin/marketing/campanhas/nova", "pode": pode(u, "emails", "criar")},
        {"chave": "redes", "nome": "Redes sociais", "cor": "#1877f2", "sigla": "#",
         "texto": "Um post agendado para Facebook, Instagram, LinkedIn, YouTube, TikTok, X, Pinterest, Threads, "
                  "Google e Telegram de uma vez.",
         "url": "/admin/marketing/redes/novo", "pode": pode(u, "redes", "criar")},
        {"chave": "cadencia", "nome": "Cadência (sequência)", "cor": "#7c3aed", "sigla": "↻",
         "texto": "Vários e-mails e tarefas em dias seguidos para cada contato; para sozinha quando ele responde.",
         "url": "/admin/marketing/cadencias/nova", "pode": pode(u, "cadencias", "criar")},
        {"chave": "anuncios", "nome": "Anúncios (Google Ads e Meta Ads)", "cor": "#ea580c", "sigla": "Ad",
         "texto": "Os anúncios são criados no Google Ads ou no Gerenciador de Anúncios da Meta. Aqui você liga o "
                  "formulário dos anúncios ao CRM (os leads entram sozinhos) e gera o link rastreável.",
         "url": "/admin/leads/formularios" if ligado(emp, "leads") else "", "pode": pode(u, "leads", "ver"),
         "botao": "Ligar formulários dos anúncios"},
        {"chave": "whatsapp", "nome": "WhatsApp em massa", "cor": "#16a34a", "sigla": "W",
         "texto": "Pela regra da Meta, envio em massa só com a API oficial e modelos aprovados. Em breve aqui; por "
                  "enquanto, use as mensagens modelo na conversa de cada contato.", "url": "", "pode": False,
         "breve": True},
    ]
    return render(request, "marketing/campanha_tipo.html", {"tipos": tipos})
