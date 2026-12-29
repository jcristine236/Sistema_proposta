"""Telas de Conversas: caixa de entrada, conversa, escrever e-mail e sincronização da caixa do Outlook."""

from urllib.parse import urlencode

from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from contatos.models import Contato, Pessoa
from conversas import correio
from conversas.models import Canal, Direcao, Origem
from conversas.ouvintes import visiveis
from marketing.envio import config_de, normalizar
from marketing.models import CaixaEnvio, Supressao
from nucleo.auth import exige_sessao, pode_agir
from nucleo.eventos import consultar
from nucleo.permissoes import pode

FILTROS = [("minhas", "Minhas"), ("nao_lidas", "Não lidas"), ("aguardando", "Aguardando resposta"),
           ("fila", "Sem responsável"), ("todas", "Todas"),
           ("arquivadas", "Arquivadas")]


def _usuarios(empresa):
    from nucleo.models import Usuario

    return list(Usuario.objects.filter(Q(membros__empresa=empresa) | Q(todas_empresas=True), ativo=True)
                .distinct().order_by("nome").only("id", "nome"))


def _conversa(request, cid):
    c = visiveis(request.empresa, request.usuario).filter(id=cid).select_related(
        "contato", "pessoa", "pessoa__organizacao", "responsavel").first()
    if c is None:
        raise Http404
    return c


def _voltar(valor: str, padrao: str) -> str:
    return valor if valor.startswith("/admin/") and "//" not in valor else padrao


@exige_sessao("conversas")
def caixa(request):
    empresa, u = request.empresa, request.usuario
    ver = request.GET.get("ver") or "minhas"
    q = (request.GET.get("q") or "").strip()[:100]
    qs = visiveis(empresa, u).select_related("responsavel")
    if ver == "arquivadas":
        qs = qs.filter(arquivada=True)
    else:
        qs = qs.filter(arquivada=False)
        if ver == "minhas":
            qs = qs.filter(responsavel=u)
        elif ver == "nao_lidas":
            qs = qs.filter(nao_lida=True)
        elif ver == "fila":
            qs = qs.filter(responsavel__isnull=True)
        elif ver == "aguardando":
            qs = qs.filter(ultima_direcao=Direcao.ENTRADA)
    canal = request.GET.get("canal") or ""
    if canal not in Canal.values:
        canal = ""
    if canal:
        qs = qs.filter(canal=canal)
    if request.GET.get("pessoa"):
        qs = qs.filter(pessoa_id=request.GET["pessoa"])
    elif request.GET.get("contato"):
        qs = qs.filter(Q(contato_id=request.GET["contato"]) | Q(pessoa__organizacao_id=request.GET["contato"]))
    if q:
        qs = qs.filter(Q(assunto__icontains=q) | Q(email__icontains=q) | Q(nome__icontains=q) |
                       Q(contato__organizacao__icontains=q) | Q(previa__icontains=q))
    atual = None
    mensagens = []
    cid = request.GET.get("c")
    if cid:
        atual = _conversa(request, cid)
        if atual.nao_lida and (atual.responsavel_id in (None, u.id)):
            atual.nao_lida = False
            atual.save(update_fields=["nao_lida"])
        for m in atual.mensagens.select_related("envio", "autor").prefetch_related("arquivos"):
            m.novo = correio.texto_novo(m.texto) if m.direcao == Direcao.ENTRADA else m.texto
            m.tem_historico = m.direcao == Direcao.ENTRADA and len(m.novo) < len(m.texto.strip())
            m.aberto_em = m.envio.aberto_em if m.envio_id and m.origem == Origem.CRM else None
            mensagens.append(m)
    lista = list(qs.order_by("-ultima_em")[:200])
    por_canal = dict(visiveis(empresa, u).filter(nao_lida=True, arquivada=False).order_by()
                     .values("canal").annotate(n=Count("id")).values_list("canal", "n"))
    nao_lidas = sum(por_canal.values())
    abas = [{"chave": "", "nome": "Todos", "n": nao_lidas}] + [
        {"chave": k, "nome": n, "n": por_canal.get(k, 0)} for k, n in Canal.choices]
    sup = Supressao.objects.filter(empresa=empresa, email=atual.email).first() if atual and atual.email else None
    return render(request, "conversas/caixa.html", {
        "lista": lista, "atual": atual, "mensagens": mensagens, "ver": ver, "q": q, "filtros": FILTROS,
        "abas": abas, "canal": canal,
        "nao_lidas": nao_lidas, "supressao": sup,
        "pode_responder": pode(u, "conversas", "responder"),
        "pode_gerenciar": pode(u, "conversas", "gerenciar"),
        "usuarios": _usuarios(empresa) if atual else [],
        "configurado": config_de(empresa) is not None,
        "qs_lista": urlencode({k: v for k, v in (("ver", ver), ("q", q), ("canal", canal),
                                                 ("contato", request.GET.get("contato", "")),
                                                 ("pessoa", request.GET.get("pessoa", ""))) if v}),
        "filtro_contato": request.GET.get("contato") or request.GET.get("pessoa") or "",
        "msg": request.GET.get("ok") == "1" and "E-mail enviado." or request.session.pop("conversas_ok", ""),
        "ia": _painel_ia(request, atual),
        "erro": request.session.pop("conversas_erro", ""),
        "wa_ligado": wa_ligado(empresa),
        "rascunho": request.session.pop("conversas_rascunho", ""),
        **(_contexto_modelos(empresa, atual, wa_ligado(empresa)) if atual and atual.canal == "whatsapp"
           else {"precisa_modelo": False}),
        "prazo_social": _prazo_social(atual),
    })


@exige_sessao("conversas", "responder")
@require_POST
def responder(request, cid):
    c = _conversa(request, cid)
    destino = f"{correio.link(c)}#fim"
    if c.canal == "whatsapp":
        from conversas import whatsapp as wa

        try:
            wa.enviar(request.empresa, request.usuario, c, request.POST.get("texto", ""),
                      correio.ler_uploads(request.FILES.getlist("anexos"), whatsapp=True))
        except (wa.ErroEnvio, correio.ErroEnvio) as e:
            request.session["conversas_erro"] = str(e)
            request.session["conversas_rascunho"] = request.POST.get("texto", "")[:4000]
        return redirect(destino)
    if c.canal == "telegram":
        from conversas import social
        from conversas.provedores import telegram

        try:
            telegram.enviar(request, c, request.POST.get("texto", ""),
                            correio.ler_uploads(request.FILES.getlist("anexos"), whatsapp=True))
        except (social.ErroEnvio, correio.ErroEnvio) as e:
            request.session["conversas_erro"] = str(e)
            request.session["conversas_rascunho"] = request.POST.get("texto", "")[:2000]
        return redirect(destino)
    if c.canal in ("messenger", "instagram"):
        from conversas import social

        try:
            social.enviar(request, c, request.POST.get("texto", ""),
                          correio.ler_uploads(request.FILES.getlist("anexos"), whatsapp=True))
        except (social.ErroEnvio, correio.ErroEnvio) as e:
            request.session["conversas_erro"] = str(e)
            request.session["conversas_rascunho"] = request.POST.get("texto", "")[:2000]
        return redirect(destino)
    try:
        anexos = correio.ler_uploads(request.FILES.getlist("anexos"))
        correio.enviar(request.empresa, request.usuario, para=c.email, texto=request.POST.get("texto", ""),
                       conversa=c, rastrear=bool(request.POST.get("rastrear")), anexos=anexos)
    except correio.ErroEnvio as e:
        request.session["conversas_erro"] = str(e)
        request.session["conversas_rascunho"] = request.POST.get("texto", "")[:20000]
    return redirect(destino)


@exige_sessao("conversas")
@require_POST
def acao(request, cid):
    c = _conversa(request, cid)
    a = request.POST.get("acao")
    u = request.usuario
    if a == "arquivar":
        c.arquivada, c.nao_lida = True, False
    elif a == "desarquivar":
        c.arquivada = False
    elif a == "nao_lida":
        c.nao_lida = True
    elif a == "atribuir" and pode_agir(request, "conversas", "gerenciar"):
        rid = request.POST.get("responsavel") or None
        c.responsavel = next((x for x in _usuarios(request.empresa) if x.id == rid), None)
    elif a == "assumir" and pode_agir(request, "conversas", "responder"):
        c.responsavel = u
    elif a == "vincular" and pode_agir(request, "conversas", "responder"):
        p = Pessoa.objects.filter(empresa=request.empresa, id=request.POST.get("pessoa", ""),
                                  excluido_em__isnull=True).select_related("organizacao").first()
        if p is not None:
            c.pessoa, c.contato = p, p.organizacao
            c.nome = p.nome[:200] if c.canal == "whatsapp" or c.nome in ("Facebook", "Instagram") else c.nome
            c.save(update_fields=["pessoa", "contato", "nome"])
            from conversas import social

            social.ligar_na_linha_do_tempo(c, autor=u)
    elif a == "criar_lead" and pode_agir(request, "conversas", "responder") and c.pessoa_id is None:
        from conversas import social

        if c.canal in social.SOCIAIS or c.canal == "telegram":
            c.contato, c.pessoa = social.novo_lead(request.empresa, c.canal, c.nome if c.nome not in (
                "Facebook", "Instagram") else "", c.email.lstrip("@"))
            c.save(update_fields=["pessoa", "contato"])
            social.ligar_na_linha_do_tempo(c, autor=u)
    c.save(update_fields=["arquivada", "nao_lida", "responsavel"])
    if a in ("arquivar", "nao_lida"):
        return redirect(f"/admin/conversas?{request.POST.get('lista', '')}")
    return redirect(correio.link(c))


def _destinatarios(empresa, contato, pessoa):
    """E-mails que dá para escolher: a pessoa, ou a empresa e as pessoas dela."""
    opcoes = []
    if pessoa is not None:
        if pessoa.email:
            opcoes.append({"email": normalizar(pessoa.email), "nome": pessoa.nome, "pessoa": pessoa.id,
                           "contato": pessoa.organizacao_id or ""})
        return opcoes
    if contato is not None:
        for p in contato.pessoas.filter(excluido_em__isnull=True).exclude(email__isnull=True).exclude(email=""):
            opcoes.append({"email": normalizar(p.email), "nome": p.nome, "pessoa": p.id, "contato": contato.id,
                           "cargo": p.cargo or ""})
        if contato.email:
            opcoes.append({"email": normalizar(contato.email), "nome": contato.responsavel or contato.organizacao,
                           "pessoa": "", "contato": contato.id, "cargo": "e-mail da empresa"})
    return opcoes


@exige_sessao("conversas", "responder")
def novo(request):
    empresa, u = request.empresa, request.usuario
    dados = request.POST if request.method == "POST" else request.GET
    pessoa = Pessoa.objects.filter(empresa=empresa, id=dados.get("pessoa"), excluido_em__isnull=True) \
        .select_related("organizacao").first() if dados.get("pessoa") else None
    contato = Contato.objects.filter(empresa=empresa, id=dados.get("contato"), excluido_em__isnull=True).first() \
        if dados.get("contato") and pessoa is None else None
    opcoes = _destinatarios(empresa, contato, pessoa)
    voltar = _voltar(dados.get("voltar", ""), "")
    erro = ""
    if request.method == "POST":
        escolhido = normalizar(request.POST.get("para"))
        op = next((o for o in opcoes if o["email"] == escolhido), None)
        if op is None and escolhido:
            # e-mail digitado: precisa ser de um contato já cadastrado
            org, p = correio.contato_do_email(empresa, escolhido)
            if org or p:
                op = {"email": escolhido, "nome": p.nome if p else (org.responsavel or org.organizacao),
                      "pessoa": p.id if p else "", "contato": org.id if org else ""}
        if op is None:
            erro = "Escolha o destinatário. Só dá para escrever para quem está nos contatos."
        else:
            try:
                p = Pessoa.objects.filter(empresa=empresa, id=op["pessoa"]).first() if op["pessoa"] else None
                org = Contato.objects.filter(empresa=empresa, id=op["contato"]).first() if op["contato"] else None
                anexos = correio.ler_uploads(request.FILES.getlist("anexos"))
                m = correio.enviar(empresa, u, para=op["email"], nome=op["nome"], assunto=request.POST.get("assunto", ""),
                                   texto=request.POST.get("texto", ""), contato=org, pessoa=p,
                                   rastrear=bool(request.POST.get("rastrear")), anexos=anexos)
                return redirect(f"{correio.link(m.conversa)}&ok=1#fim")
            except correio.ErroEnvio as e:
                erro = str(e)
    sup = {s.email: s for s in Supressao.objects.filter(empresa=empresa, email__in=[o["email"] for o in opcoes])}
    for o in opcoes:
        s = sup.get(o["email"])
        o["aviso"] = ("pediu para não receber marketing" if s and s.motivo in (Supressao.Motivo.DESCADASTRO,
                                                                              Supressao.Motivo.MANUAL)
                      else "e-mail devolvido: não dá para enviar" if s else "")
    config = config_de(empresa)
    via = correio.caixa_do_usuario(empresa, u, config) if config else ("", "")
    return render(request, "conversas/novo.html", {
        "pessoa": pessoa, "contato": contato, "opcoes": opcoes, "erro": erro, "voltar": voltar,
        "v": request.POST if request.method == "POST" else {"texto": request.session.pop("conversas_rascunho", "")},
        "configurado": config is not None, "caixa": via[0], "via": via[1],
        "selecionado": normalizar(request.POST.get("para") or dados.get("para")) or (opcoes[0]["email"] if opcoes else ""),
    })


@exige_sessao("conversas", "responder")
def minha_caixa(request):
    """O vendedor liga a sincronização da própria caixa do Microsoft 365 com o CRM."""
    from fila.tarefas import enfileirar
    from integracoes import microsoft

    empresa, u = request.empresa, request.usuario
    config = config_de(empresa)
    disponivel = bool(config and config.provedor != "teste" and config.canal_cadencias == "microsoft365"
                      and microsoft.configurado(empresa))
    email = normalizar(u.email)
    c = CaixaEnvio.objects.filter(empresa=empresa, email=email).first()
    ok = ""
    if request.method == "POST" and disponivel:
        ligar = request.POST.get("acao") == "ligar"
        if ligar:
            c, _ = CaixaEnvio.objects.get_or_create(empresa=empresa, email=email)
            if not c.sincronizar:
                c.sincronizar = True
                c.save(update_fields=["sincronizar"])
                enfileirar("conversas.importar_historico", empresa=empresa, chave=f"historico:{c.id}", caixa_id=c.id,
                           dias=30)
            ok = "Sincronização ligada. As conversas dos últimos 30 dias com seus contatos aparecem em alguns minutos."
        elif c is not None:
            c.sincronizar = False
            c.save(update_fields=["sincronizar"])
            ok = "Sincronização desligada. O que já foi trazido continua no CRM."
    return render(request, "conversas/minha_caixa.html", {
        "disponivel": disponivel, "caixa": c, "email": email, "ok": ok,
        "configurado": config is not None,
        "pode_configurar": pode(u, "envio_email", "editar"),
    })


@exige_sessao("conversas")
def baixar(request, aid):
    """Anexo de uma mensagem: só de conversa que o usuário vê; sempre como download."""
    import re

    from django.http import FileResponse

    from conversas.models import Arquivo

    a = Arquivo.objects.filter(id=aid, empresa=request.empresa).select_related("mensagem").first() \
        if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", aid) else None
    if a is None or not visiveis(request.empresa, request.usuario).filter(id=a.mensagem.conversa_id).exists():
        raise Http404
    caminho = correio.pasta_arquivos() / a.arquivo
    if not caminho.is_file():
        raise Http404
    resp = FileResponse(open(caminho, "rb"), as_attachment=True, filename=a.nome, content_type="application/octet-stream")
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "default-src 'none'; sandbox"
    resp["Cache-Control"] = "private, no-store"
    return resp


@exige_sessao("conversas", "responder")
def whatsapp(request):
    """Chamar no WhatsApp pelo CRM: registra a mensagem na conversa e abre o WhatsApp (Web ou app) com ela.
    Enquanto o WhatsApp não está ligado ao CRM, as respostas não voltam para cá."""
    from conversas import whatsapp as wa

    empresa, u = request.empresa, request.usuario
    dados = request.POST if request.method == "POST" else request.GET
    pessoa = Pessoa.objects.filter(empresa=empresa, id=dados.get("pessoa"), excluido_em__isnull=True) \
        .select_related("organizacao").first() if dados.get("pessoa") else None
    contato = (pessoa.organizacao if pessoa else None) or (Contato.objects.filter(
        empresa=empresa, id=dados.get("contato"), excluido_em__isnull=True).first() if dados.get("contato") else None)
    opcoes = wa.numeros(contato, pessoa)
    numero = wa.normalizar(dados.get("numero") or "") or (opcoes[0]["numero"] if opcoes else "")
    escolhido = next((o for o in opcoes if o["numero"] == numero), None)
    voltar = _voltar(dados.get("voltar", ""), "")
    erro = ""
    ligado = wa.ligado(empresa)
    conversa = wa.conversa_do_numero(empresa, numero) if numero else None
    if request.method == "POST":
        texto = (request.POST.get("texto") or "").strip()[:4000]
        if escolhido is None:
            erro = "Escolha um número do contato."
        elif ligado:
            try:
                c = wa.abrir_para(empresa, u, escolhido)
                if request.POST.get("modelo"):
                    wa.enviar_modelo(empresa, u, c, request.POST["modelo"], _valores(request))
                else:
                    wa.enviar(empresa, u, c, texto, correio.ler_uploads(request.FILES.getlist("anexos"), whatsapp=True))
                return redirect(f"{correio.link(c)}#fim")
            except (wa.ErroEnvio, correio.ErroEnvio) as e:
                erro = str(e)
        elif not texto:
            erro = "Escreva a mensagem."
        else:
            return redirect(wa.registrar_e_link(empresa, u, escolhido, texto))
    return render(request, "conversas/whatsapp.html", {
        "pessoa": pessoa, "contato": contato, "opcoes": opcoes, "numero": numero, "erro": erro, "voltar": voltar,
        "texto": request.POST.get("texto", "") if request.method == "POST"
        else request.session.pop("conversas_rascunho", ""),
        "historico": wa.historico(empresa, numero) if numero else [], "ligado": ligado,
        "conversa": conversa, **_contexto_modelos(empresa, conversa, ligado),
    })


def _painel_ia(request, conversa):
    """Painel do assistente de IA dentro da conversa (quando o módulo está ligado)."""
    if conversa is None:
        return None
    ia = consultar("assistente.painel", request.empresa, padrao=None, conversa=conversa, usuario=request.usuario)
    if ia is not None:
        ia["erro"] = request.session.pop("ia_erro", "")
    return ia


def _prazo_social(c):
    if c is not None and c.canal == "telegram":
        return "livre"  # o Telegram não limita a resposta do bot
    if c is None or c.canal not in ("messenger", "instagram"):
        return ""
    from conversas import social

    return social.prazo(c)


def _valores(request) -> list:
    return [request.POST.get(f"v{i}", "") for i in range(1, 21) if f"v{i}" in request.POST]


def _contexto_modelos(empresa, conversa, ligado) -> dict:
    """API oficial fora da janela de 24 h: só dá para chamar com um modelo aprovado."""
    from conversas import whatsapp as wa

    if not (ligado and wa.precisa_modelo(empresa, conversa)):
        return {"precisa_modelo": False}
    lista = wa.modelos(empresa)
    return {"precisa_modelo": True, "modelos": [
        {**m, "chave": f"{m['nome']}|{m['idioma']}", "qtd": len(m["variaveis"])} for m in lista]}


@exige_sessao("conversas", "responder")
@require_POST
def whatsapp_modelo(request):
    from conversas import whatsapp as wa

    c = _conversa(request, request.POST.get("c", ""))
    if c.canal != "whatsapp":
        raise Http404
    try:
        wa.enviar_modelo(request.empresa, request.usuario, c, request.POST.get("modelo", ""), _valores(request))
    except wa.ErroEnvio as e:
        request.session["conversas_erro"] = str(e)
    return redirect(f"{correio.link(c)}#fim")


@exige_sessao("conversas", "responder")
def buscar_pessoas(request):
    """Para vincular uma conversa a uma pessoa do CRM: busca por nome, e-mail ou empresa."""
    from django.http import JsonResponse

    q = (request.GET.get("q") or "").strip()[:80]
    if len(q) < 2:
        return JsonResponse({"pessoas": []})
    qs = Pessoa.objects.filter(empresa=request.empresa, excluido_em__isnull=True).filter(
        Q(nome__icontains=q) | Q(email__icontains=q) | Q(organizacao__organizacao__icontains=q)
    ).select_related("organizacao").order_by("nome")[:10]
    return JsonResponse({"pessoas": [{"id": p.id, "nome": p.nome, "empresa": p.organizacao.organizacao if p.organizacao
                                      else "", "email": p.email or ""} for p in qs]})


def wa_ligado(empresa) -> bool:
    from conversas import whatsapp as wa

    return wa.ligado(empresa)


@exige_sessao("conversas")
def canais(request):
    """Todos os canais da caixa de entrada num lugar: o que está conectado, quantas conversas e como ligar cada um."""
    from conversas import whatsapp as wa
    from conversas.models import ContaRede, ContaSocial

    empresa, u = request.empresa, request.usuario
    base = visiveis(empresa, u).filter(arquivada=False).order_by()
    abertas = dict(base.values("canal").annotate(n=Count("id")).values_list("canal", "n"))
    nao_lidas = dict(base.filter(nao_lida=True).values("canal").annotate(n=Count("id")).values_list("canal", "n"))
    aguardando = dict(base.filter(ultima_direcao=Direcao.ENTRADA).values("canal").annotate(n=Count("id"))
                      .values_list("canal", "n"))
    envio = config_de(empresa)
    caixa_sinc = CaixaEnvio.objects.filter(empresa=empresa, email=normalizar(u.email), ultima_leitura_em__isnull=False).exists()
    wa_cfg = wa.config(empresa)
    sociais = list(ContaSocial.objects.filter(empresa=empresa))
    telegram = list(ContaRede.objects.filter(empresa=empresa, rede="telegram"))
    fb = [s for s in sociais if s.messenger]
    ig = [s for s in sociais if s.instagram and s.ig_id]
    lista = [
        {"chave": "email", "nome": "E-mail", "cor": "#475569", "sigla": "@",
         "ligado": bool(envio), "detalhe": (f"Envia como {envio.email_remetente}" if envio else "Remetente da empresa não configurado")
         + (" · sua caixa está sincronizada" if caixa_sinc else ""),
         "passos": ["Configure o remetente da empresa (Microsoft 365, Gmail, SMTP de Hostgator, UOL, Locaweb...).",
                    "Cada vendedor liga a sincronização da própria caixa em “Sincronizar meu e-mail”.",
                    "Respostas dos contatos chegam aqui e no histórico do contato."],
         "config": "/admin/marketing/envio", "extra": ("Sincronizar meu e-mail", "/admin/conversas/caixa")},
        {"chave": "whatsapp", "nome": "WhatsApp", "cor": "#16a34a", "sigla": "W",
         "ligado": bool(wa_cfg and wa_cfg.conectado),
         "detalhe": (f"Número +{wa_cfg.numero}" if wa_cfg and wa_cfg.numero else "Conectado") if wa_cfg and wa_cfg.conectado
         else "Nenhum número conectado",
         "passos": ["Escolha: API oficial da Meta (WhatsApp Business) ou leitura do QR Code.",
                    "Na API oficial, entre com a conta do Facebook da empresa e escolha o número.",
                    "No QR Code, abra o WhatsApp no celular → Aparelhos conectados → Conectar e leia o código."],
         "config": "/admin/conversas/whatsapp/config"},
        {"chave": "instagram", "nome": "Instagram Direct", "cor": "#c026d3", "sigla": "IG", "ligado": bool(ig),
         "detalhe": ", ".join("@" + s.ig_usuario for s in ig if s.ig_usuario) or "Nenhuma conta conectada",
         "passos": ["A conta do Instagram precisa ser Profissional e estar ligada a uma página do Facebook.",
                    "Clique em Conectar e entre com o Facebook de quem administra a página.",
                    "Marque a página e permita “mensagens do Instagram”."],
         "config": "/admin/conversas/redes"},
        {"chave": "messenger", "nome": "Facebook Messenger", "cor": "#2563eb", "sigla": "f", "ligado": bool(fb),
         "detalhe": ", ".join(s.page_nome for s in fb if s.page_nome) or "Nenhuma página conectada",
         "passos": ["Você precisa ser administrador da página do Facebook da empresa.",
                    "Clique em Conectar, entre com o Facebook e escolha a página.",
                    "As mensagens e comentários da página passam a chegar aqui."],
         "config": "/admin/conversas/redes"},
        {"chave": "telegram", "nome": "Telegram", "cor": "#0284c7", "sigla": "T", "ligado": bool(telegram),
         "detalhe": ", ".join("@" + t.usuario if t.usuario else t.nome for t in telegram) or "Nenhum bot conectado",
         "passos": ["No Telegram, fale com o @BotFather e envie /newbot.",
                    "Dê um nome ao bot e copie o token que ele devolve.",
                    "Cole o token aqui em Conectar: as conversas com o bot chegam na caixa."],
         "config": "/admin/conversas/redes#rede-telegram"},
    ]
    for c in lista:
        c.update(abertas=abertas.get(c["chave"], 0), nao_lidas=nao_lidas.get(c["chave"], 0),
                 aguardando=aguardando.get(c["chave"], 0))
    return render(request, "conversas/canais.html", {
        "canais": lista, "pode_gerenciar": pode(u, "conversas", "gerenciar"),
        "pode_envio": pode(u, "envio_email", "editar"), "conectados": sum(1 for c in lista if c["ligado"])})
