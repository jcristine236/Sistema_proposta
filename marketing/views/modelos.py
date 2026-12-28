"""Modelos de e-mail: lista, editor por blocos com prévia e envio de teste."""

import json

from django.core.mail import EmailMultiAlternatives
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from marketing import envio as sv
from marketing import render as rd
from marketing.models import ModeloEmail
from marketing.views import registrar
from nucleo.auth import exige_acao, exige_sessao, pode_agir
from painel.views.cadastros import txt

INICIAL = [
    {"tipo": "titulo", "texto": "Olá, {{contato.primeiro_nome|tudo bem}}?"},
    {"tipo": "texto", "texto": "Escreva aqui a sua mensagem.\n\nUse **negrito** e [links](https://seusite.com.br) quando precisar."},
    {"tipo": "botao", "texto": "Falar com a gente", "url": "https://seusite.com.br"},
    {"tipo": "texto", "texto": "Abraço,\n{{remetente.nome}}"},
]


def _modelo(request, mid) -> ModeloEmail:
    m = ModeloEmail.objects.filter(id=mid, empresa=request.empresa).first()
    if m is None:
        raise Http404
    return m


@exige_sessao("emails")
def lista(request):
    modelos = ModeloEmail.objects.filter(empresa=request.empresa).order_by("-ativo", "nome")
    return render(request, "marketing/modelos.html", {"modelos": modelos, "pode_criar": pode_agir(request, "emails", "criar")})


@require_POST
@exige_sessao("emails", "criar")
def novo(request):
    base = ModeloEmail.objects.filter(id=request.POST.get("copiar"), empresa=request.empresa).first()
    m = ModeloEmail.objects.create(
        empresa=request.empresa, criado_por=request.usuario,
        nome=f"{base.nome} (cópia)" if base else (txt(request.POST, "nome", 120) or "Novo modelo"),
        assunto=base.assunto if base else "Assunto do e-mail", pre_cabecalho=base.pre_cabecalho if base else "",
        blocos=base.blocos if base else INICIAL)
    return redirect(f"/admin/marketing/modelos/{m.id}")


@exige_sessao("emails")
def editar(request, mid):
    m = _modelo(request, mid)
    return render(request, "marketing/modelo.html", {
        "m": m, "tipos": rd.TIPOS, "variaveis": rd.VARIAVEIS,
        "pode_editar": pode_agir(request, "emails", "editar"), "ok": request.GET.get("ok")})


def _dados(request):
    try:
        corpo = json.loads(request.body or b"{}")
    except (ValueError, RecursionError):
        return None, "Dados inválidos."
    if not isinstance(corpo, dict):
        return None, "Dados inválidos."
    try:
        blocos = rd.validar_blocos(corpo.get("blocos"))
    except rd.BlocoInvalido as e:
        return None, str(e)
    assunto = str(corpo.get("assunto") or "").strip()[:200]
    if not assunto:
        return None, "Escreva o assunto."
    return {"blocos": blocos, "assunto": assunto, "pre_cabecalho": str(corpo.get("pre_cabecalho") or "").strip()[:200],
            "nome": str(corpo.get("nome") or "").strip()[:120]}, ""


@require_POST
@exige_acao("emails", "editar")
def salvar(request, mid):
    m = _modelo(request, mid)
    d, erro = _dados(request)
    if erro:
        return JsonResponse({"erro": erro}, status=400)
    m.blocos, m.assunto, m.pre_cabecalho = d["blocos"], d["assunto"], d["pre_cabecalho"]
    m.nome = d["nome"] or m.nome
    m.save()
    registrar(request, "EDITAR", "Modelo de e-mail", m.nome)
    return JsonResponse({"ok": True})


def _exemplo(request) -> rd.Destino:
    eu = request.usuario
    return rd.Destino(nome="Maria Souza", empresa="Empresa Exemplo Ltda", cargo="Diretora", cidade="Campinas",
                      remetente_nome=eu.nome, remetente_email=eu.email)


@require_POST
@exige_acao("emails", "ver")
def previa(request):
    d, erro = _dados(request)
    if erro:
        return JsonResponse({"erro": erro}, status=400)
    config = sv.config_de(request.empresa)
    m = rd.montar(request.empresa, d["assunto"], d["blocos"], _exemplo(request), pre_cabecalho=d["pre_cabecalho"],
                  endereco=config.endereco if config else "", previa=True)
    return JsonResponse({"assunto": m.assunto, "html": m.html})


@require_POST
@exige_acao("emails", "ver")
def testar(request, mid):
    _modelo(request, mid)
    d, erro = _dados(request)
    if erro:
        return JsonResponse({"erro": erro}, status=400)
    empresa, eu = request.empresa, request.usuario
    config = sv.config_de(empresa)
    if config is None:
        return JsonResponse({"erro": "Configure o envio de e-mail primeiro (Configurações → Envio de e-mail)."}, status=400)
    m = rd.montar(empresa, d["assunto"], d["blocos"], _exemplo(request), pre_cabecalho=d["pre_cabecalho"],
                  endereco=config.endereco)
    try:
        msg = EmailMultiAlternatives(f"[Teste] {m.assunto}", m.texto, f"{config.nome_remetente} <{config.email_remetente}>",
                                     [eu.email], connection=sv.conexao(empresa, config))
        msg.attach_alternative(m.html, "text/html")
        msg.send()
    except Exception as e:  # noqa: BLE001
        return JsonResponse({"erro": f"Não foi possível enviar: {str(e)[:200]}"}, status=400)
    return JsonResponse({"ok": True, "para": eu.email, "teste": config.provedor == "teste"})


@require_POST
@exige_sessao("emails", "editar")
def alternar(request, mid):
    m = _modelo(request, mid)
    m.ativo = not m.ativo
    m.save(update_fields=["ativo"])
    return redirect("/admin/marketing/modelos")


@require_POST
@exige_sessao("emails", "excluir")
def excluir(request, mid):
    m = _modelo(request, mid)
    if m.campanhas.exists():
        m.ativo = False
        m.save(update_fields=["ativo"])
    else:
        registrar(request, "EXCLUIR", "Modelo de e-mail", m.nome)
        m.delete()
    return redirect("/admin/marketing/modelos")

