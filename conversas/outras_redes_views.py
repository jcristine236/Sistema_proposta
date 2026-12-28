"""Configurações → Redes sociais: conectar LinkedIn, YouTube, Google, TikTok, Threads, X, Pinterest (login de
cada rede, pelo app da plataforma) e o bot do Telegram (token do @BotFather). Webhook do Telegram."""

import json
import secrets
import time

from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from conversas import provedores
from conversas.models import ContaRede
from conversas.provedores import ErroRede, telegram
from integracoes import cofre
from nucleo.auth import exige_sessao
from nucleo.limite import permitir

URL = "/admin/conversas/redes"
LOGIN_MAX = 15 * 60  # segundos para terminar o login na rede


def _retorno(request, rede):
    return request.build_absolute_uri(f"/admin/conversas/redes/{rede}/retorno")


def _prov(rede):
    prov = provedores.de(rede)
    if prov is None:
        raise Http404
    return prov


def _resumo(feitas, recusadas, prov):
    msg = f"{len(feitas)} {prov.rotulo_conta}{'s' if len(feitas) != 1 else ''} do {prov.nome} ligada" \
          f"{'s' if len(feitas) != 1 else ''}."
    if recusadas:
        msg += " Já estão ligadas em outra empresa: " + ", ".join(recusadas) + "."
    return msg


@exige_sessao("conversas", "gerenciar")
def conectar(request, rede):
    prov = _prov(rede)
    if not prov.oauth or not prov.configurado():
        request.session["redes_erro"] = f"A conexão com o {prov.nome} ainda não está ativada nesta plataforma."
        return redirect(URL)
    if not permitir(f"redes-login:{request.empresa.pk}", 30, 3600):
        request.session["redes_erro"] = "Muitas tentativas. Tente daqui a pouco."
        return redirect(URL)
    estado = secrets.token_urlsafe(24)
    verificador, desafio = provedores.base.pkce()
    request.session["rede_login"] = {"rede": rede, "estado": estado, "verificador": verificador, "em": time.time()}
    return redirect(prov.url_login(_retorno(request, rede), estado, desafio))


@exige_sessao("conversas", "gerenciar")
def retorno(request, rede):
    prov = _prov(rede)
    login = request.session.pop("rede_login", None) or {}
    if (login.get("rede") != rede or not secrets.compare_digest(login.get("estado", ""), request.GET.get("state", ""))
            or time.time() - login.get("em", 0) > LOGIN_MAX):
        request.session["redes_erro"] = f"O login no {prov.nome} expirou ou não confere. Tente de novo."
        return redirect(URL)
    if request.GET.get("error") or not request.GET.get("code"):
        request.session["redes_erro"] = f"A conexão com o {prov.nome} foi cancelada."
        return redirect(URL)
    empresa = request.empresa
    try:
        cred = prov.trocar_codigo(request.GET["code"], _retorno(request, rede), login.get("verificador", ""))
        opcoes = [o for o in prov.contas(cred) if o.get("externo_id")]
    except ErroRede as e:
        request.session["redes_erro"] = f"Não conectou: {provedores.explicar(prov.nome, e)}"
        return redirect(URL)
    if not opcoes:
        request.session["redes_erro"] = (f"Esse login não administra nenhum(a) {prov.rotulo_conta} no {prov.nome}. "
                                         "Entre com quem administra a conta da empresa.")
        return redirect(URL)
    credencial = provedores.nova_credencial()
    cofre.guardar(empresa, provedores.cofre_chave(credencial), cred, conta=prov.nome, usuario=request.usuario)
    if len(opcoes) == 1:
        feitas, recusadas = provedores.ligar(empresa, request.usuario, rede, credencial, opcoes)
        if not feitas:
            cofre.apagar(empresa, provedores.cofre_chave(credencial))
        _depois_de_ligar(feitas)
        request.session["redes_ok"] = _resumo(feitas, recusadas, prov)
        return redirect(URL)
    request.session["rede_opcoes"] = {"rede": rede, "credencial": credencial, "opcoes": opcoes}
    return redirect(f"{URL}/escolher")


def _depois_de_ligar(contas):
    from fila.tarefas import enfileirar

    for c in contas:
        if "comentarios" in provedores.de(c.rede).recursos:
            enfileirar("conversas.comentarios_conta", empresa=c.empresa, chave=f"comentrede:{c.id}", conta_id=c.id)


@exige_sessao("conversas", "gerenciar")
def escolher(request):
    """Depois do login: quais páginas, canais, locais ou pastas ligar."""
    dados = request.session.get("rede_opcoes") or {}
    prov = provedores.de(dados.get("rede", ""))
    if prov is None:
        return redirect(URL)
    empresa = request.empresa
    if request.method == "POST":
        request.session.pop("rede_opcoes", None)
        marcadas = set(request.POST.getlist("conta"))
        escolhidas = [o for o in dados["opcoes"] if o["externo_id"] in marcadas]
        feitas, recusadas = provedores.ligar(empresa, request.usuario, prov.chave, dados["credencial"], escolhidas)
        if not feitas:
            cofre.apagar(empresa, provedores.cofre_chave(dados["credencial"]))
        _depois_de_ligar(feitas)
        request.session["redes_ok"] = _resumo(feitas, recusadas, prov)
        return redirect(URL)
    ligadas = set(ContaRede.objects.filter(empresa=empresa, rede=prov.chave).values_list("externo_id", flat=True))
    opcoes = [{**o, "ligada": o["externo_id"] in ligadas} for o in dados["opcoes"]]
    return render(request, "conversas/redes_escolher.html", {"prov": prov, "opcoes": opcoes})


@exige_sessao("conversas", "gerenciar")
@require_POST
def conta(request, cid):
    c = ContaRede.objects.filter(empresa=request.empresa, id=cid).first()
    if c is None:
        raise Http404
    acao = request.POST.get("acao")
    if acao == "opcoes":
        for campo in ("publicar", "comentarios", "mensagens", "criar_leads"):
            setattr(c, campo, bool(request.POST.get(campo)))
        c.save(update_fields=["publicar", "comentarios", "mensagens", "criar_leads"])
        request.session["redes_ok"] = "Preferências salvas."
    elif acao == "buscar":
        _depois_de_ligar([c])
        request.session["redes_ok"] = "Buscando os comentários recentes: aparecem em instantes em Conversas → Comentários."
    elif acao == "remover":
        nome = f"{c.nome} ({c.rede_nome})"
        provedores.desligar(c)
        request.session["redes_ok"] = f"{nome} desligada. O que já foi trazido continua no CRM."
    return redirect(URL)


@exige_sessao("conversas", "gerenciar")
@require_POST
def conectar_telegram(request):
    from leads.fontes import base_publica

    empresa = request.empresa
    prov = provedores.de("telegram")
    if not permitir(f"redes-login:{empresa.pk}", 30, 3600):
        request.session["redes_erro"] = "Muitas tentativas. Tente daqui a pouco."
        return redirect(URL)
    token_bot = (request.POST.get("token") or "").strip()
    try:
        o = prov.conectar(token_bot, request.POST.get("canal", ""))
        credencial = provedores.nova_credencial()
        chave = provedores.cofre_chave(credencial)
        cofre.guardar(empresa, chave, {"access": token_bot}, conta=f"@{o['usuario']}", usuario=request.usuario)
        feitas, recusadas = provedores.ligar(empresa, request.usuario, "telegram", credencial, [o])
        if not feitas:
            cofre.apagar(empresa, chave)
            raise ErroRede("este bot já está ligado em outra empresa")
        c = feitas[0]
        segredo = prov.ativar_webhook(c, token_bot, f"{base_publica(request)}/api/conversas/telegram/{c.token_webhook}")
        cofre.guardar(empresa, chave, {"access": token_bot, "segredo": segredo}, conta=f"@{o['usuario']}",
                      usuario=request.usuario)
    except ErroRede as e:
        request.session["redes_erro"] = f"Não conectou o Telegram: {e}."
        return redirect(URL)
    canal = c.extra.get("canal_nome")
    request.session["redes_ok"] = f"Bot @{c.usuario} ligado: as mensagens chegam na Caixa de entrada." + (
        f" Os posts podem ir para o canal {canal}." if canal else "")
    return redirect(URL)


@csrf_exempt
def webhook_telegram(request, token):
    if request.method != "POST":
        return HttpResponse(status=405)
    c = ContaRede.objects.select_related("empresa").filter(rede="telegram", token_webhook=token).first()
    if c is None:
        raise Http404
    cred = cofre.ler(c.empresa, provedores.cofre_chave(c.credencial)) or {}
    if not telegram.segredo_ok(cred, request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")):
        return HttpResponseForbidden()
    if len(request.body) > 1024 * 1024:
        return HttpResponse(status=413)
    try:
        update = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponse(status=400)
    ContaRede.objects.filter(pk=c.pk).update(ultimo_evento_em=timezone.now())
    telegram.receber(c, update)
    return HttpResponse("ok")
