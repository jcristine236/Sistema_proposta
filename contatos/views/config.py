"""Configuração de Contatos: campos personalizados e etiquetas da empresa."""

import re

from django.db.models import Count
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from contatos import campos as cp
from contatos.models import CampoPersonalizado, Entidade, Etiqueta, TipoCampo
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from nucleo.eventos import publicar
from painel.views.cadastros import txt

_COR = re.compile(r"^#[0-9a-fA-F]{6}$")
# Cores sugeridas para etiquetas e etapas (boa leitura com texto branco)
CORES = ["#2563eb", "#7c3aed", "#db2777", "#dc2626", "#ea580c", "#ca8a04", "#16a34a", "#0d9488", "#0891b2", "#64748b"]
# Entidades configuráveis aqui; campos de negócio por funil ficam na tela do funil (Comercial)
ENTIDADES = [(Entidade.PESSOA, "Pessoas"), (Entidade.ORGANIZACAO, "Empresas clientes"), (Entidade.NEGOCIO, "Negócios (todos os funis)")]


def _tela(request, **msg):
    empresa = request.empresa
    campos = list(CampoPersonalizado.objects.filter(empresa=empresa, funil_id__isnull=True))
    return render(request, "contatos/configurar.html", {
        "grupos": [{"entidade": e, "nome": n, "campos": [c for c in campos if c.entidade == e]} for e, n in ENTIDADES],
        "tipos": TipoCampo.choices,
        "etiquetas": Etiqueta.objects.filter(empresa=empresa).annotate(
            n=Count("contatos", distinct=True) + Count("pessoas", distinct=True)).order_by("nome"),
        "cores": CORES,
        **msg,
    })


@exige_sessao("empresa", "editar")
def configurar(request):
    return _tela(request)


def salvar_campo_de(request, empresa, funil_id=None):
    """Cria ou atualiza um campo a partir do POST. Devolve (campo, erro). Usado também pelo Comercial."""
    f = request.POST
    cid = txt(f, "id", 40)
    entidade = txt(f, "entidade", 20)
    if entidade not in Entidade.values:
        return None, "Escolha onde o campo aparece."
    rotulo = txt(f, "rotulo", 80)
    if not rotulo:
        return None, "Informe o nome do campo."
    tipo = txt(f, "tipo", 20)
    if tipo not in TipoCampo.values:
        return None, "Tipo de campo inválido."
    opcoes = cp.ler_opcoes(f.get("opcoes", ""))
    if tipo in (TipoCampo.SELECT, TipoCampo.MULTI) and not opcoes:
        return None, "Informe as opções da lista (uma por linha)."
    if cid:
        campo = CampoPersonalizado.objects.filter(id=cid, empresa=empresa).first()
        if campo is None:
            return None, "Campo não encontrado."
    else:
        existentes = set(CampoPersonalizado.objects.filter(empresa=empresa, entidade=entidade)
                         .values_list("chave", flat=True))
        ultimo = CampoPersonalizado.objects.filter(empresa=empresa, entidade=entidade).order_by("-ordem").first()
        campo = CampoPersonalizado(empresa=empresa, entidade=entidade, funil_id=funil_id,
                                   chave=cp.nova_chave(rotulo, existentes), ordem=(ultimo.ordem + 1) if ultimo else 0)
    campo.rotulo = rotulo
    campo.tipo = tipo
    campo.opcoes = opcoes if tipo in (TipoCampo.SELECT, TipoCampo.MULTI) else []
    campo.obrigatorio = f.get("obrigatorio") == "1"
    campo.save()
    return campo, None


@require_POST
@exige_sessao("empresa", "editar")
def salvar_campo(request):
    campo, erro = salvar_campo_de(request, request.empresa)
    if erro:
        return _tela(request, erro=erro)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EDITAR",
            entidade="CampoPersonalizado", entidade_id=campo.id, descricao=campo.rotulo)
    return redirect("/admin/contatos/configurar")


@require_POST
@exige_sessao("empresa", "editar")
def alternar_campo(request, cid):
    campo = CampoPersonalizado.objects.filter(id=cid, empresa=request.empresa).first()
    if campo:
        campo.ativo = not campo.ativo
        campo.save(update_fields=["ativo"])
    destino = request.POST.get("voltar", "")
    return redirect(destino if destino.startswith("/admin/") else "/admin/contatos/configurar")


@require_POST
@exige_sessao("empresa", "editar")
def mover_campo(request, cid):
    """Sobe ou desce o campo na ordem do formulário."""
    campo = CampoPersonalizado.objects.filter(id=cid, empresa=request.empresa).first()
    if campo:
        irmaos = list(CampoPersonalizado.objects.filter(empresa=request.empresa, entidade=campo.entidade,
                                                        funil_id=campo.funil_id))
        i = next(n for n, c in enumerate(irmaos) if c.id == campo.id)
        j = i - 1 if request.POST.get("direcao") == "cima" else i + 1
        if 0 <= j < len(irmaos):
            irmaos[i], irmaos[j] = irmaos[j], irmaos[i]
            for n, c in enumerate(irmaos):
                if c.ordem != n:
                    c.ordem = n
                    c.save(update_fields=["ordem"])
    destino = request.POST.get("voltar", "")
    return redirect(destino if destino.startswith("/admin/") else "/admin/contatos/configurar")


@require_POST
@exige_sessao("empresa", "editar")
def salvar_etiqueta(request):
    f = request.POST
    nome = txt(f, "nome", 40)
    cor = txt(f, "cor", 7)
    if not nome:
        return _tela(request, erro="Informe o nome da etiqueta.")
    if not _COR.match(cor):
        cor = CORES[0]
    eid = txt(f, "id", 40)
    outra = Etiqueta.objects.filter(empresa=request.empresa, nome__iexact=nome).exclude(id=eid or None).exists()
    if outra:
        return _tela(request, erro="Já existe uma etiqueta com esse nome.")
    if eid:
        Etiqueta.objects.filter(id=eid, empresa=request.empresa).update(nome=nome, cor=cor)
    else:
        Etiqueta.objects.create(empresa=request.empresa, nome=nome, cor=cor)
    return redirect("/admin/contatos/configurar#etiquetas")


@require_POST
@exige_sessao("empresa", "editar")
def excluir_etiqueta(request, eid):
    Etiqueta.objects.filter(id=eid, empresa=request.empresa).delete()
    publicar("contatos.etiqueta_excluida", request.empresa, etiqueta_id=eid)
    return redirect("/admin/contatos/configurar#etiquetas")
