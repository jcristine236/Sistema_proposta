"""Configuração do envio de e-mail da empresa (remetente + servidor SMTP no cofre)."""

from django.shortcuts import redirect, render

import secrets

from django.views.decorators.http import require_POST

from integracoes import cofre, microsoft
from marketing import envio as sv
from marketing import ritmo
from marketing.models import Assinatura, CaixaEnvio, ConfigEnvio, MensagemRecebida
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
    try:
        ms = cofre.ler(empresa, microsoft.PROVEDOR) or {}
        imap = cofre.ler(empresa, "email.imap") or {}
    except cofre.CofreIlegivel:
        ms, imap = {}, {}
    from marketing.render import url_base

    base = url_base(empresa)
    avisos = {p: f"{base}/webhooks/{p}?empresa={empresa.slug}&t={config.token_avisos}"
              for p in ("ses", "brevo")} if config and config.token_avisos else {}
    return render(request, "marketing/envio.html", {
        "c": config, "smtp": {k: v for k, v in smtp.items() if k != "senha"}, "tem_senha": bool(smtp.get("senha")),
        "presets": sv.PRESETS, "dominio": dominio, "pode_editar": pode_agir(request, "envio_email", "editar"),
        "ms": {k: v for k, v in ms.items() if k != "client_secret"}, "ms_segredo": bool(ms.get("client_secret")),
        "imap": {k: v for k, v in imap.items() if k != "senha"}, "imap_senha": bool(imap.get("senha")),
        "avisos": avisos, **extra})


@exige_sessao("envio_email", "ver")
def envio(request):
    if request.method != "POST":
        return _tela(request, ok=request.GET.get("ok"))
    if not pode_agir(request, "envio_email", "editar"):
        return redirect("/admin/sem-permissao")
    f, empresa = request.POST, request.empresa
    acao = f.get("acao")
    if acao == "testar":
        return _testar(request)
    if acao in ("cadencias", "testar_m365", "imap", "imap_remover", "token"):
        config = sv.config_de(empresa)
        if config is None:
            return _tela(request, erro="Salve primeiro o remetente (formulário ao lado).")
        return {"cadencias": _cadencias, "testar_m365": _testar_m365, "imap": _imap, "imap_remover": _imap_remover,
                "token": _token}[acao](request, config)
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


def _numero(f, nome, padrao, minimo, maximo):
    try:
        return max(minimo, min(int(f.get(nome) or padrao), maximo))
    except ValueError:
        return padrao


def _cadencias(request, config):
    f, empresa = request.POST, request.empresa
    canal = "microsoft365" if f.get("canal_cadencias") == "microsoft365" else "smtp"
    if canal == "microsoft365":
        atual = cofre.ler(empresa, microsoft.PROVEDOR) or {}
        dados = {"tenant": txt(f, "tenant", 100), "client_id": txt(f, "client_id", 100),
                 "client_secret": (f.get("client_secret") or atual.get("client_secret") or "")[:500]}
        if not all(dados.values()):
            return _tela(request, erro="Para o Microsoft 365, informe o ID do locatário (tenant), o ID do aplicativo e o segredo.")
        if dados != atual:
            cofre.guardar(empresa, microsoft.PROVEDOR, dados, conta=dados["tenant"], usuario=request.usuario)
            from django.core.cache import cache

            cache.delete(f"ms365-token:{empresa.pk}")
    config.canal_cadencias = canal
    config.limite_diario_caixa = _numero(f, "limite_diario_caixa", 40, 5, 300)
    config.intervalo_min_seg = _numero(f, "intervalo_min_seg", 90, 30, 3600)
    config.intervalo_max_seg = max(config.intervalo_min_seg, _numero(f, "intervalo_max_seg", 300, 30, 7200))
    config.save()
    registrar(request, "EDITAR", "Envio de e-mail", f"Cadências por {canal}, {config.limite_diario_caixa}/dia por caixa")
    return redirect("/admin/marketing/envio?ok=1")


def _testar_m365(request, config):
    eu = request.usuario
    try:
        nome = microsoft.testar(request.empresa, eu.email)
    except microsoft.ErroMicrosoft as e:
        return _tela(request, erro=f"Microsoft 365 recusou: {e}. Confira as permissões do aplicativo (Mail.Send e "
                                   f"Mail.ReadWrite, com consentimento do administrador) e se ele alcança a caixa {eu.email}.")
    return _tela(request, ok_teste=f"Conectado ao Microsoft 365: a caixa {eu.email} ({nome}) está acessível.")


def _imap(request, config):
    f, empresa = request.POST, request.empresa
    atual = cofre.ler(empresa, "email.imap") or {}
    host, usuario = txt(f, "imap_host", 200), txt(f, "imap_usuario", 200)
    senha = f.get("imap_senha") or atual.get("senha") or ""
    porta = _numero(f, "imap_porta", 993, 1, 65535)
    if not host or not usuario or not senha:
        return _tela(request, erro="Informe servidor, usuário e senha da caixa IMAP.")
    cofre.guardar(empresa, "email.imap", {"host": host, "porta": porta, "usuario": usuario, "senha": senha[:500]},
                  conta=usuario, usuario=request.usuario)
    registrar(request, "EDITAR", "Envio de e-mail", f"Leitura IMAP de {usuario}")
    return redirect("/admin/marketing/envio?ok=1")


def _imap_remover(request, config):
    cofre.apagar(request.empresa, "email.imap")
    return redirect("/admin/marketing/envio?ok=1")


def _token(request, config):
    config.token_avisos = secrets.token_urlsafe(24)
    config.save(update_fields=["token_avisos"])
    registrar(request, "EDITAR", "Envio de e-mail", "Novo endereço de avisos do provedor")
    return redirect("/admin/marketing/envio?ok=1#avisos")


# ------------------------------------------------------------------ saúde do envio

@exige_sessao("envio_email", "ver")
def saude(request):
    from marketing.dominio import verificar

    empresa = request.empresa
    config = sv.config_de(empresa)
    caixas = list(CaixaEnvio.objects.filter(empresa=empresa))
    for c in caixas:
        c.s = ritmo.saude(empresa, c.email)
    dominio_itens = None
    if request.GET.get("verificar") and config:
        dominio = sv.dominio(config.email_remetente)
        smtp = {}
        try:
            smtp = cofre.ler(empresa, sv.PROVEDOR_COFRE) or {}
        except cofre.CofreIlegivel:
            pass
        provedor = next((k for k, p in sv.PRESETS.items() if p[1] and p[1] == smtp.get("host")), "")
        dominio_itens = verificar(dominio, config.canal_cadencias, provedor if config.provedor != "teste" else "")
        alvo = sv.dominio(request.GET.get("dominio") or "") if "@" in (request.GET.get("dominio") or "") else ""
        if alvo and alvo != dominio:
            dominio_itens += verificar(alvo, "smtp", provedor)
    return render(request, "marketing/saude.html", {
        "c": config, "caixas": caixas, "dominio_itens": dominio_itens,
        "mensagens": MensagemRecebida.objects.filter(empresa=empresa).select_related("envio")[:40],
        "pode_editar": pode_agir(request, "envio_email", "editar"),
        "limite_devolucao": int(ritmo.LIMITE_DEVOLUCAO * 100)})


@require_POST
@exige_sessao("envio_email", "editar")
def retomar_caixa(request, cid):
    c = CaixaEnvio.objects.filter(empresa=request.empresa, id=cid).first()
    if c:
        c.pausada_motivo = ""
        c.save(update_fields=["pausada_motivo"])
        registrar(request, "EDITAR", "Envio de e-mail", f"Caixa {c.email} retomada")
    return redirect("/admin/marketing/saude")


# ------------------------------------------------------------------ assinatura do vendedor

@exige_sessao("cadencias")
def assinatura(request):
    empresa, eu = request.empresa, request.usuario
    a = Assinatura.objects.filter(empresa=empresa, usuario=eu).first()
    if request.method == "POST":
        texto = (request.POST.get("texto") or "").strip()[:1500]
        Assinatura.objects.update_or_create(empresa=empresa, usuario=eu, defaults={"texto": texto})
        return redirect("/admin/marketing/assinatura?ok=1")
    from marketing.render import Destino, montar_pessoal

    exemplo = [{"tipo": "texto", "texto": "Olá, Maria, tudo bem?\n\nTexto do e-mail da cadência."}]
    padrao = sv.assinatura_padrao(empresa, eu)
    previa = montar_pessoal(empresa, "Assunto", exemplo, Destino(nome="Maria"),
                            assinatura=a.texto if a else padrao, previa=True)
    return render(request, "marketing/assinatura.html", {"a": a, "padrao": padrao, "previa": previa.html,
                                                          "ok": request.GET.get("ok")})
