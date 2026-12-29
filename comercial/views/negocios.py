"""Comercial: kanban por funil, lista, negócio (dados, itens, etapas, tarefas, linha do tempo)."""

import csv
import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from agenda.models import Compromisso, Tarefa, TipoCompromisso, TipoTarefa
from comercial import servicos as sv
from comercial.models import Etapa, Funil, ItemNegocio, MotivoPerda, Negocio, Status, TipoEtapa
from contatos import campos as cp
from contatos.models import Anexo, Atividade, Contato, Entidade, Etiqueta, Pessoa
from contatos.servicos import MAX_ANEXO, registrar_atividade, salvar_anexo
from nucleo.auditoria import auditar
from nucleo.auth import SEM_PERMISSAO, exige_acao, exige_sessao, filtro_escopo, pode_agir
from nucleo.eventos import consultar
from nucleo.limite import permitir
from nucleo.models import Usuario
from nucleo.permissoes import pode
from painel.views.cadastros import txt

PERM = "negocios"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
FILTROS = {"meus": "Meus", "hoje": "Hoje", "atrasados": "Atrasados", "sem_acao": "Sem próxima ação",
           "esfriando": "Esfriando"}


# ---- Utilidades -------------------------------------------------------------------

def decimal_br(v: str) -> Decimal | None:
    """'1.250,50' / '1250.5' / 'R$ 99' -> Decimal; vazio -> 0; inválido -> None."""
    v = (v or "").replace("R$", "").replace(" ", "").strip()
    if not v:
        return Decimal("0")
    if "," in v or re.fullmatch(r"\d{1,3}(\.\d{3})+", v):
        v = v.replace(".", "").replace(",", ".")
    try:
        d = Decimal(v)
    except InvalidOperation:
        return None
    if not d.is_finite() or d < 0 or d >= Decimal("1e10"):
        return None
    return d.quantize(Decimal("0.01"))


def _usuarios(empresa):
    return Usuario.objects.filter(Q(membros__empresa=empresa) | Q(todas_empresas=True), ativo=True,
                                  super_admin=False).distinct().order_by("nome")


def _visiveis(request):
    return Negocio.objects.filter(filtro_escopo(request, PERM, "responsavel"), excluido_em__isnull=True)


def _negocio(request, nid) -> Negocio:
    if not _ID.match(nid or ""):
        raise Http404
    n = _visiveis(request).select_related("funil", "etapa", "contato", "pessoa", "responsavel").filter(id=nid).first()
    if n is None:
        raise Http404
    return n


def _funis(request):
    funis = sv.garantir_inicio(request.empresa)
    return funis or list(Funil.objects.filter(empresa=request.empresa, ativo=True))


def _defs(empresa, funil_id):
    return cp.definicoes(empresa, Entidade.NEGOCIO, funil_id)


def _aplicar_filtros(request, qs):
    g = request.GET
    q = (g.get("q") or "").strip()[:80]
    if q:
        qs = qs.filter(Q(titulo__icontains=q) | Q(contato__organizacao__icontains=q) | Q(pessoa__nome__icontains=q))
    resp = g.get("responsavel") or ""
    if resp and _ID.match(resp):
        qs = qs.filter(responsavel_id=resp)
    etq = g.get("etiqueta") or ""
    if etq and _ID.match(etq):
        qs = qs.filter(etiquetas__id=etq)
    filtro = g.get("filtro") or ""
    qs = sv.com_sinais(qs)
    if filtro == "meus":
        qs = qs.filter(responsavel=request.usuario)
    elif filtro == "hoje":
        qs = qs.filter(hoje=True)
    elif filtro == "atrasados":
        qs = qs.filter(atrasada=True)
    elif filtro == "sem_acao":
        qs = qs.filter(status=Status.ABERTO, tem_proxima=False, atrasada=False)
    elif filtro == "esfriando":
        qs = qs.filter(sv.q_esfriando())
    return qs.distinct(), {"q": q, "responsavel": resp, "etiqueta": etq, "filtro": filtro}


# ---- Kanban ------------------------------------------------------------------------

@exige_sessao(PERM)
def inicio(request):
    funis = _funis(request)
    if not funis:
        return redirect("/admin/comercial/configurar")
    novo = "?novo=1" if request.GET.get("novo") else ""
    return redirect(f"/admin/comercial/funis/{funis[0].id}{novo}")


@exige_sessao(PERM)
def kanban(request, fid):
    funis = _funis(request)
    funil = next((f for f in funis if f.id == fid), None)
    if funil is None:
        raise Http404
    etapas = list(funil.etapas.all())
    desde = timezone.now() - timedelta(days=30)
    base = _visiveis(request).filter(funil=funil).filter(Q(status=Status.ABERTO) | Q(fechado_em__gte=desde))
    qs, filtros = _aplicar_filtros(request, base)
    negocios = list(qs.select_related("contato", "pessoa", "responsavel", "etapa").prefetch_related("etiquetas")
                    .order_by("posicao", "-criado_em"))
    agora = timezone.now()
    por_etapa = {e.id: [] for e in etapas}
    for n in negocios:
        n.esfriando = sv.esfriando(n, agora)
        n.sem_acao = n.status == Status.ABERTO and not n.tem_proxima and not n.atrasada
        if n.etapa_id in por_etapa:
            por_etapa[n.etapa_id].append(n)
    colunas = []
    for e in etapas:
        cards = por_etapa[e.id]
        mensal = sum((n.valor_mensal for n in cards), Decimal("0"))
        unico = sum((n.valor_unico for n in cards), Decimal("0"))
        colunas.append({"etapa": e, "cards": cards, "mensal": mensal, "unico": unico})
    abertos = [n for n in negocios if n.status == Status.ABERTO]
    previsao = sum((n.valor_total * Decimal(n.etapa.probabilidade) / 100 for n in abertos), Decimal("0"))
    u = request.usuario
    return render(request, "comercial/kanban.html", {
        "funis": funis, "funil": funil, "colunas": colunas, "filtros": filtros, "rotulos_filtro": FILTROS,
        "usuarios": _usuarios(request.empresa), "etiquetas": Etiqueta.objects.filter(empresa=request.empresa),
        "motivos": MotivoPerda.objects.filter(empresa=request.empresa, ativo=True),
        "total_abertos": len(abertos), "previsao": previsao,
        "pode_criar": pode(u, PERM, "criar"), "pode_editar": pode(u, PERM, "editar"),
        "pode_configurar": pode(u, "funis", "editar"),
        "compacto": request.COOKIES.get("crm_cartao") == "compacto",
    })


@require_POST
@exige_acao(PERM, "editar")
def mover(request, nid):
    """Arrastar no kanban: {"etapa": id, "ordem": [ids da coluna], "motivo": "..."} -> JSON."""
    try:
        d = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"erro": "Pedido inválido."}, status=400)
    n = _visiveis(request).filter(id=nid).select_related("etapa", "funil").first() if _ID.match(nid) else None
    etapa = Etapa.objects.filter(id=str(d.get("etapa") or ""), funil__empresa=request.empresa).select_related("funil").first()
    if n is None or etapa is None:
        return JsonResponse({"erro": "Negócio ou etapa não encontrado."}, status=404)
    try:
        sv.mover(n, etapa, request.usuario, motivo=str(d.get("motivo") or ""), detalhe=str(d.get("detalhe") or ""),
                 defs=_defs(request.empresa, etapa.funil_id))
    except sv.MovimentoInvalido as e:
        return JsonResponse({"erro": str(e), "faltam": e.faltam, "precisaMotivo": e.precisa_motivo,
                             "url": f"/admin/comercial/negocios/{n.id}"}, status=409)
    ordem = [i for i in (d.get("ordem") or []) if isinstance(i, str) and _ID.match(i)][:500]
    if ordem:
        ids = set(_visiveis(request).filter(id__in=ordem, etapa=etapa).values_list("id", flat=True))
        for pos, i in enumerate(ordem):
            if i in ids:
                Negocio.objects.filter(id=i).update(posicao=pos)
    return JsonResponse({"ok": True, "status": n.status})


# ---- Criar ------------------------------------------------------------------------

def _ler_vinculos(request, f):
    contato = pessoa = None
    cid, pid = txt(f, "contato_id", 40), txt(f, "pessoa_id", 40)
    if cid:
        contato = Contato.objects.filter(id=cid, empresa=request.empresa, excluido_em__isnull=True).first()
    if pid:
        pessoa = Pessoa.objects.filter(id=pid, empresa=request.empresa, excluido_em__isnull=True).first()
    novo_contato = txt(f, "novo_contato", 160)
    if not contato and novo_contato and pode_agir(request, "clientes", "criar"):
        contato = Contato.objects.create(empresa=request.empresa, organizacao=novo_contato, dono=request.usuario)
    nova_pessoa = txt(f, "nova_pessoa", 120)
    if not pessoa and nova_pessoa and pode_agir(request, "clientes", "criar"):
        pessoa = Pessoa.objects.create(empresa=request.empresa, nome=nova_pessoa, organizacao=contato,
                                       celular=txt(f, "nova_pessoa_celular", 20) or None,
                                       email=txt(f, "nova_pessoa_email", 160) or None, dono=request.usuario)
    if pessoa and not contato:
        contato = pessoa.organizacao
    return contato, pessoa


def _responsavel(request, f):
    uid = txt(f, "responsavel", 40)
    if uid:
        u = _usuarios(request.empresa).filter(id=uid).first()
        if u:
            return u
    return request.usuario


@require_POST
@exige_sessao(PERM, "criar")
def novo(request):
    f = request.POST
    etapa = Etapa.objects.filter(id=txt(f, "etapa", 40), funil__empresa=request.empresa,
                                 tipo=TipoEtapa.ABERTA).select_related("funil").first()
    if etapa is None:
        raise Http404
    titulo = txt(f, "titulo", 200)
    contato, pessoa = _ler_vinculos(request, f)
    if not titulo:
        titulo = (contato.organizacao if contato else pessoa.nome if pessoa else "")[:200]
    if not titulo:
        return redirect(f"/admin/comercial/funis/{etapa.funil_id}?aviso=Informe+o+t%C3%ADtulo+ou+o+cliente.")
    mensal, unico = decimal_br(txt(f, "valor_mensal", 20)), decimal_br(txt(f, "valor_unico", 20))
    primeiro = Negocio.objects.filter(etapa=etapa).order_by("posicao").first()
    n = Negocio.objects.create(empresa=request.empresa, funil=etapa.funil, etapa=etapa, titulo=titulo, contato=contato,
                               pessoa=pessoa, valor_mensal=mensal or 0, valor_unico=unico or 0,
                               responsavel=_responsavel(request, f), origem=txt(f, "origem", 60) or None,
                               posicao=(primeiro.posicao - 1) if primeiro else 0)
    registrar_atividade(request.empresa, titulo=f"Negócio criado: {n.titulo} ({etapa.funil.nome} · {etapa.nome})",
                        tipo="negocio", modulo="comercial", contato_id=n.contato_id, pessoa_id=n.pessoa_id,
                        registro_id=n.id, autor=request.usuario, link=f"/admin/comercial/negocios/{n.id}")
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="CRIAR", entidade="Negocio",
            entidade_id=n.id, descricao=n.titulo)
    if f.get("abrir") == "1":
        return redirect(f"/admin/comercial/negocios/{n.id}")
    return redirect(f"/admin/comercial/funis/{etapa.funil_id}")


# ---- Negócio -----------------------------------------------------------------------

def _tela(request, n, **msg):
    empresa = request.empresa
    defs = _defs(empresa, n.funil_id)
    agora = timezone.now()
    tarefas = Tarefa.objects.filter(empresa=empresa, modulo="comercial", registro_id=n.id).select_related("responsavel")
    u = request.usuario
    return render(request, "comercial/negocio.html", {
        "n": n, "etapas": list(n.funil.etapas.all()), "funis": Funil.objects.filter(empresa=empresa, ativo=True)
        .prefetch_related("etapas"),
        "campos_extras": cp.para_exibir(defs, msg.pop("campos", None) or n.campos),
        "etiquetas": Etiqueta.objects.filter(empresa=empresa), "marcadas": {e.id for e in n.etiquetas.all()},
        "usuarios": _usuarios(empresa), "motivos": MotivoPerda.objects.filter(empresa=empresa, ativo=True),
        "contatos": Contato.objects.filter(empresa=empresa, excluido_em__isnull=True).order_by("organizacao"),
        "pessoas": Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True).order_by("nome"),
        "itens": n.itens.all(), "produtos": consultar("catalogo.produtos", empresa),
        "categorias_produto": sorted({p["categoria"] for p in (consultar("catalogo.produtos", empresa) or [])}),
        "pode_cadastrar_produto": pode(request.usuario, "catalogo", "criar") and consultar("propostas.ligado", empresa,
                                                                                            padrao=False),
        "propostas": consultar("propostas.do_negocio", empresa, negocio_id=n.id),
        "tarefas_abertas": [t for t in tarefas if t.concluida_em is None],
        "tarefas_feitas": [t for t in tarefas if t.concluida_em][-10:],
        "compromissos": Compromisso.objects.filter(empresa=empresa, modulo="comercial", registro_id=n.id,
                                                   cancelado=False, inicio__gte=agora - timedelta(hours=2)),
        "atividades": Atividade.objects.filter(empresa=empresa, registro_id=n.id).select_related("autor")[:100],
        "anexos": Anexo.objects.filter(empresa=empresa, modulo="comercial", registro_id=n.id),
        "mudancas": n.mudancas.select_related("usuario"),
        "tipos_tarefa": TipoTarefa.choices, "tipos_compromisso": TipoCompromisso.choices,
        "hoje": timezone.localdate(), "amanha": timezone.localdate() + timedelta(days=1),
        "esfriando": sv.esfriando(n, agora),
        "sem_acao": n.status == Status.ABERTO and not any(t.concluida_em is None for t in tarefas),
        "pode_editar": pode(u, PERM, "editar"), "pode_excluir": pode(u, PERM, "excluir"),
        "pode_proposta": pode(u, "propostas", "criar") and consultar("propostas.ligado", empresa, padrao=False),
        "url": f"/admin/comercial/negocios/{n.id}", "aviso": request.GET.get("aviso", "")[:200], "agora": agora,
        "vinculo": {"modulo": "comercial", "registro_id": n.id},
        "conversas_on": bool(n.contato_id or n.pessoa_id) and pode(u, "conversas", "ver")
        and consultar("conversas.ligado", empresa, padrao=False),
        "historico": consultar("conversas.historico", empresa, padrao=[], usuario=u, contato_id=n.contato_id,
                               pessoa_id=n.pessoa_id) if pode(u, "conversas", "ver") else [],
        "canais": consultar("conversas.canais", empresa, padrao=[], contato_id=n.contato_id, pessoa_id=n.pessoa_id)
        if (n.contato_id or n.pessoa_id) and pode(u, "conversas", "responder") else [],
        "filtro_hist": f"pessoa={n.pessoa_id}" if n.pessoa_id and not n.contato_id else f"contato={n.contato_id}",
        **msg,
    })


@exige_sessao(PERM)
def negocio(request, nid):
    n = _negocio(request, nid)
    if request.method != "POST":
        return _tela(request, n)
    if not pode_agir(request, PERM, "editar"):
        return _tela(request, n, erro=SEM_PERMISSAO)
    f = request.POST
    defs = _defs(request.empresa, n.funil_id)
    valores, problema = cp.validar(defs, f, n.campos)
    if problema:
        return _tela(request, n, erro=problema, campos=valores)
    titulo = txt(f, "titulo", 200)
    if not titulo:
        return _tela(request, n, erro="Informe o título do negócio.", campos=valores)
    mensal, unico = decimal_br(txt(f, "valor_mensal", 20)), decimal_br(txt(f, "valor_unico", 20))
    if mensal is None or unico is None:
        return _tela(request, n, erro="Valor inválido.", campos=valores)
    previsao = txt(f, "previsao_fechamento", 10)
    if previsao:
        try:
            previsao = date.fromisoformat(previsao)
        except ValueError:
            return _tela(request, n, erro="Data de previsão inválida.", campos=valores)
    contato, pessoa = _ler_vinculos(request, f)
    n.titulo, n.contato, n.pessoa = titulo, contato, pessoa
    if not n.itens.exists():
        n.valor_mensal, n.valor_unico = mensal, unico
    n.previsao_fechamento = previsao or None
    n.origem = txt(f, "origem", 60) or None
    n.responsavel = _responsavel(request, f)
    n.campos = valores
    n.ultima_atividade_em = timezone.now()
    n.save()
    ids = [i for i in f.getlist("etiquetas") if _ID.match(i)]
    n.etiquetas.set(Etiqueta.objects.filter(empresa=request.empresa, id__in=ids))
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EDITAR", entidade="Negocio",
            entidade_id=n.id, descricao=n.titulo)
    return _tela(request, n, ok="Negócio salvo.")


@require_POST
@exige_sessao(PERM, "editar")
def mudar_etapa(request, nid):
    """Botões da barra de etapas, Ganho/Perdido e troca de funil (formulário comum)."""
    n = _negocio(request, nid)
    f = request.POST
    etapa = Etapa.objects.filter(id=txt(f, "etapa", 40), funil__empresa=request.empresa).select_related("funil").first()
    if etapa is None:
        raise Http404
    try:
        sv.mover(n, etapa, request.usuario, motivo=txt(f, "motivo", 80), detalhe=txt(f, "detalhe", 300),
                 defs=_defs(request.empresa, etapa.funil_id))
    except sv.MovimentoInvalido as e:
        return _tela(request, n, erro=str(e))
    return redirect(f"/admin/comercial/negocios/{n.id}")


@require_POST
@exige_sessao(PERM, "editar")
def reabrir(request, nid):
    n = _negocio(request, nid)
    etapa = n.funil.etapas.filter(tipo=TipoEtapa.ABERTA).order_by("-ordem").first()
    if etapa and n.status != Status.ABERTO:
        sv.mover(n, etapa, request.usuario)
    return redirect(f"/admin/comercial/negocios/{n.id}")


@require_POST
@exige_sessao(PERM, "editar")
def nota(request, nid):
    n = _negocio(request, nid)
    texto = (request.POST.get("texto") or "").strip()[:5000]
    if texto:
        registrar_atividade(request.empresa, titulo="Nota", texto=texto, contato_id=n.contato_id, pessoa_id=n.pessoa_id,
                            registro_id=n.id, modulo="comercial", autor=request.usuario,
                            link=f"/admin/comercial/negocios/{n.id}")
        sv.tocar(n.id)
    return redirect(f"/admin/comercial/negocios/{n.id}#linha-do-tempo")


@require_POST
@exige_sessao(PERM, "editar")
def item(request, nid):
    """Adiciona um item (do catálogo ou avulso)."""
    n = _negocio(request, nid)
    f = request.POST
    catalogo = consultar("catalogo.produtos", request.empresa) or []
    produto_id = txt(f, "produto_id", 40)
    busca = txt(f, "nome", 120)
    produto = next((p for p in catalogo if p["id"] == produto_id), None)
    if produto is None and busca:  # digitou o nome de um item que já está no catálogo
        produto = next((p for p in catalogo if p["nome"].lower() == busca.lower()), None)
    nome = produto["nome"] if produto else busca
    preco = decimal_br(txt(f, "preco", 20)) if txt(f, "preco", 20) or not produto else Decimal(str(produto["preco"]))
    qtd = decimal_br(txt(f, "quantidade", 10) or "1")
    desconto = decimal_br(txt(f, "desconto", 6) or "0")
    if not nome or preco is None or not qtd or desconto is None or desconto > 100:
        return _tela(request, n, erro="Confira o item: nome, quantidade, preço e desconto (0 a 100%).")
    rec = txt(f, "recorrencia", 10) or (produto["recorrencia"] if produto else "MENSAL")
    if produto is None and f.get("salvar_catalogo") == "1" and pode(request.usuario, "catalogo", "criar"):
        novo = consultar("catalogo.criar", request.empresa, padrao=None, titulo=nome, preco=preco, recorrencia=rec,
                         categoria=txt(f, "categoria", 60) or "serviços")
        if novo:
            produto = {"id": novo}
    ItemNegocio.objects.create(negocio=n, produto_id=produto["id"] if produto else None, nome=nome, quantidade=qtd,
                               preco=preco, desconto_pct=desconto, recorrencia="UNICO" if rec == "UNICO" else "MENSAL",
                               ordem=n.itens.count())
    sv.recalcular_valores(n)
    return redirect(f"/admin/comercial/negocios/{n.id}#itens")


@require_POST
@exige_sessao(PERM, "editar")
def excluir_item(request, nid, iid):
    n = _negocio(request, nid)
    n.itens.filter(id=iid).delete()
    if not n.itens.exists():
        n.save(update_fields=["atualizado_em"])
    else:
        sv.recalcular_valores(n)
    return redirect(f"/admin/comercial/negocios/{n.id}#itens")


@require_POST
@exige_sessao(PERM, "editar")
def anexar(request, nid):
    n = _negocio(request, nid)
    arq = request.FILES.get("arquivo")
    if arq is None or arq.size > MAX_ANEXO:
        return _tela(request, n, erro="Escolha um arquivo de até 15 MB.")
    if not permitir(f"anexo:{request.usuario.id}", 60, 60 * 60):
        return _tela(request, n, erro="Muitos envios. Tente mais tarde.")
    a = salvar_anexo(request.empresa, arq, request.usuario, modulo="comercial", registro_id=n.id,
                     contato=n.contato, pessoa=n.pessoa)
    registrar_atividade(request.empresa, titulo=f"Anexo: {a.nome}", tipo="anexo", modulo="comercial",
                        registro_id=n.id, contato_id=n.contato_id, pessoa_id=n.pessoa_id, autor=request.usuario)
    return redirect(f"/admin/comercial/negocios/{n.id}#anexos")


@require_POST
@exige_sessao(PERM, "excluir")
def excluir(request, nid):
    n = _negocio(request, nid)
    n.excluido_em = timezone.now()
    n.save(update_fields=["excluido_em"])
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXCLUIR", entidade="Negocio",
            entidade_id=n.id, descricao=n.titulo)
    return redirect(f"/admin/comercial/funis/{n.funil_id}")


@exige_sessao(PERM)
def gerar_proposta(request, nid):
    """Abre o formulário de propostas com os dados do negócio (o módulo Propostas cuida do resto)."""
    n = _negocio(request, nid)
    url = consultar("propostas.url_nova", request.empresa, padrao="", negocio_id=n.id, contato_id=n.contato_id or "",
                    titulo=n.titulo)
    return redirect(url or f"/admin/comercial/negocios/{n.id}")


# ---- Lista ---------------------------------------------------------------------------

ORDENS = {"titulo": "titulo", "valor": "-valor_mensal", "criado": "-criado_em", "atividade": "-ultima_atividade_em",
          "previsao": "previsao_fechamento"}


@exige_sessao(PERM)
def lista(request):
    funis = _funis(request)
    base = _visiveis(request)
    fid = request.GET.get("funil") or ""
    if fid:
        base = base.filter(funil_id=fid)
    status = request.GET.get("status") or "aberto"
    if status in Status.values:
        base = base.filter(status=status)
    qs, filtros = _aplicar_filtros(request, base)
    ordem = request.GET.get("ordem") or "atividade"
    qs = qs.select_related("funil", "etapa", "contato", "pessoa", "responsavel").order_by(ORDENS.get(ordem, "-ultima_atividade_em"))
    if request.GET.get("formato") == "csv":
        return _csv(request, qs)
    totais = qs.aggregate(mensal=Sum("valor_mensal"), unico=Sum("valor_unico"), n=Count("id"))
    return render(request, "comercial/lista.html", {
        "negocios": qs[:500], "funis": funis, "fid": fid, "status": status, "status_opcoes": Status.choices,
        "ordem": ordem, "filtros": filtros, "rotulos_filtro": FILTROS, "usuarios": _usuarios(request.empresa),
        "etiquetas": Etiqueta.objects.filter(empresa=request.empresa), "totais": totais,
        "query": request.META.get("QUERY_STRING", ""),
    })


def _csv(request, qs):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="negocios-{timezone.localdate().isoformat()}.csv"'
    resp.write("﻿")  # BOM: o Excel abre com acentos corretos
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Título", "Funil", "Etapa", "Status", "Empresa", "Pessoa", "Valor mensal", "Valor único", "Responsável",
                "Origem", "Previsão", "Motivo da perda", "Criado em", "Última atividade"])

    def seguro(v):
        s = "" if v is None else str(v)
        return "'" + s if s[:1] in ("=", "+", "-", "@") else s  # evita fórmula no Excel

    for n in qs[:10000]:
        w.writerow([seguro(x) for x in (
            n.titulo, n.funil.nome, n.etapa.nome, n.get_status_display(), n.contato.organizacao if n.contato else "",
            n.pessoa.nome if n.pessoa else "", str(n.valor_mensal).replace(".", ","), str(n.valor_unico).replace(".", ","),
            n.responsavel.nome, n.origem or "", n.previsao_fechamento.strftime("%d/%m/%Y") if n.previsao_fechamento else "",
            n.motivo_perda or "", timezone.localtime(n.criado_em).strftime("%d/%m/%Y"),
            timezone.localtime(n.ultima_atividade_em).strftime("%d/%m/%Y"))])
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXPORTAR", entidade="Negocio")
    return resp
