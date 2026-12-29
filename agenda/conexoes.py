"""Minha agenda e e-mail: cada usuário liga o próprio calendário (Google, Outlook, Apple) e a própria caixa de
e-mail (Gmail, iCloud, Hostgator, UOL, Locaweb...) ao CRM."""

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET

from agenda import calendario as cal_mod
from agenda.models import Calendario
from integracoes import cofre, contas
from integracoes.models import ContaEmail
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from nucleo.limite import ip_cliente, permitir
from nucleo.models import Empresa
from painel.views.cadastros import txt


def _base(request) -> str:
    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL.rstrip("/")
    return request.build_absolute_uri("/").rstrip("/")


def _aviso(request, texto: str, erro: bool = False):
    request.session["conexoes_aviso"] = {"texto": texto, "erro": erro}


def _email_valido(email: str) -> bool:
    import re

    return bool(re.fullmatch(r"[^@\s]{1,64}@[a-z0-9.-]+\.[a-z]{2,24}", email or "", re.I))


def _host_valido(host: str) -> bool:
    import re

    return bool(re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", host or "", re.I))


@exige_sessao("agenda", "ver")
def pagina(request):
    from integracoes import microsoft

    empresa, eu = request.empresa, request.usuario
    if request.method == "POST":
        acao = request.POST.get("acao", "")
        acoes = {"calendario": _salvar_calendario, "novo_link": _novo_link, "ler_agora": _ler_agora,
                 "email": _salvar_email, "testar_email": _testar_email, "remover_email": _remover_email}
        if acao in acoes:
            acoes[acao](request, empresa, eu)
        return redirect("/admin/minha-agenda")
    cal = cal_mod.do_usuario(empresa, eu, criar=True)
    conta = ContaEmail.objects.filter(empresa=empresa, usuario=eu).first()
    tem_url = bool((cofre.ler(empresa, cal.chave_cofre) or {}).get("url"))
    provedor_cal = cal.provedor if cal.provedor in cal_mod.PROVEDORES else "google"
    agora = timezone.now()
    return render(request, "agenda/minha_agenda.html", {
        "cal": cal, "feed": f"{_base(request)}/cal/{cal.token}.ics", "tem_url": tem_url,
        "provedores_cal": cal_mod.PROVEDORES, "provedor_cal": provedor_cal,
        "passos": cal_mod.PROVEDORES[provedor_cal],
        "m365": microsoft.configurado(empresa),
        "proximos": list(cal.eventos.filter(fim__gte=agora).order_by("inicio")[:8]),
        "conta": conta, "provedores_email": {k: contas.servidores(k, conta.email if conta else "")
                                             for k in contas.PROVEDORES},
        "conta_provedor": contas.PROVEDORES.get(conta.provedor, contas.PROVEDORES["outro"])[0] if conta else "",
        "aviso_microsoft": contas.AVISO_MICROSOFT,
        "aviso": request.session.pop("conexoes_aviso", None),
    })


# ---- Calendário -----------------------------------------------------------------------------------

def _salvar_calendario(request, empresa, eu):
    from integracoes import microsoft

    f = request.POST
    cal = cal_mod.do_usuario(empresa, eu, criar=True)
    provedor = txt(f, "provedor", 20)
    cal.provedor = provedor if provedor in cal_mod.PROVEDORES else "outro"
    url = cal_mod._url(txt(f, "url", 1000))
    if url:
        if not url.lower().startswith("https://"):
            return _aviso(request, "O endereço do seu calendário precisa começar com https:// ou webcal://.", True)
        cofre.guardar(empresa, cal.chave_cofre, {"url": url}, conta=f"calendário de {eu.email}"[:200], usuario=eu)
        cal.importar = True
    elif f.get("parar_importar"):
        cofre.apagar(empresa, cal.chave_cofre)
        cal.importar = False
        cal.eventos.all().delete()
        cal.eventos_lidos, cal.erro = 0, ""
    cal.enviar_m365 = bool(f.get("enviar_m365")) and microsoft.configurado(empresa)
    cal.save()
    auditar(request, acao="agenda.calendario", entidade="Calendário", entidade_id=cal.id, descricao=f"Calendário {cal.provedor} atualizado")
    if url:
        _enfileirar_leitura(cal)
    _aviso(request, "Calendário salvo." + (" Estamos lendo os seus horários; atualize em instantes." if url else ""))


def _enfileirar_leitura(cal):
    from fila.tarefas import enfileirar

    enfileirar("agenda.ler_calendario", empresa=cal.empresa, chave=f"ler-cal:{cal.id}", calendario_id=cal.id)


def _novo_link(request, empresa, eu):
    cal = cal_mod.do_usuario(empresa, eu, criar=True)
    cal.token = cal_mod.novo_token()
    cal.save(update_fields=["token"])
    auditar(request, acao="agenda.calendario", entidade="Calendário", entidade_id=cal.id, descricao="Link do calendário trocado")
    _aviso(request, "Link novo gerado. O antigo parou de funcionar: troque no seu calendário.")


def _ler_agora(request, empresa, eu):
    cal = cal_mod.do_usuario(empresa, eu)
    if cal and cal.importar and permitir(f"ler-cal-agora:{cal.id}", 6, 3600):
        _enfileirar_leitura(cal)
        _aviso(request, "Leitura pedida. Atualize a página em instantes.")
    else:
        _aviso(request, "Aguarde um pouco antes de pedir de novo.", True)


# ---- E-mail ---------------------------------------------------------------------------------------

def _salvar_email(request, empresa, eu):
    f = request.POST
    provedor = txt(f, "provedor", 20)
    provedor = provedor if provedor in contas.PROVEDORES else "outro"
    email = txt(f, "email", 160).lower()
    if not _email_valido(email):
        return _aviso(request, "Informe um e-mail válido.", True)
    if ContaEmail.objects.filter(empresa=empresa, email=email).exclude(usuario=eu).exists():
        return _aviso(request, "Essa caixa já está ligada por outro usuário.", True)
    padrao = contas.servidores(provedor, email)
    smtp = (txt(f, "smtp_host", 120) or padrao["smtp_host"]).lower()
    imap = (txt(f, "imap_host", 120) or padrao["imap_host"]).lower()
    try:
        ps = int(txt(f, "smtp_porta", 5) or padrao["smtp_porta"])
        pi = int(txt(f, "imap_porta", 5) or padrao["imap_porta"])
    except ValueError:
        return _aviso(request, "Porta inválida.", True)
    if ps not in (465, 587) or pi not in (993, 143):
        return _aviso(request, "Use as portas 465 ou 587 para envio e 993 ou 143 para leitura.", True)
    if not _host_valido(smtp) or (imap and not _host_valido(imap)):
        return _aviso(request, "Servidor inválido.", True)
    conta = ContaEmail.objects.filter(empresa=empresa, usuario=eu).first() or ContaEmail(empresa=empresa, usuario=eu)
    senha = f.get("senha") or ""
    if conta._state.adding and not senha:
        return _aviso(request, "Informe a senha (ou senha de app) da caixa.", True)
    conta.provedor, conta.email, conta.login = provedor, email, (txt(f, "login", 160) or email)
    conta.smtp_host, conta.smtp_porta, conta.imap_host, conta.imap_porta = smtp, ps, imap, pi
    conta.ler_respostas = bool(f.get("ler_respostas"))
    conta.ativa = True
    if not permitir(f"testar-conta:{eu.pk}", 10, 3600):
        return _aviso(request, "Muitas tentativas. Tente de novo em uma hora.", True)
    problema = contas.testar(conta, senha_digitada=senha or None) if senha or not conta._state.adding else ""
    if problema:
        return _aviso(request, f"Não salvamos: {problema}", True)
    conta.erro, conta.testada_em = "", timezone.now()
    conta.save()
    if senha:
        cofre.guardar(empresa, conta.chave_cofre, {"senha": senha}, conta=email, usuario=eu)
    auditar(request, acao="integracoes.conta_email", entidade="Caixa de e-mail", entidade_id=conta.id, descricao=f"Caixa {email} ligada ({provedor})")
    _aviso(request, f"Caixa {email} ligada e testada. Suas cadências e respostas em Conversas passam a sair por ela.")


def _testar_email(request, empresa, eu):
    conta = ContaEmail.objects.filter(empresa=empresa, usuario=eu).first()
    if conta is None:
        return _aviso(request, "Nenhuma caixa ligada.", True)
    if not permitir(f"testar-conta:{eu.pk}", 10, 3600):
        return _aviso(request, "Muitas tentativas. Tente de novo em uma hora.", True)
    problema = contas.testar(conta)
    contas.registrar_teste(conta, problema)
    _aviso(request, problema or "Conexão funcionando: envio e leitura OK.", bool(problema))


def _remover_email(request, empresa, eu):
    conta = ContaEmail.objects.filter(empresa=empresa, usuario=eu).first()
    if conta:
        cofre.apagar(empresa, conta.chave_cofre)
        auditar(request, acao="integracoes.conta_email", entidade="Caixa de e-mail", entidade_id=conta.id, descricao=f"Caixa {conta.email} desligada")
        conta.delete()
    _aviso(request, "Caixa desligada. Seus e-mails voltam a sair pelo envio da empresa.")


# ---- Link público do calendário (lido pelo Google/Outlook/Apple) ----------------------------------

def _empresa_liberada(empresa_id) -> bool:
    from nucleo.plataforma import q_bloqueadas

    return Empresa.objects.filter(pk=empresa_id, ativo=True).exclude(q_bloqueadas()).exists()


@require_GET
def feed(request, token):
    if not permitir(f"cal-feed:{ip_cliente(request)}", 120, 3600):
        return HttpResponse("Muitas requisições.", status=429, content_type="text/plain")
    cal = Calendario.objects.select_related("empresa", "usuario").filter(token=token, usuario__ativo=True).first()
    if cal is None or not _empresa_liberada(cal.empresa_id):
        raise Http404
    r = HttpResponse(cal_mod.feed(cal, _base(request)), content_type="text/calendar; charset=utf-8")
    r["Content-Disposition"] = 'inline; filename="crm.ics"'
    r["Cache-Control"] = "private, max-age=300"
    return r
