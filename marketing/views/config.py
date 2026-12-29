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
    from marketing import assistente_m365
    from marketing.verificacao import COFRE as COFRE_VERIF
    from marketing.verificacao import SERVICOS

    try:
        verif = cofre.ler(empresa, COFRE_VERIF) or {}
    except cofre.CofreIlegivel:
        verif = {}
    preset = next((k for k, p in sv.PRESETS.items() if p[1] and p[1] == smtp.get("host")), "outro")
    if request.GET.get("erro") == "remetente":
        extra.setdefault("erro", "Salve primeiro o remetente para configurar o Microsoft 365.")
    return render(request, "marketing/envio.html", {
        "m365": assistente_m365.resumo(config), "limites": ritmo.LIMITES, "margem": int(ritmo.MARGEM * 100),
        "teto_m365": int(ritmo.LIMITES["microsoft365"]["dia"] * ritmo.MARGEM), "teto_rec": ritmo.TETO_RECOMENDADO,
        "aq_inicio": ritmo.AQUECIMENTO_INICIO, "aq_semana": ritmo.AQUECIMENTO_POR_SEMANA,
        "nota_cota": ritmo.LIMITES[preset]["nota"], "servicos": SERVICOS,
        "verificador": {"servico": verif.get("servico", ""), "tem_chave": bool(verif.get("chave"))},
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
    if acao in ("cadencias", "testar_m365", "imap", "imap_remover", "token", "verificacao"):
        config = sv.config_de(empresa)
        if config is None:
            return _tela(request, erro="Salve primeiro o remetente (formulário ao lado).")
        return {"cadencias": _cadencias, "testar_m365": _testar_m365, "imap": _imap, "imap_remover": _imap_remover,
                "token": _token, "verificacao": _verificacao}[acao](request, config)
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
        "endereco": txt(f, "endereco", 250), "provedor": provedor, "limite_por_hora": limite,
        "cota_diaria": _numero(f, "cota_diaria", None, 1, 10_000_000) if f.get("cota_diaria") else None,
        "cota_por_segundo": _numero(f, "cota_por_segundo", None, 1, 100_000) if f.get("cota_por_segundo") else None})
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
    f = request.POST
    canal = "microsoft365" if f.get("canal_cadencias") == "microsoft365" else "smtp"
    if canal == "microsoft365" and config.canal_cadencias != "microsoft365":
        from marketing import assistente_m365

        if not assistente_m365.resumo(config)["pronto"]:
            return redirect("/admin/marketing/envio/microsoft365")  # liga só depois de validado
    config.canal_cadencias = canal
    config.limite_automatico = bool(f.get("limite_automatico"))
    config.aquecimento = bool(f.get("aquecimento"))
    config.limite_diario_caixa = _numero(f, "limite_diario_caixa", 40, 5, ritmo.teto_provedor_caixa(config))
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


def _verificacao(request, config):
    from marketing.verificacao import COFRE as COFRE_VERIF
    from marketing.verificacao import SERVICOS

    f, empresa = request.POST, request.empresa
    config.verificar_smtp, config.bloquear_arriscados = bool(f.get("verificar_smtp")), bool(f.get("bloquear_arriscados"))
    config.save(update_fields=["verificar_smtp", "bloquear_arriscados"])
    servico = f.get("servico") or ""
    if servico in SERVICOS:
        atual = cofre.ler(empresa, COFRE_VERIF) or {}
        chave = (f.get("chave_servico") or (atual.get("chave") if atual.get("servico") == servico else "") or "")[:300]
        if not chave:
            return _tela(request, erro=f"Informe a chave da API do {SERVICOS[servico][0]}.")
        cofre.guardar(empresa, COFRE_VERIF, {"servico": servico, "chave": chave}, conta=servico, usuario=request.usuario)
    else:
        cofre.apagar(empresa, COFRE_VERIF)
    registrar(request, "EDITAR", "Envio de e-mail", "Verificação antes de enviar" + (f" ({servico})" if servico else ""))
    return redirect("/admin/marketing/envio?ok=1#verificacao")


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
        c.lim = ritmo.limite_do_dia(empresa, c.email, config)
    from datetime import timedelta

    from django.db.models import Count
    from django.utils import timezone

    from marketing import verificacao
    from marketing.models import Envio, EstadoEnvio, VerificacaoEmail

    desde = timezone.now() - timedelta(days=30)
    contagem = dict(VerificacaoEmail.objects.filter(empresa=empresa, verificado_em__gte=desde)
                    .values_list("situacao").annotate(n=Count("id")).order_by())
    barrados = Envio.objects.filter(empresa=empresa, estado=EstadoEnvio.INVALIDO, criado_em__gte=desde).count()
    consulta = None
    alvo = (request.GET.get("email") or "").strip()
    if alvo:
        consulta = verificacao.verificar(empresa, alvo, profunda=True, usar_guardado=False)
        consulta.email = alvo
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
        "limite_devolucao": int(ritmo.LIMITE_DEVOLUCAO * 100),
        "verif": {"validos": contagem.get("valido", 0), "arriscados": contagem.get("arriscado", 0),
                  "invalidos": contagem.get("invalido", 0), "desconhecidos": contagem.get("desconhecido", 0),
                  "barrados": barrados}, "consulta": consulta, "hoje": timezone.localdate()})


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
    from marketing import assinatura as visual

    empresa, eu = request.empresa, request.usuario
    a = Assinatura.objects.filter(empresa=empresa, usuario=eu).first()
    avisos = []
    if request.method == "POST":
        modo = "visual" if request.POST.get("modo") == "visual" else "texto"
        texto = (request.POST.get("texto") or "").strip()[:1500]
        dados, avisos = visual.limpar(request.POST)
        a, _ = Assinatura.objects.update_or_create(empresa=empresa, usuario=eu,
                                                   defaults={"texto": texto, "modo": modo, "dados": dados})
        if not avisos:
            return redirect("/admin/marketing/assinatura?ok=1")
    padrao = sv.assinatura_padrao(empresa, eu)
    dados = (a.dados if a and a.dados else {"nome": eu.nome, "empresa": empresa.nome, "email": eu.email,
                                             "layout": "lado", "cor": "#1e3a8a"})
    return render(request, "marketing/assinatura.html", {
        "a": a, "padrao": padrao, "modo": a.modo if a else "texto", "d": dados, "redes_d": dados.get("redes") or {},
        "previa": _previa_assinatura(empresa, a.dados if a and a.modo == "visual" and a.dados else
                                     (a.texto if a else padrao)),
        "layouts": visual.LAYOUTS, "redes": visual.REDES, "ok": request.GET.get("ok"), "avisos": avisos})


def _previa_assinatura(empresa, assinatura):
    from marketing.render import montar_pessoal

    exemplo = [{"tipo": "texto", "texto": "Olá, Maria, tudo bem?\n\nTexto do e-mail da cadência."}]
    return montar_pessoal(empresa, "Assunto", exemplo, Destino(nome="Maria"), assinatura=assinatura, previa=True).html


@exige_sessao("cadencias")
@require_POST
def assinatura_previa(request):
    """Prévia ao vivo do editor (nada é salvo)."""
    from django.http import JsonResponse

    from marketing import assinatura as visual

    if request.POST.get("modo") == "visual":
        dados, avisos = visual.limpar(request.POST)
        return JsonResponse({"html": _previa_assinatura(request.empresa, dados), "avisos": avisos})
    return JsonResponse({"html": _previa_assinatura(request.empresa, (request.POST.get("texto") or "")[:1500]),
                         "avisos": []})


@exige_sessao("cadencias")
@require_POST
def assinatura_imagem(request):
    """Foto, logo ou banner da assinatura: confere o tipo pelos bytes, reduz para o tamanho de e-mail e tira os
    metadados (recodifica a imagem)."""
    import io

    from django.conf import settings
    from django.http import JsonResponse
    from PIL import Image, UnidentifiedImageError

    from nucleo.limite import permitir
    from nucleo.models import Upload
    from painel.views.cadastros_uploads import tipo_imagem

    if not permitir(f"assinatura-img:{request.usuario.id}", 30, 60 * 60):
        return JsonResponse({"erro": "Muitos envios. Tente mais tarde."}, status=429)
    arq = request.FILES.get("arquivo")
    if arq is None or arq.size > 3 * 1024 * 1024:
        return JsonResponse({"erro": "Envie uma imagem de até 3 MB."}, status=400)
    bruto = arq.read()
    if not tipo_imagem(bruto):
        return JsonResponse({"erro": "Formato não aceito. Use PNG, JPG, WebP ou GIF."}, status=415)
    largura = 960 if request.POST.get("tipo") == "banner" else 320
    try:
        img = Image.open(io.BytesIO(bruto))
        img.load()
    except (UnidentifiedImageError, OSError):
        return JsonResponse({"erro": "Não foi possível ler a imagem."}, status=400)
    if img.width * img.height > 40_000_000:
        return JsonResponse({"erro": "Imagem grande demais."}, status=400)
    img.thumbnail((largura, largura * 3))
    transparente = img.mode in ("RGBA", "LA", "P")
    saida = io.BytesIO()
    if transparente:
        img.convert("RGBA").save(saida, "PNG", optimize=True)
        ext, mime = "png", "image/png"
    else:
        img.convert("RGB").save(saida, "JPEG", quality=85, optimize=True)
        ext, mime = "jpg", "image/jpeg"
    nome = f"{secrets.token_hex(16)}.{ext}"
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with open(settings.UPLOAD_DIR / nome, "xb") as f:
        f.write(saida.getvalue())
    Upload.objects.create(empresa=request.empresa, arquivo=nome, nome=(arq.name or "")[:200], mime=mime,
                          tamanho=len(saida.getvalue()))
    return JsonResponse({"url": f"/uploads/{nome}"})
