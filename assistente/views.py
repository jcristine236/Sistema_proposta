"""Telas do assistente de IA: lista de sugestões (os "toques"), gerar na hora, usar/lembrar/descartar e a
configuração da empresa."""

from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from assistente import ia, servicos
from assistente.models import Situacao, Sugestao, Tipo
from conversas.ouvintes import visiveis
from nucleo.auth import exige_sessao, pode_agir
from nucleo.limite import permitir

FILTROS = [("minhas", "Para mim"), ("todas", "Todas"), ("feitas", "Já tratadas")]


def _voltar(valor: str) -> str:
    return valor if valor.startswith("/admin/") and "//" not in valor else "/admin/assistente"


def _erro(request, voltar, msg):
    request.session["ia_erro"] = msg
    return redirect(voltar)


def _sugestao(request, sid) -> Sugestao:
    s = Sugestao.objects.filter(empresa=request.empresa, id=sid,
                                conversa__in=visiveis(request.empresa, request.usuario)) \
        .select_related("conversa", "pessoa", "contato").first()
    if s is None:
        raise Http404
    return s


@exige_sessao("assistente")
def lista(request):
    empresa, u = request.empresa, request.usuario
    ver = request.GET.get("ver") if request.GET.get("ver") in dict(FILTROS) else "minhas"
    servicos.vencer_superadas(empresa)
    qs = Sugestao.objects.filter(empresa=empresa, conversa__in=visiveis(empresa, u)) \
        .select_related("conversa", "pessoa", "contato", "responsavel")
    if ver == "feitas":
        qs = qs.exclude(situacao=Situacao.PENDENTE).exclude(situacao=Situacao.VENCIDA).order_by("-atualizado_em")
    else:
        qs = qs.filter(situacao=Situacao.PENDENTE)
        if ver == "minhas":
            qs = qs.filter(responsavel=u)
    lista = list(qs[:60])
    agora = timezone.now()
    for s in lista:
        s.atrasada = s.situacao == Situacao.PENDENTE and s.enviar_em and s.enviar_em < agora
        s.nome = (s.pessoa.nome if s.pessoa else s.conversa.nome) or s.conversa.email or "Lead"
        s.canal_nome = servicos.NOMES_CANAL.get(s.canal, s.canal)
    cfg = servicos.config(empresa)
    gasto = servicos.uso(empresa)
    return render(request, "assistente/lista.html", {
        "lista": lista, "ver": ver, "filtros": FILTROS, "cfg": cfg,
        "usadas": gasto.sugestoes if gasto else 0, "indisponivel": servicos.disponivel(empresa),
        "pode_usar": pode_agir(request, "assistente", "usar"),
        "pode_configurar": pode_agir(request, "assistente", "configurar"),
        "erro": request.session.pop("ia_erro", ""), "ok": request.session.pop("ia_ok", ""),
    })


@exige_sessao("assistente", "usar")
@require_POST
def gerar(request):
    """Pede agora uma sugestão para a conversa (o vendedor clicou em "Sugerir resposta")."""
    voltar = _voltar(request.POST.get("voltar", ""))
    c = visiveis(request.empresa, request.usuario).filter(id=request.POST.get("conversa", "")).select_related(
        "contato", "pessoa", "pessoa__organizacao", "responsavel").first()
    if c is None:
        raise Http404
    if not permitir(f"ia:{request.usuario.id}", 30, 3600):
        return _erro(request, voltar, "Muitas sugestões pedidas em pouco tempo. Espere alguns minutos.")
    tipo = Tipo.RESPOSTA if request.POST.get("tipo") == Tipo.RESPOSTA else Tipo.RETOMADA
    try:
        servicos.gerar(c, tipo, pedido_por=request.usuario)
    except ia.ErroIA as e:
        return _erro(request, voltar, str(e))
    return redirect(voltar + ("#ia" if "#" not in voltar else ""))


@exige_sessao("assistente", "usar")
@require_POST
def acao(request, sid):
    s = _sugestao(request, sid)
    voltar = _voltar(request.POST.get("voltar", ""))
    o = request.POST.get("acao")
    try:
        opcao = int(request.POST.get("opcao", "0"))
    except ValueError:
        opcao = 0
    if not 0 <= opcao < len(s.opcoes):
        opcao = 0
    if o == "descartar":
        s.situacao = Situacao.DESCARTADA
        s.save(update_fields=["situacao", "atualizado_em"])
        return redirect(voltar)
    if o == "lembrar":
        servicos.criar_lembrete(s, opcao, request.usuario)
        quando = timezone.localtime(s.enviar_em).strftime("%d/%m às %H:%M") if s.enviar_em else ""
        request.session["ia_ok" if voltar.startswith("/admin/assistente") else "conversas_ok"] = \
            f"Lembrete criado na sua agenda para {quando}."
        return redirect(voltar)
    if o == "usar":
        # Leva o texto para a tela de envio: o vendedor revisa e envia (a IA nunca envia sozinha)
        request.session["conversas_rascunho"] = s.opcoes[opcao]["texto"]
        s.situacao = Situacao.USADA
        s.save(update_fields=["situacao", "atualizado_em"])
        return redirect(servicos.destino_do_texto(s))
    raise Http404


@exige_sessao("assistente", "configurar")
def configurar(request):
    empresa = request.empresa
    cfg = servicos.config(empresa)
    erro = ""
    if request.method == "POST":
        p = request.POST

        def numero(nome, minimo, maximo, padrao):
            try:
                return min(max(int(p.get(nome, padrao)), minimo), maximo)
            except (TypeError, ValueError):
                return padrao

        cfg.ativo = bool(p.get("ativo"))
        cfg.sugerir_respostas = bool(p.get("sugerir_respostas"))
        cfg.dias_sem_resposta = numero("dias_sem_resposta", 1, 60, 3)
        cfg.hora_inicio = numero("hora_inicio", 0, 23, 8)
        cfg.hora_fim = numero("hora_fim", 1, 24, 18)
        cfg.limite_mes = numero("limite_mes", 0, 100000, 300)
        cfg.tom = (p.get("tom") or "").strip()[:200]
        cfg.sobre = (p.get("sobre") or "").strip()[:5000]
        if cfg.hora_fim <= cfg.hora_inicio:
            erro = "O fim do horário comercial precisa ser depois do início."
        else:
            cfg.save()
            request.session["ia_ok"] = "Configuração salva."
            return redirect("/admin/assistente/config")
    gasto = servicos.uso(empresa)
    return render(request, "assistente/config.html", {
        "cfg": cfg, "erro": erro, "ok": request.session.pop("ia_ok", ""), "uso": gasto,
        "instalado": ia.configurada(),
    })
