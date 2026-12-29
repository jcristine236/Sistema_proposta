"""Cadências: passos, regras de saída, inscrição de contatos e acompanhamento."""

from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from agenda.models import TipoTarefa
from contatos.models import Contato, Etiqueta, Pessoa, Segmento
from marketing import cadencias as cd
from marketing.envio import config_de
from marketing.models import Cadencia, EstadoInscricao, Inscricao, ModeloEmail, Passo, TipoPasso
from marketing.revisao import revisar
from marketing.views import registrar
from nucleo.auth import exige_sessao, filtro_escopo, pode_agir
from painel.views.cadastros import txt

CLASSE = {"ativa": "ABERTA", "pausada": "PUBLICADA", "concluida": "ACEITA", "saiu": "EXPIRADA"}


def _cad(request, cid) -> Cadencia:
    c = Cadencia.objects.filter(id=cid, empresa=request.empresa).first()
    if c is None:
        raise Http404
    return c


def _voltar(c, ancora=""):
    return redirect(f"/admin/marketing/cadencias/{c.id}{ancora}")


@exige_sessao("cadencias")
def lista(request):
    escopo = filtro_escopo(request, "cadencias", "responsavel")
    cads = Cadencia.objects.filter(empresa=request.empresa).annotate(
        n_passos=Count("passos", distinct=True),
        ativas=Count("inscricoes", filter=Q(inscricoes__estado=EstadoInscricao.ATIVA) &
                     Q(inscricoes__in=Inscricao.objects.filter(escopo)), distinct=True)).order_by("-ativa", "nome")
    return render(request, "marketing/cadencias.html", {"cadencias": cads, "pode_criar": pode_agir(request, "cadencias", "criar")})


@require_POST
@exige_sessao("cadencias", "criar")
def nova(request):
    nome = txt(request.POST, "nome", 120) or "Nova cadência"
    c = Cadencia.objects.create(empresa=request.empresa, nome=nome, criado_por=request.usuario,
                                sair_quando=dict(cd.SAIDAS_PADRAO))
    registrar(request, "CRIAR", "Cadência", nome)
    return _voltar(c)


@exige_sessao("cadencias")
def detalhe(request, cid):
    c = _cad(request, cid)
    empresa = request.empresa
    estado = request.GET.get("estado") if request.GET.get("estado") in EstadoInscricao.values else "ativa"
    inscricoes = Inscricao.objects.filter(filtro_escopo(request, "cadencias", "responsavel"), cadencia=c) \
        .select_related("responsavel")
    contagem = dict(inscricoes.values_list("estado").annotate(n=Count("id")).order_by())
    passos = list(c.passos.select_related("modelo"))
    lista = list(inscricoes.filter(estado=estado).order_by("proximo_em", "-criado_em")[:300])
    for i in lista:
        i.classe = CLASSE[i.estado]
        i.passo_nome = (passos[i.passo_atual].get_tipo_display() if i.passo_atual < len(passos) else "")
    q = txt(request.GET, "q", 80)
    achados = []
    if q and pode_agir(request, "cadencias", "editar"):
        busca = Q(nome__icontains=q) | Q(email__icontains=q)
        for p in Pessoa.objects.filter(busca, empresa=empresa, excluido_em__isnull=True).select_related("organizacao")[:15]:
            achados.append({"tipo": "pessoa", "id": p.id, "nome": p.nome, "email": p.email or "",
                            "extra": p.organizacao.organizacao if p.organizacao else ""})
        for o in Contato.objects.filter(Q(organizacao__icontains=q) | Q(email__icontains=q), empresa=empresa,
                                        excluido_em__isnull=True)[:15]:
            achados.append({"tipo": "empresa", "id": o.id, "nome": o.organizacao, "email": o.email or "", "extra": "Empresa"})
    return render(request, "marketing/cadencia.html", {
        "c": c, "publicos": cd.PUBLICOS, "passos": passos, "inscricoes": lista, "estado": estado, "q": q, "achados": achados,
        "estados": [(k, r, contagem.get(k, 0)) for k, r in EstadoInscricao.choices],
        "modelos": ModeloEmail.objects.filter(empresa=empresa, ativo=True), "tipos_passo": TipoPasso.choices,
        "tipos_tarefa": TipoTarefa.choices, "saidas": [(k, r, (c.sair_quando or {}).get(k, False)) for k, r in cd.SAIDAS.items()],
        "etiquetas": Etiqueta.objects.filter(empresa=empresa).order_by("nome"),
        "segmentos": Segmento.objects.filter(empresa=empresa),
        "pode_editar": pode_agir(request, "cadencias", "editar"), "msg": request.GET.get("msg", "")[:300],
        "horas": range(0, 25), "revisao": revisar(c, passos, config_de(empresa))})


@require_POST
@exige_sessao("cadencias", "editar")
def salvar(request, cid):
    c, f = _cad(request, cid), request.POST
    c.nome = txt(f, "nome", 120) or c.nome
    c.descricao = txt(f, "descricao", 250)
    c.ativa = bool(f.get("ativa"))
    c.dias_uteis = bool(f.get("dias_uteis"))
    try:
        ini, fim = int(f.get("hora_inicio") or 8), int(f.get("hora_fim") or 18)
    except ValueError:
        ini, fim = 8, 18
    c.hora_inicio, c.hora_fim = max(0, min(ini, 22)), max(1, min(fim, 24))
    if c.hora_fim <= c.hora_inicio:
        c.hora_fim = c.hora_inicio + 1
    c.sair_quando = {k: bool(f.get(f"sair_{k}")) for k in cd.SAIDAS}
    c.estilo = "marketing" if f.get("estilo") == "marketing" else "pessoal"
    c.publico = f.get("publico") if f.get("publico") in cd.PUBLICOS else "prospeccao"
    c.rastrear_aberturas, c.rastrear_cliques = bool(f.get("rastrear_aberturas")), bool(f.get("rastrear_cliques"))
    c.texto_saida = txt(f, "texto_saida", 200)
    c.save()
    registrar(request, "EDITAR", "Cadência", c.nome)
    return _voltar(c)


@require_POST
@exige_sessao("cadencias", "editar")
def passo(request, cid):
    c, f = _cad(request, cid), request.POST
    p = c.passos.filter(id=f.get("id")).first() if f.get("id") else Passo(cadencia=c, ordem=c.passos.count())
    tipo = f.get("tipo") if f.get("tipo") in TipoPasso.values else TipoPasso.EMAIL
    try:
        espera = max(0, min(int(f.get("espera_dias") or 0), 90))
    except ValueError:
        espera = 0
    p.tipo, p.espera_dias = tipo, espera
    p.modelo = ModeloEmail.objects.filter(id=f.get("modelo"), empresa=request.empresa).first() if tipo == "email" else None
    if tipo == "email" and p.modelo is None:
        return redirect(f"/admin/marketing/cadencias/{c.id}?msg=Escolha o modelo de e-mail do passo.#passos")
    p.tarefa_tipo = f.get("tarefa_tipo") if f.get("tarefa_tipo") in TipoTarefa.values else "ligar"
    p.tarefa_titulo = txt(f, "tarefa_titulo", 200)
    p.mesma_conversa = bool(f.get("mesma_conversa"))
    p.save()
    return _voltar(c, "#passos")


@require_POST
@exige_sessao("cadencias", "editar")
def passo_acao(request, cid, pid):
    c = _cad(request, cid)
    passos = list(c.passos.all())
    p = next((x for x in passos if x.id == pid), None)
    if p is None:
        raise Http404
    acao = request.POST.get("acao")
    if acao == "excluir":
        p.delete()
        passos.remove(p)
    elif acao in ("cima", "baixo"):
        i = passos.index(p)
        j = i - 1 if acao == "cima" else i + 1
        if 0 <= j < len(passos):
            passos[i], passos[j] = passos[j], passos[i]
    for n, x in enumerate(passos):
        if x.ordem != n:
            Passo.objects.filter(pk=x.pk).update(ordem=n)
    return _voltar(c, "#passos")


@require_POST
@exige_sessao("cadencias", "editar")
def inscrever(request, cid):
    c, f, empresa = _cad(request, cid), request.POST, request.empresa
    alvos = []
    if f.get("segmento"):
        from contatos import filtros as fl

        seg = Segmento.objects.filter(id=f.get("segmento"), empresa=empresa).first()
        if seg:
            pessoas = list(fl.pessoas(empresa, seg.filtros).select_related("organizacao")[:500])
            com_pessoa = {p.organizacao_id for p in pessoas}
            alvos = [("pessoa", p) for p in pessoas] + [
                ("empresa", o) for o in fl.empresas(empresa, seg.filtros)[:500] if o.id not in com_pessoa]
    elif f.get("etiqueta"):
        et = Etiqueta.objects.filter(id=f.get("etiqueta"), empresa=empresa).first()
        if et:
            pessoas = list(Pessoa.objects.filter(Q(etiquetas=et) | Q(organizacao__etiquetas=et), empresa=empresa,
                                                 excluido_em__isnull=True).select_related("organizacao").distinct()[:500])
            com_pessoa = {p.organizacao_id for p in pessoas}
            alvos = [("pessoa", p) for p in pessoas] + [
                ("empresa", o) for o in Contato.objects.filter(etiquetas=et, empresa=empresa, excluido_em__isnull=True)[:500]
                if o.id not in com_pessoa]
    elif f.get("tipo") == "pessoa":
        p = Pessoa.objects.filter(id=f.get("id"), empresa=empresa, excluido_em__isnull=True).select_related("organizacao").first()
        alvos = [("pessoa", p)] if p else []
    elif f.get("tipo") == "empresa":
        o = Contato.objects.filter(id=f.get("id"), empresa=empresa, excluido_em__isnull=True).first()
        alvos = [("empresa", o)] if o else []
    ok, problemas = 0, []
    for tipo, r in alvos:
        i, problema = cd.inscrever(c, pessoa=r if tipo == "pessoa" else None, contato=r if tipo == "empresa" else None,
                                   responsavel=request.usuario)
        if i:
            ok += 1
        else:
            problemas.append(problema)
    msg = f"{ok} inscrito(s)."
    if problemas:
        msg += f" {len(problemas)} não entraram: " + "; ".join(problemas[:5]) + ("..." if len(problemas) > 5 else "")
    from urllib.parse import quote

    return redirect(f"/admin/marketing/cadencias/{c.id}?msg={quote(msg)}")


@require_POST
@exige_sessao("cadencias", "editar")
def inscricao_acao(request, cid, iid):
    c = _cad(request, cid)
    i = Inscricao.objects.filter(filtro_escopo(request, "cadencias", "responsavel"), id=iid, cadencia=c).first()
    if i is None:
        raise Http404
    acao = request.POST.get("acao")
    if acao == "pausar" and i.estado == EstadoInscricao.ATIVA:
        i.estado, i.proximo_em = EstadoInscricao.PAUSADA, None
        i.save(update_fields=["estado", "proximo_em"])
    elif acao == "retomar" and i.estado == EstadoInscricao.PAUSADA:
        from django.utils import timezone

        i.estado, i.proximo_em = EstadoInscricao.ATIVA, cd.ajustar(timezone.now(), c)
        i.save(update_fields=["estado", "proximo_em"])
    elif acao == "respondeu":
        cd.sair(i, cd.SAIDAS["respondeu"])
    elif acao == "remover":
        cd.sair(i, "Removido manualmente")
    return redirect(f"/admin/marketing/cadencias/{c.id}?estado={request.POST.get('voltar_estado') or 'ativa'}")


@require_POST
@exige_sessao("cadencias", "excluir")
def excluir(request, cid):
    c = _cad(request, cid)
    if c.inscricoes.filter(estado__in=[EstadoInscricao.ATIVA, EstadoInscricao.PAUSADA]).exists():
        return redirect(f"/admin/marketing/cadencias/{c.id}?msg=Tire os inscritos ativos antes de excluir (ou desative a cadência).")
    registrar(request, "EXCLUIR", "Cadência", c.nome)
    c.delete()
    return redirect("/admin/marketing/cadencias")
