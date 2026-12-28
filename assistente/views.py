"""Telas do assistente de IA: lista de sugestões (os "toques"), gerar na hora, usar/lembrar/descartar e a
configuração da empresa."""

from datetime import timedelta

from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from assistente import ia, servicos
from assistente.ia import NOMES_METODOS
from assistente.models import Material, Situacao, Sugestao, Tipo, TipoMaterial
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
    lista = servicos.preparar(list(qs[:60]))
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
        "resultados": servicos.resultados(empresa), "n_materiais": Material.objects.filter(
            empresa=empresa, ativo=True).count(),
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
        servicos.marcar_usada(s, opcao)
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
        cfg.modo_estrito = bool(p.get("modo_estrito"))
        cfg.metodo = p.get("metodo") if p.get("metodo") in dict(NOMES_METODOS) else ""
        cfg.intervalos = servicos.ler_intervalos(p.get(f"toque{i}") for i in range(2, servicos.MAX_TOQUES + 1))
        cfg.encerramento = bool(p.get("encerramento"))
        cfg.apos_sequencia = "followup" if p.get("apos_sequencia") == "followup" else "parar"
        cfg.desconto_max = numero("desconto_max", 0, 100, 15)
        cfg.desconto_aprovacao = (p.get("desconto_aprovacao") or "").strip()[:120] or "o gestor"
        cfg.desconto_por_ultimo = bool(p.get("desconto_por_ultimo"))
        cfg.depois_dias = numero("depois_dias", 1, 365, 30)
        cfg.uma_pergunta = bool(p.get("uma_pergunta"))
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
        "instalado": ia.configurada(), "metodos": NOMES_METODOS,
        "toques": _campos_toques(cfg), "regras": servicos.regras_time(cfg),
        "n_materiais": Material.objects.filter(empresa=empresa, ativo=True).count(),
    })


def _campos_toques(cfg) -> list[tuple[int, str]]:
    """(nº do toque, dias) dos toques 2 em diante, com campos vazios até o máximo."""
    seq = servicos.toques(cfg)[1:]
    return [(i, str(seq[i - 2]) if i - 2 < len(seq) else "") for i in range(2, servicos.MAX_TOQUES + 1)]


# ---- Playbook comercial ----------------------------------------------------------------------------

def _etapas(empresa) -> list[str]:
    try:
        from comercial.models import Etapa
    except ImportError:
        return []
    return sorted(set(Etapa.objects.filter(funil__empresa=empresa).values_list("nome", flat=True)))


@exige_sessao("assistente")
def playbook(request):
    empresa = request.empresa
    tipo = request.GET.get("tipo") if request.GET.get("tipo") in dict(TipoMaterial.choices) else ""
    qs = Material.objects.filter(empresa=empresa)
    if tipo:
        qs = qs.filter(tipo=tipo)
    if request.GET.get("q"):
        q = request.GET["q"].strip()[:100]
        qs = qs.filter(Q(titulo__icontains=q) | Q(conteudo__icontains=q) | Q(quando__icontains=q))
    materiais = list(qs.order_by("-ativo", "tipo", "numero"))
    res = servicos.resultados(empresa)
    for m in materiais:
        m.res = res["materiais"].get(m.numero)
    grupos = []
    for k, nome in TipoMaterial.choices:
        itens = [m for m in materiais if m.tipo == k]
        if itens:
            grupos.append((nome, itens))
    faltas = (Sugestao.objects.filter(empresa=empresa, criado_em__gte=timezone.now() - timedelta(days=30))
              .exclude(sem_material="").values_list("sem_material", flat=True).order_by("-criado_em")[:8])
    return render(request, "assistente/playbook.html", {
        "grupos": grupos, "tipos": TipoMaterial.choices, "tipo": tipo, "q": request.GET.get("q", ""),
        "total": Material.objects.filter(empresa=empresa).count(), "res": res, "faltas": list(dict.fromkeys(faltas)),
        "pode_editar": pode_agir(request, "assistente", "configurar"), "cfg": servicos.config(empresa),
        "ok": request.session.pop("ia_ok", ""),
        "partida": len(servicos.playbook_de_partida(empresa)),
    })


@exige_sessao("assistente", "configurar")
def partida(request):
    if request.method != "POST":
        return redirect("/admin/assistente/playbook")
    n = servicos.carregar_partida(request.empresa, request.usuario)
    request.session["ia_ok"] = (f"{n} material(is) de partida incluído(s). Revise e ajuste com o jeito do seu time."
                                if n else "O playbook já tem todos os materiais de partida.")
    return redirect("/admin/assistente/playbook")


@exige_sessao("assistente", "configurar")
def material(request, numero=None):
    empresa = request.empresa
    m = None
    if numero is not None:
        m = Material.objects.filter(empresa=empresa, numero=numero).first()
        if m is None:
            raise Http404
    erro = ""
    if request.method == "POST":
        p = request.POST
        if m is not None and p.get("acao") == "excluir":
            m.delete()
            request.session["ia_ok"] = f"Material nº {numero} excluído."
            return redirect("/admin/assistente/playbook")
        dados = {"tipo": p.get("tipo") if p.get("tipo") in dict(TipoMaterial.choices) else TipoMaterial.OBJECAO,
                 "titulo": (p.get("titulo") or "").strip()[:120], "quando": (p.get("quando") or "").strip()[:300],
                 "etapa": (p.get("etapa") or "").strip()[:60], "conteudo": (p.get("conteudo") or "").strip()[:8000],
                 "ativo": bool(p.get("ativo"))}
        if not dados["titulo"] or not dados["conteudo"]:
            erro = "Preencha o título e o conteúdo."
        else:
            if m is None:
                m = Material(empresa=empresa, numero=servicos.proximo_numero(empresa), criado_por=request.usuario)
            for k, v in dados.items():
                setattr(m, k, v)
            m.save()
            request.session["ia_ok"] = f"Material nº {m.numero} salvo."
            return redirect("/admin/assistente/playbook")
        v = dados
    else:
        v = m or {"tipo": request.GET.get("tipo") or TipoMaterial.OBJECAO, "ativo": True,
                  "quando": request.GET.get("quando", "")[:300]}
    return render(request, "assistente/material.html", {
        "m": m, "v": v, "erro": erro, "tipos": TipoMaterial.choices, "etapas": _etapas(empresa),
    })
