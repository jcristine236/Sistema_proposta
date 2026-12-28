"""Telas da busca de leads e do estado da base do CNPJ."""

from urllib.parse import urlencode

from django.db.models import Count
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from contatos.models import Etiqueta
from leads import busca as bz
from leads.models import Cnae, EmpresaRF, EstabelecimentoRF, Importacao, Porte, SocioRF
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao, pode_agir
from painel.views.cadastros import txt


@exige_sessao("leads")
def busca(request):
    b = bz.ler(request.GET)
    try:
        pagina = max(1, min(int(request.GET.get("pagina") or 1), 200))
    except ValueError:
        pagina = 1
    resultados, total, mais = [], 0, False
    if not b.vazia:
        qs = bz.consulta(b)
        total = qs[: bz.LIMITE_CONTAGEM + 1].count()
        mais = total > bz.LIMITE_CONTAGEM
        resultados = list(qs[(pagina - 1) * bz.POR_PAGINA: pagina * bz.POR_PAGINA])
        bz.enriquecer(resultados, request.empresa)
    params = {k: v for k, v in request.GET.items() if k not in ("pagina", "msg") and v}
    ultima = Importacao.objects.filter(estado=Importacao.Estado.CONCLUIDA).first()
    return render(request, "leads/busca.html", {
        "b": b, "ufs": bz.UFS, "portes": [p for p in Porte.choices if p[0] != "00"],
        "ordens": [("recentes", "Abertas mais recentemente"), ("antigas", "Mais antigas"), ("nome", "Razão social")],
        "resultados": resultados, "total": min(total, bz.LIMITE_CONTAGEM), "mais": mais, "pagina": pagina,
        "tem_anterior": pagina > 1, "tem_proxima": pagina * bz.POR_PAGINA < min(total, bz.LIMITE_CONTAGEM),
        "qs_base": urlencode(params), "ultima": ultima, "base_vazia": ultima is None and not EstabelecimentoRF.objects.exists(),
        "etiquetas": Etiqueta.objects.filter(empresa=request.empresa).order_by("nome"),
        "pode_adicionar": pode_agir(request, "leads", "criar"), "msg": request.GET.get("msg", "")[:200],
        "cnaes_achados": Cnae.objects.filter(codigo__in=bz.codigos_cnae(b.cnae)[:8]) if b.cnae else [],
    })


@require_POST
@exige_sessao("leads", "criar")
def adicionar(request):
    f, empresa = request.POST, request.empresa
    etiqueta = Etiqueta.objects.filter(id=f.get("etiqueta"), empresa=empresa).first() if f.get("etiqueta") else None
    nova = txt(f, "nova_etiqueta", 40)
    if nova and etiqueta is None:
        etiqueta, _ = Etiqueta.objects.get_or_create(empresa=empresa, nome=nova, defaults={"cor": "#2563eb"})
    criados, existentes = bz.adicionar(empresa, request.usuario, f.getlist("cnpj"), etiqueta, bool(f.get("socios")),
                                       sem_contador=bool(f.get("sem_contador")))
    if criados:
        auditar(request, usuario=request.usuario, empresa_id=empresa.id, acao="CRIAR", entidade="Contato",
                descricao=f"{criados} contato(s) pela busca de leads")
    msg = f"{criados} empresa(s) adicionada(s) aos contatos"
    if etiqueta:
        msg += f" com a etiqueta “{etiqueta.nome}”"
    msg += "." + (f" {existentes} já estavam nos contatos." if existentes else "")
    voltar = f.get("voltar") or ""
    return redirect(f"/admin/leads?{voltar}&{urlencode({'msg': msg})}" if voltar else f"/admin/leads?{urlencode({'msg': msg})}")


@exige_sessao()
def base(request):
    if not request.usuario.super_admin:
        return redirect("/admin/sem-permissao")
    por_uf = list(EstabelecimentoRF.objects.values("uf").annotate(n=Count("cnpj")).order_by("-n")[:27])
    return render(request, "leads/base.html", {
        "importacoes": Importacao.objects.all()[:20], "por_uf": por_uf,
        "n_estab": sum(u["n"] for u in por_uf), "n_empresas": EmpresaRF.objects.count(),
        "n_socios": SocioRF.objects.count(), "n_cnaes": Cnae.objects.count(),
    })
