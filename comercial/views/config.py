"""Configurar funis: etapas (cor, ordem, chance, tipo, esfriar, campos exigidos), campos do funil e motivos de perda."""

import re

from django.db import transaction
from django.db.models import Count, F
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from comercial import servicos as sv
from comercial.models import Etapa, Funil, Gatilho, MotivoPerda, Negocio, TipoEtapa
from contatos.models import CampoPersonalizado, Entidade, TipoCampo
from contatos.views.config import salvar_campo_de
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from painel.views.cadastros import txt

_COR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _funil(request, fid) -> Funil:
    f = Funil.objects.filter(id=fid, empresa=request.empresa).first()
    if f is None:
        raise Http404
    return f


def _tela(request, atual=None, **msg):
    empresa = request.empresa
    sv.garantir_inicio(empresa)
    funis = list(Funil.objects.filter(empresa=empresa).annotate(n=Count("negocios")).order_by("ordem", "nome"))
    atual = atual or (funis[0] if funis else None)
    ctx = {"funis": funis, "atual": atual, "modelos": list(sv.FUNIS_PADRAO), "cores": sv.CORES,
           "tipos": TipoEtapa.choices, "gatilhos": Gatilho.choices, "tipos_campo": TipoCampo.choices,
           "motivos": MotivoPerda.objects.filter(empresa=empresa), **msg}
    if atual:
        etapas = list(atual.etapas.annotate(n=Count("negocios")).order_by("ordem"))
        campos = list(CampoPersonalizado.objects.filter(empresa=empresa, entidade=Entidade.NEGOCIO, ativo=True,
                                                        funil_id__in=[None, atual.id]))
        exigiveis = [(k, v) for k, v in sv.CAMPOS_FIXOS.items()] + [(c.chave, c.rotulo) for c in campos]
        ctx.update(etapas=etapas, exigiveis=exigiveis,
                   campos_funil=CampoPersonalizado.objects.filter(empresa=empresa, funil_id=atual.id))
    return render(request, "comercial/configurar.html", ctx)


@exige_sessao("funis", "editar")
def configurar(request):
    fid = request.GET.get("funil")
    return _tela(request, _funil(request, fid) if fid else None)


@require_POST
@exige_sessao("funis", "editar")
def novo_funil(request):
    nome = txt(request.POST, "nome", 60)
    if not nome:
        return _tela(request, erro="Informe o nome do funil.")
    modelo = txt(request.POST, "modelo", 60)
    f = sv.criar_funil(request.empresa, nome, modelo if modelo in sv.FUNIS_PADRAO else None)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="CRIAR", entidade="Funil",
            entidade_id=f.id, descricao=f.nome)
    return redirect(f"/admin/comercial/configurar?funil={f.id}")


@require_POST
@exige_sessao("funis", "editar")
def salvar_funil(request, fid):
    f = _funil(request, fid)
    nome = txt(request.POST, "nome", 60)
    if nome:
        f.nome = nome
    f.ativo = request.POST.get("ativo") == "1"
    f.save()
    return redirect(f"/admin/comercial/configurar?funil={f.id}")


@require_POST
@exige_sessao("funis", "editar")
def mover_funil(request, fid):
    f = _funil(request, fid)
    funis = list(Funil.objects.filter(empresa=request.empresa))
    i = funis.index(f)
    j = i - 1 if request.POST.get("direcao") == "cima" else i + 1
    if 0 <= j < len(funis):
        funis[i], funis[j] = funis[j], funis[i]
        for n, x in enumerate(funis):
            Funil.objects.filter(id=x.id).update(ordem=n)
    return redirect(f"/admin/comercial/configurar?funil={f.id}")


@require_POST
@exige_sessao("funis", "editar")
def excluir_funil(request, fid):
    f = _funil(request, fid)
    if Negocio.objects.filter(funil=f).exists():
        return _tela(request, f, erro="Este funil tem negócios. Mova-os para outro funil ou desative o funil.")
    f.delete()
    return redirect("/admin/comercial/configurar")


def _ler_etapa(request, etapa: Etapa, validos: set[str]):
    p = request.POST
    nome = txt(p, "nome", 60)
    if not nome:
        return "Informe o nome da etapa."
    etapa.nome = nome
    cor = txt(p, "cor", 7)
    etapa.cor = cor if _COR.match(cor) else etapa.cor
    try:
        etapa.probabilidade = max(0, min(100, int(txt(p, "probabilidade", 3) or 0)))
    except ValueError:
        return "Chance deve ser um número de 0 a 100."
    tipo = txt(p, "tipo", 10)
    etapa.tipo = tipo if tipo in TipoEtapa.values else TipoEtapa.ABERTA
    dias = txt(p, "dias_esfriar", 3)
    try:
        etapa.dias_esfriar = max(1, min(365, int(dias))) if dias else None
    except ValueError:
        return "Dias para esfriar deve ser um número."
    etapa.exige = [c for c in p.getlist("exige") if c in validos][:20]
    gatilho = txt(p, "gatilho", 20)
    etapa.gatilho = gatilho if gatilho in Gatilho.values and etapa.tipo == TipoEtapa.ABERTA else ""
    return None


@require_POST
@exige_sessao("funis", "editar")
def salvar_etapa(request, fid):
    f = _funil(request, fid)
    eid = txt(request.POST, "id", 40)
    if eid:
        etapa = f.etapas.filter(id=eid).first()
        if etapa is None:
            raise Http404
    else:
        ultima = f.etapas.filter(tipo=TipoEtapa.ABERTA).order_by("-ordem").first()
        etapa = Etapa(funil=f, ordem=(ultima.ordem + 1) if ultima else 0)
    campos = CampoPersonalizado.objects.filter(empresa=request.empresa, entidade=Entidade.NEGOCIO,
                                               funil_id__in=[None, f.id]).values_list("chave", flat=True)
    erro = _ler_etapa(request, etapa, set(sv.CAMPOS_FIXOS) | set(campos))
    if erro:
        return _tela(request, f, erro=erro)
    with transaction.atomic():
        if not eid:  # nova etapa aberta entra antes de Ganho/Perdido
            f.etapas.filter(ordem__gte=etapa.ordem).exclude(id=etapa.id).update(ordem=F("ordem") + 1)
        etapa.save()
    return redirect(f"/admin/comercial/configurar?funil={f.id}")


@require_POST
@exige_sessao("funis", "editar")
def mover_etapa(request, fid, eid):
    f = _funil(request, fid)
    etapas = list(f.etapas.all())
    i = next((n for n, e in enumerate(etapas) if e.id == eid), None)
    if i is None:
        raise Http404
    j = i - 1 if request.POST.get("direcao") == "cima" else i + 1
    if 0 <= j < len(etapas):
        etapas[i], etapas[j] = etapas[j], etapas[i]
        for n, e in enumerate(etapas):
            Etapa.objects.filter(id=e.id).update(ordem=n)
    return redirect(f"/admin/comercial/configurar?funil={f.id}")


@require_POST
@exige_sessao("funis", "editar")
def excluir_etapa(request, fid, eid):
    f = _funil(request, fid)
    etapa = f.etapas.filter(id=eid).first()
    if etapa is None:
        raise Http404
    if etapa.negocios.exists():
        return _tela(request, f, erro=f"A etapa “{etapa.nome}” tem negócios. Mova-os antes de excluir.")
    if f.etapas.count() <= 1:
        return _tela(request, f, erro="O funil precisa de pelo menos uma etapa.")
    etapa.delete()
    return redirect(f"/admin/comercial/configurar?funil={f.id}")


@require_POST
@exige_sessao("funis", "editar")
def campo_funil(request, fid):
    f = _funil(request, fid)
    campo, erro = salvar_campo_de(request, request.empresa, funil_id=f.id)
    if erro:
        return _tela(request, f, erro=erro)
    return redirect(f"/admin/comercial/configurar?funil={f.id}#campos")


@require_POST
@exige_sessao("funis", "editar")
def motivo(request):
    nome = txt(request.POST, "nome", 80)
    mid = txt(request.POST, "id", 40)
    if mid:
        m = MotivoPerda.objects.filter(id=mid, empresa=request.empresa).first()
        if m:
            m.ativo = not m.ativo
            m.save(update_fields=["ativo"])
    elif nome and not MotivoPerda.objects.filter(empresa=request.empresa, nome__iexact=nome).exists():
        MotivoPerda.objects.create(empresa=request.empresa, nome=nome)
    destino = request.POST.get("voltar", "")
    return redirect(destino if destino.startswith("/admin/comercial/") else "/admin/comercial/configurar#motivos")
