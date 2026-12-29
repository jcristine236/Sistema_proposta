"""Tarefas e compromissos: criar, concluir (com "qual a próxima ação?"), reabrir, cancelar.

As telas que mostram tarefas (ficha do contato, negócio, Meu dia) postam aqui com `voltar`.
Um registro de outro módulo é validado pelo fornecedor `<modulo>.registro` (nucleo.eventos.consultar).
"""

import re
from datetime import datetime, time, timedelta

from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from agenda.models import Compromisso, Tarefa, TipoCompromisso, TipoTarefa
from agenda.tarefas import depois_de_mudar
from contatos.models import Contato, Pessoa
from contatos.servicos import registrar_atividade
from nucleo.auth import exige_sessao, pode_agir
from nucleo.eventos import consultar, publicar
from nucleo.models import Usuario
from painel.views.cadastros import txt

_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _voltar(request, padrao="/admin/meu-dia") -> str:
    v = request.POST.get("voltar") or request.GET.get("voltar") or ""
    return v if v.startswith("/admin/") and "//" not in v and "\\" not in v else padrao


def _com_aviso(url: str, texto: str) -> str:
    from urllib.parse import quote

    base, _, ancora = url.partition("#")
    return f"{base}{'&' if '?' in base else '?'}aviso={quote(texto)}" + (f"#{ancora}" if ancora else "")


def _vinculo(request) -> dict | None:
    """Contato, pessoa e registro de módulo vindos do POST, conferidos contra a empresa ativa."""
    f, empresa = request.POST, request.empresa
    v = {"contato": None, "pessoa": None, "modulo": None, "registro_id": None}
    modulo, rid = txt(f, "modulo", 30), txt(f, "registro_id", 40)
    if modulo and rid:
        reg = consultar(f"{modulo}.registro", empresa, padrao={}, registro_id=rid) if _ID.match(rid) else {}
        if not reg:
            return None
        v.update(modulo=modulo, registro_id=rid)
        v["contato"] = Contato.objects.filter(id=reg.get("contato_id"), empresa=empresa).first()
        v["pessoa"] = Pessoa.objects.filter(id=reg.get("pessoa_id"), empresa=empresa).first()
    cid, pid = txt(f, "contato_id", 40), txt(f, "pessoa_id", 40)
    if cid:
        v["contato"] = Contato.objects.filter(id=cid, empresa=empresa).first()
    if pid:
        v["pessoa"] = Pessoa.objects.filter(id=pid, empresa=empresa).first()
        if v["pessoa"] and not v["contato"]:
            v["contato"] = v["pessoa"].organizacao
    return v


def _responsavel(request):
    uid = txt(request.POST, "responsavel", 40)
    if uid and uid != request.usuario.id:
        from django.db.models import Q

        u = Usuario.objects.filter(Q(membros__empresa=request.empresa) | Q(todas_empresas=True), id=uid, ativo=True).first()
        if u:
            return u
    return request.usuario


def _quando(data: str, hora: str):
    """Data (AAAA-MM-DD) + hora (HH:MM) no fuso local. Sem hora = fim do dia (dia_todo)."""
    try:
        d = datetime.strptime(data[:10], "%Y-%m-%d").date()
    except ValueError:
        return None, False
    if hora:
        try:
            t = datetime.strptime(hora[:5], "%H:%M").time()
        except ValueError:
            return None, False
        return timezone.make_aware(datetime.combine(d, t)), False
    return timezone.make_aware(datetime.combine(d, time(23, 59))), True


def _registrar(request, tarefa_ou_comp, titulo: str, texto: str = ""):
    x = tarefa_ou_comp
    registrar_atividade(request.empresa, titulo=titulo, texto=texto, tipo="tarefa", modulo=x.modulo or "agenda",
                        contato_id=x.contato_id, pessoa_id=x.pessoa_id, registro_id=x.registro_id,
                        autor=request.usuario)
    if x.modulo and x.registro_id:
        publicar("agenda.atividade", request.empresa, modulo=x.modulo, registro_id=x.registro_id)


def criar_tarefa_de(request, sufixo: str = ""):
    """Lê `titulo{sufixo}`, `data{sufixo}`, `hora{sufixo}`, `tipo{sufixo}` do POST e cria a tarefa."""
    f = request.POST
    titulo = txt(f, "titulo" + sufixo, 200)
    prazo, dia_todo = _quando(txt(f, "data" + sufixo, 10), txt(f, "hora" + sufixo, 5))
    if not titulo or prazo is None:
        return None, "Informe o que fazer e a data."
    vinculo = _vinculo(request)
    if vinculo is None:
        return None, "Registro não encontrado."
    tipo = txt(f, "tipo" + sufixo, 20)
    t = Tarefa.objects.create(empresa=request.empresa, titulo=titulo, prazo=prazo, dia_todo=dia_todo,
                              tipo=tipo if tipo in TipoTarefa.values else TipoTarefa.OUTRO,
                              notas=(f.get("notas" + sufixo) or "")[:2000], responsavel=_responsavel(request),
                              criado_por=request.usuario, **vinculo)
    if t.modulo and t.registro_id:
        publicar("agenda.atividade", request.empresa, modulo=t.modulo, registro_id=t.registro_id)
    return t, None


@require_POST
@exige_sessao("agenda")
def nova_tarefa(request):
    destino = _voltar(request)
    if not pode_agir(request, "agenda", "criar"):
        return redirect(_com_aviso(destino, "Você não tem permissão para criar tarefas."))
    t, erro = criar_tarefa_de(request)
    return redirect(_com_aviso(destino, erro) if erro else destino)


def _minha(request, model, tid):
    """Tarefa/compromisso da empresa que o usuário pode alterar (dele, ou com escopo para isso)."""
    from nucleo.auth import filtro_escopo

    if not _ID.match(tid or ""):
        raise Http404
    x = model.objects.filter(filtro_escopo(request, "agenda", "responsavel"), id=tid).first()
    if x is None:
        raise Http404
    return x


@require_POST
@exige_sessao("agenda")
def concluir_tarefa(request, tid):
    """Conclui e, se informada, cria a próxima ação (campos com sufixo _prox)."""
    t = _minha(request, Tarefa, tid)
    destino = _voltar(request)
    if not pode_agir(request, "agenda", "editar"):
        return redirect(_com_aviso(destino, "Você não tem permissão para alterar tarefas."))
    if t.concluida_em is None:
        t.concluida_em = timezone.now()
        t.resultado = txt(request.POST, "resultado", 300)
        t.save(update_fields=["concluida_em", "resultado"])
        _registrar(request, t, f"Tarefa concluída: {t.titulo}", t.resultado)
    if txt(request.POST, "titulo_prox", 200):
        prox, erro = criar_tarefa_de(request, "_prox")
        if erro:
            return redirect(_com_aviso(destino, erro))
    elif request.POST.get("sem_proxima") == "1":
        _registrar(request, t, "Sem próxima ação definida", "")
    return redirect(destino)


@require_POST
@exige_sessao("agenda", "editar")
def reabrir_tarefa(request, tid):
    t = _minha(request, Tarefa, tid)
    t.concluida_em = None
    t.save(update_fields=["concluida_em"])
    return redirect(_voltar(request))


@require_POST
@exige_sessao("agenda", "editar")
def adiar_tarefa(request, tid):
    """Empurra a tarefa para amanhã (mesmo horário) ou para a data informada."""
    t = _minha(request, Tarefa, tid)
    data = txt(request.POST, "data", 10)
    if data:
        novo, dia_todo = _quando(data, txt(request.POST, "hora", 5))
        if novo:
            t.prazo, t.dia_todo = novo, dia_todo
    else:
        amanha = timezone.localdate() + timedelta(days=1)
        hora = timezone.localtime(t.prazo).time()
        t.prazo = timezone.make_aware(datetime.combine(amanha, hora))
    t.save(update_fields=["prazo", "dia_todo"])
    return redirect(_voltar(request))


@require_POST
@exige_sessao("agenda", "excluir")
def excluir_tarefa(request, tid):
    _minha(request, Tarefa, tid).delete()
    return redirect(_voltar(request))


@require_POST
@exige_sessao("agenda")
def novo_compromisso(request):
    f = request.POST
    destino = _voltar(request)
    if not pode_agir(request, "agenda", "criar"):
        return redirect(_com_aviso(destino, "Você não tem permissão para agendar."))
    titulo = txt(f, "titulo", 200)
    inicio, _ = _quando(txt(f, "data", 10), txt(f, "hora", 5) or "09:00")
    if not titulo or inicio is None:
        return redirect(_com_aviso(destino, "Informe o assunto, a data e a hora."))
    vinculo = _vinculo(request)
    if vinculo is None:
        return redirect(_com_aviso(destino, "Registro não encontrado."))
    try:
        duracao = max(5, min(24 * 60, int(txt(f, "duracao", 5) or 60)))
    except ValueError:
        duracao = 60
    tipo = txt(f, "tipo", 20)
    link = txt(f, "link", 300)
    if link and not re.match(r"^https?://", link, re.I):
        link = "https://" + link
    c = Compromisso.objects.create(empresa=request.empresa, titulo=titulo, inicio=inicio, duracao_min=duracao,
                                   tipo=tipo if tipo in TipoCompromisso.values else TipoCompromisso.REUNIAO,
                                   local=txt(f, "local", 200), link=link, notas=(f.get("notas") or "")[:2000],
                                   responsavel=_responsavel(request), criado_por=request.usuario, **vinculo)
    _registrar(request, c, f"Compromisso agendado: {c.titulo}",
               timezone.localtime(c.inicio).strftime("%d/%m/%Y %H:%M"))
    depois_de_mudar(c)
    return redirect(destino)


@require_POST
@exige_sessao("agenda", "editar")
def cancelar_compromisso(request, cid):
    c = _minha(request, Compromisso, cid)
    c.cancelado = True
    c.save(update_fields=["cancelado"])
    depois_de_mudar(c)
    return redirect(_voltar(request))
