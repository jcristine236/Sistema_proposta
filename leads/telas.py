"""Departamento Leads: lista de leads (pré-vendas) com filtros, situação e ações em lote."""

from urllib.parse import quote

from django.db.models import Count
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from contatos import filtros as fl
from contatos import firmografia as fg
from contatos.models import Contato, Etiqueta, Segmento
from contatos.servicos import registrar_atividade
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from nucleo.eventos import consultar
from nucleo.modulos import ligado
from nucleo.permissoes import pode
from painel.views.cadastros import txt

LIMITE_LOTE = 500


def _filtros(request):
    empresa = request.empresa
    segmentos = list(Segmento.objects.filter(empresa=empresa))
    seg = next((x for x in segmentos if x.id == request.GET.get("segmento")), None)
    f = fl.ler(seg.filtros) if seg else fl.ler(request.GET)
    return f, seg, segmentos


def _consulta(empresa, f):
    qs = fl.empresas(empresa, f).filter(situacao_lead__isnull=False)
    if not f.get("situacao_lead"):
        qs = qs.exclude(situacao_lead="descartado")
    return qs


@exige_sessao("leads")
def lista(request):
    from contatos.views.telas import _usuarios_empresa

    empresa = request.empresa
    f, seg, segmentos = _filtros(request)
    qs = _consulta(empresa, f)
    total = qs.count()
    leads = (Contato.objects.filter(id__in=qs.values("id")).select_related("dono").prefetch_related("etiquetas")
             .annotate(n_pessoas=Count("pessoas", distinct=True)).order_by("-criado_em")[:300])
    leads = list(leads)
    for c in leads:
        c.rot_porte = fg.PORTES.get(c.porte or "", "")
        c.rot_func = fg.FUNCIONARIOS.get(c.funcionarios or "", "")
        c.rot_situacao = fg.SITUACOES_LEAD.get(c.situacao_lead or "", "")
    etiquetas = list(Etiqueta.objects.filter(empresa=empresa))
    contagem = dict(Contato.objects.filter(empresa=empresa, excluido_em__isnull=True, situacao_lead__isnull=False)
                    .values_list("situacao_lead").annotate(n=Count("id")))
    return render(request, "leads/lista.html", {
        "leads": leads, "total": total, "f": f, "seg": seg, "segmentos": segmentos, "etiquetas": etiquetas,
        "avancados": bool({k for k in f if k not in ("q", "etiqueta")}), "url_filtro": fl.para_url(f),
        "resumo_filtro": fl.resumo(f, etiquetas), "pode_segmento": pode(request.usuario, "clientes", "ver"),
        "portes": list(fg.PORTES.items()), "naturezas": list(fg.NATUREZA_GRUPOS.items()),
        "faixas": list(fg.FUNCIONARIOS.items()), "situacoes_lead": list(fg.SITUACOES_LEAD.items()), "ufs": fg.UFS,
        "contagem": [(k, n, contagem.get(k, 0)) for k, n in fg.SITUACOES_LEAD.items()],
        "donos": _usuarios_empresa(empresa),
        "origens": sorted({o for o in Contato.objects.filter(empresa=empresa, situacao_lead__isnull=False)
                          .exclude(origem__isnull=True).exclude(origem="").values_list("origem", flat=True).distinct()[:60]}),
        "acao_form": "/admin/leads/lista", "extra_hidden": [],
        "cadencias": consultar("marketing.cadencias", empresa) if pode(request.usuario, "cadencias", "editar") else [],
        "tem_comercial": pode(request.usuario, "negocios", "criar") and ligado(empresa, "comercial"),
        "pode_editar": pode(request.usuario, "leads", "criar"),
        "msg": request.GET.get("msg", "")[:300],
    })


@require_POST
@exige_sessao("leads", "criar")
def acao(request):
    """Ações em lote sobre os leads marcados."""
    empresa, f, u = request.empresa, request.POST, request.usuario
    ids = f.getlist("id")[:LIMITE_LOTE]
    leads = list(Contato.objects.filter(empresa=empresa, id__in=ids, excluido_em__isnull=True))
    voltar = f.get("voltar") or "/admin/leads/lista"
    if not voltar.startswith("/admin/leads/lista"):
        voltar = "/admin/leads/lista"
    if not leads:
        return redirect(voltar)
    o_que = f.get("acao")
    msg = ""
    if o_que == "situacao":
        nova = f.get("situacao")
        if nova not in fg.SITUACOES_LEAD:
            raise Http404
        motivo = txt(f, "motivo", 120) or None
        for c in leads:
            if c.situacao_lead != nova:
                c.situacao_lead, c.situacao_em = nova, timezone.now()
                c.motivo_descarte = motivo if nova == "descartado" else None
                c.save(update_fields=["situacao_lead", "situacao_em", "motivo_descarte", "atualizado_em"])
                registrar_atividade(empresa, titulo=f"Lead: {fg.SITUACOES_LEAD[nova]}", texto=motivo or "",
                                    tipo="contato", modulo="leads", contato_id=c.id, autor=u)
        msg = f"{len(leads)} lead(s) agora em “{fg.SITUACOES_LEAD[nova]}”."
    elif o_que == "etiqueta":
        et = Etiqueta.objects.filter(empresa=empresa, id=f.get("etiqueta")).first()
        nova = txt(f, "nova_etiqueta", 40)
        if et is None and nova:
            et, _ = Etiqueta.objects.get_or_create(empresa=empresa, nome=nova, defaults={"cor": "#2563eb"})
        if et:
            for c in leads:
                c.etiquetas.add(et)
            msg = f"Etiqueta “{et.nome}” em {len(leads)} lead(s)."
    elif o_que == "dono":
        from contatos.views.telas import _usuarios_empresa

        dono = next((x for x in _usuarios_empresa(empresa) if x.id == f.get("dono")), None)
        Contato.objects.filter(id__in=[c.id for c in leads]).update(dono=dono)
        msg = f"{len(leads)} lead(s) com o dono {dono.nome if dono else '—'}."
    elif o_que == "cadencia":
        if not pode(u, "cadencias", "editar"):
            raise Http404
        ok, problemas = 0, []
        for c in leads:
            pessoas = list(c.pessoas.filter(excluido_em__isnull=True)[:5])
            alvos = [("pessoa", p) for p in pessoas] or [("empresa", c)]
            for tipo, r in alvos:
                certo, problema = consultar("marketing.inscrever", empresa, padrao=(False, "Marketing desligado."),
                                            cadencia_id=f.get("cadencia"), contato=r if tipo == "empresa" else None,
                                            pessoa=r if tipo == "pessoa" else None, responsavel=u)
                ok += bool(certo)
                if not certo and problema:
                    problemas.append(problema)
        msg = f"{ok} inscrito(s) na cadência."
        if problemas:
            msg += f" {len(problemas)} não entraram: " + "; ".join(problemas[:3]) + ("..." if len(problemas) > 3 else "")
        for c in leads:
            if c.situacao_lead == "novo":
                c.situacao_lead, c.situacao_em = "contato", timezone.now()
                c.save(update_fields=["situacao_lead", "situacao_em", "atualizado_em"])
    elif o_que == "comercial":
        if not pode(u, "negocios", "criar"):
            raise Http404
        criados = 0
        for c in leads:
            pessoa = c.pessoas.filter(excluido_em__isnull=True).first()
            nid = consultar("comercial.criar_negocio", empresa, padrao=None, contato=c, pessoa=pessoa,
                            responsavel=c.dono or u, origem=c.origem or "Leads", usuario=u)
            if nid:
                criados += 1
                if c.situacao_lead != "qualificado":
                    c.situacao_lead, c.situacao_em = "qualificado", timezone.now()
                    c.save(update_fields=["situacao_lead", "situacao_em", "atualizado_em"])
        msg = f"{criados} lead(s) passados para o comercial (negócio no funil)." if criados else \
            "O módulo Comercial não está ligado para esta empresa."
    elif o_que == "site":
        from fila.tarefas import enfileirar

        n = 0
        for c in leads:
            if c.site:
                enfileirar("leads.ler_site", empresa=empresa, chave=f"site:{c.id}", contato_id=c.id, usuario_id=u.id)
                n += 1
        msg = f"Lendo o site de {n} lead(s) em segundo plano. O que for achado aparece na linha do tempo." if n else \
            "Nenhum dos leads marcados tem site."
    auditar(request, usuario=u, empresa_id=empresa.id, acao="EDITAR", entidade="Lead", entidade_id=None,
            descricao=f"{o_que}: {len(leads)} lead(s)"[:200])
    sep = "&" if "?" in voltar else "?"
    return redirect(f"{voltar}{sep}msg={quote(msg)}")
