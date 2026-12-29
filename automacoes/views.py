"""Telas das automações: visão geral, regras, editor (com modelos prontos), proteção de clientes e histórico."""

import copy
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from automacoes import motor
from automacoes.catalogo import ACOES, GATILHOS, MODELOS, NOMES_PARAMS, TIPOS_TAREFA, VARIAVEIS
from automacoes.models import Ajustes, Execucao, Regra
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from nucleo.eventos import consultar
from nucleo.models import Usuario
from nucleo.modulos import ligado
from nucleo.permissoes import pode

MAX_ACOES = 5


def _aviso(request, texto):
    request.session["auto_aviso"] = texto


def _descrever(r: Regra, etapas_por_id: dict, cadencias: dict) -> dict:
    g = GATILHOS.get(r.gatilho)
    p = r.params or {}
    quando = g.nome if g else r.gatilho
    if p.get("dias") and g and "dias" in g.params:
        quando = quando.replace("X dias", f"{p['dias']} dias")
        if "X" not in g.nome:
            quando += f" ({p['dias']} dias)"
    se = []
    if p.get("etapa_id"):
        se.append(f"etapa {etapas_por_id.get(p['etapa_id'], '?')}")
    elif p.get("funil_id"):
        se.append(f"funil {etapas_por_id.get(p['funil_id'], '?')}")
    if p.get("valor_min"):
        se.append(f"valor ≥ R$ {p['valor_min']}")
    if p.get("so_nao_abertas"):
        se.append("ainda não abriu")
    faz = []
    for a in r.acoes or []:
        t = a.get("tipo")
        if t == "tarefa":
            faz.append(f"tarefa “{a.get('titulo', '')}”")
        elif t == "mover":
            faz.append(f"mover para {etapas_por_id.get(a.get('etapa_id'), '?')}")
        elif t == "etiqueta":
            faz.append(f"etiqueta “{a.get('etiqueta', '')}”")
        elif t == "nota":
            faz.append("nota na linha do tempo")
        elif t == "cadencia":
            faz.append(f"cadência {cadencias.get(a.get('cadencia_id'), '?')}")
    disponivel = bool(g) and ligado(r.empresa, g.modulo) if g and g.modulo else bool(g)
    return {"r": r, "quando": quando, "se": se, "faz": faz, "grupo": g.grupo if g else "", "disponivel": disponivel}


def _etapas(empresa):
    funis = consultar("comercial.etapas", empresa, padrao=[])
    nomes = {}
    for f in funis:
        nomes[f["funil_id"]] = f["funil"]
        for e in f["etapas"]:
            nomes[e["id"]] = f"{f['funil']} › {e['nome']}"
    return funis, nomes


def _cadencias(empresa):
    return {c["id"]: c["nome"] for c in consultar("marketing.cadencias", empresa, padrao=[])}


@exige_sessao("automacoes")
def painel(request):
    empresa = request.empresa
    regras = list(Regra.objects.filter(empresa=empresa))
    desde = timezone.now() - timedelta(days=30)
    hist = Execucao.objects.filter(empresa=empresa, criado_em__gte=desde)
    tot = hist.aggregate(n=Count("id"), falhas=Count("id", filter=Q(ok=False)))
    funis, nomes = _etapas(empresa)
    cad = _cadencias(empresa)
    top = (hist.values("regra_id").annotate(n=Count("id")).order_by("-n")[:5])
    por_id = {r.id: r for r in regras}
    ajustes = Ajustes.objects.filter(empresa=empresa).first()
    usados = {r.gatilho for r in regras}
    return render(request, "automacoes/painel.html", {
        "kpis": [
            {"rotulo": "Regras ativas", "valor": sum(1 for r in regras if r.ativa), "sub": f"de {len(regras)} criadas"},
            {"rotulo": "Execuções (30 dias)", "valor": tot["n"], "sub": "tarefas, movimentos, etiquetas..."},
            {"rotulo": "Com aviso", "valor": tot["falhas"], "sub": "ações que não puderam ser feitas"},
            {"rotulo": "Proteção de clientes", "valor": "Ligada" if (ajustes is None or ajustes.proteger_clientes) else "Desligada",
             "sub": "cliente fora da prospecção"},
        ],
        "top": [{"regra": por_id[x["regra_id"]], "n": x["n"]} for x in top if x["regra_id"] in por_id],
        "recentes": list(hist.select_related("regra")[:8]),
        "sugestoes": [m for m in MODELOS if m["gatilho"] not in usados][:4],
        "pode_criar": pode(request.usuario, "automacoes", "criar"),
        "aviso": request.session.pop("auto_aviso", ""),
        "funis": funis, "nomes": nomes, "cad": cad,
    })


@exige_sessao("automacoes")
def lista(request):
    empresa = request.empresa
    _, nomes = _etapas(empresa)
    cad = _cadencias(empresa)
    regras = [_descrever(r, nomes, cad) for r in Regra.objects.filter(empresa=empresa).select_related("empresa")]
    return render(request, "automacoes/lista.html", {
        "regras": regras, "modelos": MODELOS, "aviso": request.session.pop("auto_aviso", ""),
        "pode_criar": pode(request.usuario, "automacoes", "criar"),
        "pode_editar": pode(request.usuario, "automacoes", "editar"),
    })


def _usuarios(empresa):
    return list(Usuario.objects.filter(Q(membros__empresa=empresa) | Q(todas_empresas=True), ativo=True)
                .distinct().order_by("nome"))


def _ler(request, empresa, funis, cad) -> tuple[dict, list[str]]:
    """Lê o formulário. Devolve (dados limpos, erros)."""
    P = request.POST
    erros = []
    nome = " ".join((P.get("nome") or "").split())[:120]
    g = GATILHOS.get(P.get("gatilho") or "")
    if not nome:
        erros.append("Dê um nome à automação.")
    if g is None:
        erros.append("Escolha quando a automação roda.")
        return {"nome": nome}, erros
    etapas_ok = {e["id"]: f["funil_id"] for f in funis for e in f["etapas"]}
    funis_ok = {f["funil_id"] for f in funis}
    params = {}
    if "dias" in g.params:
        try:
            params["dias"] = max(0, min(int(P.get("dias") or 0), 365))
        except ValueError:
            params["dias"] = 0
        if params["dias"] < 1 and g.chave != "fechamento_proximo" and g.chave != "proposta_vencendo":
            erros.append("Informe em quantos dias (1 ou mais).")
    if "etapa" in g.params and P.get("etapa_id") in etapas_ok:
        params["etapa_id"] = P["etapa_id"]
        params["funil_id"] = etapas_ok[P["etapa_id"]]
    elif "funil" in g.params and P.get("funil_id") in funis_ok:
        params["funil_id"] = P["funil_id"]
    if "valor_min" in g.params and (P.get("valor_min") or "").strip():
        try:
            v = Decimal(P["valor_min"].replace(".", "").replace(",", ".")) if "," in P["valor_min"] else Decimal(P["valor_min"])
            if v > 0:
                params["valor_min"] = float(v)
        except InvalidOperation:
            erros.append("Valor mínimo inválido.")
    if "so_nao_abertas" in g.params and P.get("so_nao_abertas"):
        params["so_nao_abertas"] = True

    acoes = []
    for i in range(MAX_ACOES):
        tipo = P.get(f"a{i}_tipo") or ""
        if tipo not in ACOES:
            continue
        a = {"tipo": tipo}
        if tipo == "tarefa":
            a["titulo"] = " ".join((P.get(f"a{i}_titulo") or "").split())[:200] or "Tarefa da automação"
            a["tarefa"] = P.get(f"a{i}_tarefa") if P.get(f"a{i}_tarefa") in TIPOS_TAREFA else "outro"
            try:
                a["em_dias"] = max(0, min(int(P.get(f"a{i}_em_dias") or 0), 90))
            except ValueError:
                a["em_dias"] = 0
        elif tipo == "mover":
            if P.get(f"a{i}_etapa_id") not in etapas_ok:
                erros.append("Escolha a etapa para onde mover o negócio.")
                continue
            a["etapa_id"] = P[f"a{i}_etapa_id"]
        elif tipo == "etiqueta":
            a["etiqueta"] = " ".join((P.get(f"a{i}_etiqueta") or "").split())[:40]
            if not a["etiqueta"]:
                erros.append("Informe o nome da etiqueta.")
                continue
        elif tipo == "nota":
            a["texto"] = (P.get(f"a{i}_texto") or "").strip()[:1000]
            if not a["texto"]:
                erros.append("Escreva o texto da nota.")
                continue
        elif tipo == "cadencia":
            if P.get(f"a{i}_cadencia_id") not in cad:
                erros.append("Escolha a cadência.")
                continue
            a["cadencia_id"] = P[f"a{i}_cadencia_id"]
        acoes.append(a)
    if not acoes and not erros:
        erros.append("Inclua pelo menos uma ação.")
    usuarios = {u.id: u for u in _usuarios(empresa)}
    resp = usuarios.get(P.get("responsavel_padrao") or "")
    return {"nome": nome, "gatilho": g.chave, "params": params, "acoes": acoes, "responsavel_padrao": resp,
            "ativa": bool(P.get("ativa"))}, erros


def _contexto_form(request, regra, erros=None):
    empresa = request.empresa
    funis, _ = _etapas(empresa)
    cad = _cadencias(empresa)
    acoes = list(regra.acoes or [])
    linhas = [acoes[i] if i < len(acoes) else {} for i in range(MAX_ACOES)]
    grupos = {}
    for g in GATILHOS.values():
        grupos.setdefault(g.grupo, []).append({"g": g, "ligado": not g.modulo or ligado(empresa, g.modulo)})
    return {
        "regra": regra, "novo": not regra.pk or regra._state.adding, "grupos": grupos, "erros": erros or [],
        "gatilhos_params": {k: g.params for k, g in GATILHOS.items()},
        "descricoes": {k: g.descricao for k, g in GATILHOS.items()},
        "funis": funis, "cadencias": cad, "acoes_cat": ACOES, "tipos_tarefa": TIPOS_TAREFA, "linhas": linhas,
        "usuarios": _usuarios(empresa), "variaveis": VARIAVEIS, "nomes_params": NOMES_PARAMS,
        "modelos": MODELOS, "p": regra.params or {},
    }


def _salvar(request, regra: Regra):
    empresa = request.empresa
    funis, _ = _etapas(empresa)
    dados, erros = _ler(request, empresa, funis, _cadencias(empresa))
    if erros:
        for k in ("nome", "gatilho", "params", "acoes"):
            if k in dados:
                setattr(regra, k, dados[k])
        return render(request, "automacoes/editar.html", _contexto_form(request, regra, erros))
    novo = regra._state.adding
    for k, v in dados.items():
        setattr(regra, k, v)
    if novo:
        regra.criado_por = request.usuario
    regra.save()
    auditar(request, usuario=request.usuario, empresa_id=empresa.id, acao="CRIAR" if novo else "EDITAR",
            entidade="Automação", entidade_id=regra.id, descricao=f"{regra.nome} ({GATILHOS[regra.gatilho].nome})")
    _aviso(request, f"Automação “{regra.nome}” salva{' e ligada' if regra.ativa else ' (pausada)'}.")
    return redirect("/admin/automacoes")


@exige_sessao("automacoes", "criar")
def nova(request):
    regra = Regra(empresa=request.empresa, ativa=True)
    if request.method == "POST":
        return _salvar(request, regra)
    m = next((x for x in MODELOS if x["id"] == request.GET.get("modelo")), None)
    if m:
        regra.nome, regra.gatilho = m["nome"], m["gatilho"]
        regra.params, regra.acoes = copy.deepcopy(m["params"]), copy.deepcopy(m["acoes"])
    elif request.GET.get("gatilho") in GATILHOS:
        regra.gatilho = request.GET["gatilho"]
    return render(request, "automacoes/editar.html", _contexto_form(request, regra))


@exige_sessao("automacoes", "editar")
def editar(request, rid):
    regra = Regra.objects.filter(empresa=request.empresa, id=rid).first()
    if regra is None:
        raise Http404
    if request.method == "POST":
        return _salvar(request, regra)
    return render(request, "automacoes/editar.html", _contexto_form(request, regra))


@exige_sessao("automacoes", "editar")
@require_POST
def alternar(request, rid):
    regra = Regra.objects.filter(empresa=request.empresa, id=rid).first()
    if regra is None:
        raise Http404
    regra.ativa = not regra.ativa
    regra.save(update_fields=["ativa", "atualizado_em"])
    _aviso(request, f"“{regra.nome}” {'ligada' if regra.ativa else 'pausada'}.")
    return redirect(request.POST.get("voltar") if request.POST.get("voltar") in ("/admin/automacoes/painel",) else "/admin/automacoes")


@exige_sessao("automacoes", "excluir")
@require_POST
def excluir(request, rid):
    regra = Regra.objects.filter(empresa=request.empresa, id=rid).first()
    if regra is None:
        raise Http404
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXCLUIR", entidade="Automação",
            entidade_id=regra.id, descricao=regra.nome)
    regra.delete()
    _aviso(request, "Automação excluída.")
    return redirect("/admin/automacoes")


@exige_sessao("automacoes", "editar")
@require_POST
def rodar(request, rid):
    """Roda agora a varredura de uma regra de tempo (sem esperar a próxima hora)."""
    regra = Regra.objects.filter(empresa=request.empresa, id=rid, ativa=True).first()
    if regra is None or not GATILHOS.get(regra.gatilho) or not GATILHOS[regra.gatilho].consulta:
        raise Http404
    antes = regra.execucoes
    motor.varrer_empresa(request.empresa)
    regra.refresh_from_db()
    n = regra.execucoes - antes
    _aviso(request, f"“{regra.nome}”: {n} caso(s) encontrado(s) agora." if n else
           f"“{regra.nome}”: nenhum caso novo agora (cada caso roda uma vez só).")
    return redirect("/admin/automacoes")


@exige_sessao("automacoes")
def historico(request):
    qs = Execucao.objects.filter(empresa=request.empresa).select_related("regra")
    rid = request.GET.get("regra") or ""
    if rid:
        qs = qs.filter(regra_id=rid)
    if request.GET.get("so") == "avisos":
        qs = qs.filter(ok=False)
    return render(request, "automacoes/historico.html", {
        "itens": list(qs[:300]), "regras": Regra.objects.filter(empresa=request.empresa), "rid": rid,
        "so": request.GET.get("so") or ""})


@exige_sessao("automacoes", "editar")
def protecao(request):
    a, _ = Ajustes.objects.get_or_create(empresa=request.empresa)
    if request.method == "POST":
        a.proteger_clientes = bool(request.POST.get("proteger"))
        etqs = [" ".join(x.split())[:40] for x in (request.POST.get("etiquetas") or "").split(",")]
        a.etiquetas_cliente = [x for x in dict.fromkeys(etqs) if x][:10]
        a.save()
        auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EDITAR",
                entidade="Proteção de clientes", descricao="ligada" if a.proteger_clientes else "desligada")
        _aviso(request, "Proteção de clientes salva.")
        return redirect("/admin/automacoes/protecao")
    return render(request, "automacoes/protecao.html", {"a": a, "aviso": request.session.pop("auto_aviso", ""),
                                                          "cadencias": consultar("marketing.cadencias_publico",
                                                                                 request.empresa, padrao=[])})
