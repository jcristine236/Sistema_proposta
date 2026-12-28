"""Passo a passo do Microsoft 365 (aplicativo no Entra ID) dentro da integração de e-mail."""

from datetime import date

from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from integracoes import cofre, microsoft
from marketing import assistente_m365 as assistente
from marketing import envio as sv
from marketing.views import registrar
from nucleo.auth import exige_sessao, pode_agir
from painel.views.cadastros import txt


def _tela(request, **extra):
    empresa = request.empresa
    config = sv.config_de(empresa)
    try:
        ms = cofre.ler(empresa, microsoft.PROVEDOR) or {}
    except cofre.CofreIlegivel:
        ms = {}
    r = assistente.resumo(config)
    dominio = sv.dominio(config.email_remetente) if config else "seudominio.com.br"
    vend = assistente.vendedores(empresa)
    passos = {
        1: bool(ms.get("tenant") and ms.get("client_id")),
        2: bool(ms.get("client_secret")) and bool(config and config.ms_segredo_expira),
        3: r["itens"].get("permissoes", {}).get("situacao") == "ok" and r["itens"].get("caixas", {}).get("situacao") == "ok",
        4: r["itens"].get("restricao", {}).get("situacao") == "ok",
        5: r["itens"].get("dns", {}).get("situacao") == "ok",
        6: bool(r["pronto"]),
    }
    return render(request, "marketing/m365.html", {
        "c": config, "ms": {k: v for k, v in ms.items() if k != "client_secret"}, "tem_segredo": bool(ms.get("client_secret")),
        "r": r, "passos": passos, "dominio": dominio, "vendedores": vend, "nome_app": f"{empresa.nome} CRM - cadências",
        "grupo": f"crm-cadencias@{dominio}", "ativo": bool(config and config.canal_cadencias == "microsoft365"),
        "pode_editar": pode_agir(request, "envio_email", "editar"), **extra})


@exige_sessao("envio_email", "ver")
def assistente_view(request):
    if sv.config_de(request.empresa) is None:
        return redirect("/admin/marketing/envio?erro=remetente")
    if request.method != "POST":
        return _tela(request, ok=request.GET.get("ok"))
    if not pode_agir(request, "envio_email", "editar"):
        return redirect("/admin/sem-permissao")
    acao = request.POST.get("acao")
    return {"salvar": _salvar, "validar": _validar, "teste": _teste, "ativar": _ativar,
            "desativar": _desativar}.get(acao, lambda r: redirect(request.path))(request)


def _salvar(request):
    f, empresa = request.POST, request.empresa
    atual = cofre.ler(empresa, microsoft.PROVEDOR) or {}
    dados = {"tenant": txt(f, "tenant", 100) or atual.get("tenant", ""),
             "client_id": txt(f, "client_id", 100) or atual.get("client_id", ""),
             "client_secret": (f.get("client_secret") or atual.get("client_secret") or "")[:500]}
    if dados != atual:
        cofre.guardar(empresa, microsoft.PROVEDOR, dados, conta=dados["tenant"], usuario=request.usuario)
        cache.delete(f"ms365-token:{empresa.pk}")
    config = sv.config_de(empresa)
    vence = f.get("segredo_expira")
    if vence:
        try:
            config.ms_segredo_expira = date.fromisoformat(vence)
        except ValueError:
            return _tela(request, erro="Data de validade do segredo inválida.")
        config.save(update_fields=["ms_segredo_expira"])
    registrar(request, "EDITAR", "Envio de e-mail", "Dados do aplicativo do Microsoft 365")
    return redirect(request.path + "?ok=1#passo-3")


def _validar(request):
    if not microsoft.configurado(request.empresa):
        return _tela(request, erro="Preencha os passos 1 e 2 (locatário, aplicativo e segredo) antes de validar.")
    r = assistente.validar(request.empresa, request.usuario, fora_do_grupo=txt(request.POST, "fora_do_grupo", 160))
    erros = sum(1 for i in r["itens"] if i["situacao"] == "erro")
    registrar(request, "EDITAR", "Envio de e-mail", f"Validação do Microsoft 365: {erros} erro(s)")
    return redirect(request.path + "#validacao")


def _teste(request):
    externo = txt(request.POST, "externo", 160).lower()
    if externo and not sv.email_valido(externo):
        return _tela(request, erro="E-mail externo inválido.")
    t = assistente.enviar_teste(request.empresa, request.usuario, externo)
    if t.get("erro"):
        return _tela(request, erro=f"O teste não saiu: {t['erro']}")
    return redirect(request.path + "?teste=1#validacao")


def _ativar(request):
    config = sv.config_de(request.empresa)
    if not assistente.resumo(config)["pronto"]:
        return _tela(request, erro="Conclua a validação (sem erros e com o e-mail de teste recebido) antes de ativar.")
    config.canal_cadencias = "microsoft365"
    config.save(update_fields=["canal_cadencias"])
    registrar(request, "EDITAR", "Envio de e-mail", "Cadências passam a sair pelo Microsoft 365")
    return redirect(request.path + "?ok=ativo")


def _desativar(request):
    config = sv.config_de(request.empresa)
    config.canal_cadencias = "smtp"
    config.save(update_fields=["canal_cadencias"])
    registrar(request, "EDITAR", "Envio de e-mail", "Cadências voltam a sair pelo servidor de envio")
    return redirect(request.path + "?ok=1")


@require_POST
@exige_sessao("envio_email", "editar")
def chegada(request):
    """Consultado pela tela a cada poucos segundos depois do e-mail de teste."""
    t = assistente.conferir_chegada(request.empresa)
    return JsonResponse({"chegou": bool(t.get("chegou")), "erro": t.get("erro", ""),
                         "autenticacao": t.get("autenticacao", "")})
