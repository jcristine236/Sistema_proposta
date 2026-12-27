"""Configuração do envio de e-mail da empresa (remetente + servidor SMTP no cofre)."""

from django.shortcuts import redirect, render

from integracoes import cofre
from marketing import envio as sv
from marketing.models import ConfigEnvio
from marketing.render import Destino, montar
from marketing.views import registrar
from nucleo.auth import exige_sessao, pode_agir
from painel.views.cadastros import txt


def _tela(request, **extra):
    empresa = request.empresa
    config = sv.config_de(empresa)
    try:
        smtp = cofre.ler(empresa, sv.PROVEDOR_COFRE) or {}
    except cofre.CofreIlegivel:
        smtp = {}
        extra.setdefault("erro", "A senha salva não abre com a chave atual do cofre. Cadastre a senha de novo.")
    dominio = (config.email_remetente.split("@")[-1] if config and "@" in config.email_remetente else "seudominio.com.br")
    return render(request, "marketing/envio.html", {
        "c": config, "smtp": {k: v for k, v in smtp.items() if k != "senha"}, "tem_senha": bool(smtp.get("senha")),
        "presets": sv.PRESETS, "dominio": dominio, "pode_editar": pode_agir(request, "envio_email", "editar"), **extra})


@exige_sessao("envio_email", "ver")
def envio(request):
    if request.method != "POST":
        return _tela(request, ok=request.GET.get("ok"))
    if not pode_agir(request, "envio_email", "editar"):
        return redirect("/admin/sem-permissao")
    f, empresa = request.POST, request.empresa
    if f.get("acao") == "testar":
        return _testar(request)
    nome, email = txt(f, "nome_remetente", 80), txt(f, "email_remetente", 160).lower()
    if not nome or not sv.email_valido(email):
        return _tela(request, erro="Informe o nome e um e-mail de remetente válido.")
    responder = txt(f, "responder_para", 160).lower()
    if responder and not sv.email_valido(responder):
        return _tela(request, erro="E-mail de resposta inválido.")
    provedor = "teste" if f.get("modo_teste") else "smtp"
    try:
        limite = max(10, min(int(f.get("limite_por_hora") or 300), 20000))
    except ValueError:
        limite = 300
    if provedor == "smtp":
        atual = cofre.ler(empresa, sv.PROVEDOR_COFRE) or {} if not request.POST.get("senha") else {}
        host = txt(f, "host", 200)
        try:
            porta = int(f.get("porta") or 587)
        except ValueError:
            porta = 0
        if not host or porta not in (25, 465, 587, 2525):
            return _tela(request, erro="Informe o servidor SMTP e a porta (587, 465, 2525 ou 25).")
        senha = f.get("senha") or atual.get("senha") or ""
        cofre.guardar(empresa, sv.PROVEDOR_COFRE, {"host": host, "porta": porta, "usuario": txt(f, "usuario", 200),
                                                   "senha": senha[:500]}, conta=email, usuario=request.usuario)
    ConfigEnvio.objects.update_or_create(empresa=empresa, defaults={
        "nome_remetente": nome, "email_remetente": email, "responder_para": responder,
        "endereco": txt(f, "endereco", 250), "provedor": provedor, "limite_por_hora": limite})
    registrar(request, "EDITAR", "Envio de e-mail", f"Remetente {email}" + (" (modo teste)" if provedor == "teste" else ""))
    return redirect("/admin/marketing/envio?ok=1")


def _testar(request):
    empresa, eu = request.empresa, request.usuario
    config = sv.config_de(empresa)
    if config is None:
        return _tela(request, erro="Salve a configuração antes de testar.")
    blocos = [{"tipo": "titulo", "texto": "Teste de envio"},
              {"tipo": "texto", "texto": f"Se você recebeu este e-mail, o envio da **{empresa.nome}** está funcionando."}]
    m = montar(empresa, "Teste de envio", blocos, Destino(nome=eu.nome), endereco=config.endereco)
    from django.core.mail import EmailMultiAlternatives

    try:
        msg = EmailMultiAlternatives(m.assunto, m.texto, f"{config.nome_remetente} <{config.email_remetente}>", [eu.email],
                                     connection=sv.conexao(empresa, config))
        msg.attach_alternative(m.html, "text/html")
        msg.send()
    except Exception as e:  # noqa: BLE001 — mostra o erro do servidor para quem está configurando
        return _tela(request, erro=f"O servidor recusou o envio: {str(e)[:300]}")
    aviso = " (modo teste: nada foi enviado de verdade)" if config.provedor == "teste" else ""
    return _tela(request, ok_teste=f"E-mail de teste enviado para {eu.email}{aviso}.")
