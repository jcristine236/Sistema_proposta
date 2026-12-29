"""Painel de staff (só os criadores da plataforma): clientes, planos, limites, suspensão e pedidos de ampliação.

E a página "Plano e uso" que o cliente vê (sem poder mudar nada: ele só pede ampliação à equipe).
"""

from decimal import Decimal, InvalidOperation
from functools import wraps

from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from nucleo.limite import permitir
from nucleo.models import ClientePlataforma, Empresa, PedidoPlano, Plano
from nucleo.modulos import contrataveis
from nucleo import plataforma as pf


def so_staff(view):
    @exige_sessao()
    @wraps(view)
    def envolvida(request, *args, **kwargs):
        if not pf.eh_staff(request.usuario):
            raise Http404  # nem confirma que a área existe
        return view(request, *args, **kwargs)

    return envolvida


def _aviso(request, texto):
    request.session["staff_aviso"] = texto


def _int(valor, vazio=None):
    valor = (valor or "").strip()
    if valor == "":
        return vazio
    try:
        return max(0, min(int(valor), 100000))
    except ValueError:
        return vazio


def _modulos(post, campo="modulos") -> list[str]:
    validos = {m.chave for m in contrataveis()}
    return [m for m in post.getlist(campo) if m in validos]


def _linha(c) -> dict:
    u = pf.uso(c)
    return {"c": c, "uso": u, "situacao": pf.situacao(c), "pedidos": c.pendentes}


@so_staff
def inicio(request):
    clientes = list(ClientePlataforma.objects.select_related("plano")
                    .annotate(pendentes=Count("pedidos", filter=Q(pedidos__atendido_em__isnull=True))))
    linhas = [_linha(c) for c in clientes]
    sit = [x["situacao"] for x in linhas]
    pedidos = list(PedidoPlano.objects.filter(atendido_em__isnull=True).select_related("cliente", "usuario", "empresa")[:30])
    return render(request, "painel/staff/inicio.html", {
        "linhas": linhas, "pedidos": pedidos, "aviso": request.session.pop("staff_aviso", ""),
        "kpis": [("Clientes ativos", sit.count("ativo")), ("Em teste", sit.count("teste")),
                 ("Teste vencido", sit.count("vencido")), ("Suspensos", sit.count("suspenso")),
                 ("Empresas", Empresa.objects.filter(ativo=True).count()),
                 ("Sem cliente (da casa)", Empresa.objects.filter(cliente__isnull=True).count())],
    })


@so_staff
def cliente(request, cid):
    c = ClientePlataforma(situacao="teste") if cid == "novo" else (
        ClientePlataforma.objects.select_related("plano").filter(id=cid).first())
    if c is None:
        raise Http404
    erro = ""
    if request.method == "POST":
        P = request.POST
        c.nome = " ".join((P.get("nome") or "").split())[:160]
        c.documento = "".join(ch for ch in (P.get("documento") or "") if ch.isdigit())[:20]
        c.email_contato = (P.get("email_contato") or "").strip().lower()[:160]
        c.plano = Plano.objects.filter(id=P.get("plano")).first()
        c.max_empresas, c.max_usuarios = _int(P.get("max_empresas")), _int(P.get("max_usuarios"))
        c.modulos = _modulos(P) if P.get("modulos_proprios") else None
        c.situacao = P.get("situacao") if P.get("situacao") in ClientePlataforma.Situacao.values else "ativo"
        try:
            c.teste_ate = timezone.datetime.strptime(P.get("teste_ate"), "%Y-%m-%d").date() if P.get("teste_ate") else None
        except ValueError:
            c.teste_ate = None
        c.observacoes = (P.get("observacoes") or "").strip()[:4000]
        if not c.nome:
            erro = "Informe o nome do cliente."
        else:
            novo = c._state.adding
            c.save()
            ajustadas = pf.ajustar_modulos(c)
            auditar(request, usuario=request.usuario, acao="CRIAR" if novo else "EDITAR", entidade="Cliente da plataforma",
                    entidade_id=c.id, descricao=f"{c.nome}: plano {c.plano or '—'}, situação {c.situacao}")
            _aviso(request, f"Cliente “{c.nome}” salvo." + (f" Módulos ajustados em {ajustadas} empresa(s)." if ajustadas else ""))
            return redirect(f"/admin/staff/clientes/{c.id}")
    salvo = not c._state.adding
    lim = pf.limites(c) if salvo else None
    mods = c.modulos if c.modulos is not None else (c.plano.modulos if c.plano else [])
    return render(request, "painel/staff/cliente.html", {
        "c": c, "novo": not salvo, "erro": erro, "planos": Plano.objects.all(),
        "situacoes": ClientePlataforma.Situacao.choices, "uso": pf.uso(c) if salvo else None, "lim": lim,
        "modulos": [{"chave": m.chave, "nome": m.nome, "marcado": m.chave in (mods or [])} for m in contrataveis()],
        "empresas": list(c.empresas.all()) if salvo else [],
        "livres": list(Empresa.objects.filter(cliente__isnull=True)) if salvo else [],
        "pedidos": list(c.pedidos.select_related("usuario")[:20]) if salvo else [],
        "aviso": request.session.pop("staff_aviso", ""), "situacao": pf.situacao(c) if salvo else "",
    })


@so_staff
@require_POST
def vincular(request, cid):
    c = ClientePlataforma.objects.select_related("plano").filter(id=cid).first()
    e = Empresa.objects.filter(id=request.POST.get("empresa")).first()
    if c is None or e is None:
        raise Http404
    if request.POST.get("tirar"):
        if e.cliente_id == c.id:
            e.cliente = None
            e.save(update_fields=["cliente", "atualizado_em"])
            _aviso(request, f"{e.nome} saiu de {c.nome} (fica como empresa da casa, sem limites).")
    elif e.cliente_id is None:
        problema = pf.problema_empresa(c) if e.ativo else ""
        if problema:
            _aviso(request, problema.replace(pf.AVISO_LIMITE, "Aumente o limite acima para vincular."))
        else:
            e.cliente = c
            e.save(update_fields=["cliente", "atualizado_em"])
            pf.ajustar_modulos(c)
            _aviso(request, f"{e.nome} agora é de {c.nome}.")
    auditar(request, usuario=request.usuario, empresa_id=e.id, acao="EDITAR", entidade="Cliente da plataforma",
            entidade_id=c.id, descricao=f"vínculo da empresa {e.nome}")
    return redirect(f"/admin/staff/clientes/{c.id}")


@so_staff
def planos(request):
    editar = Plano.objects.filter(id=request.GET.get("editar") or request.POST.get("id")).first()
    erro = ""
    if request.method == "POST":
        p = editar or Plano()
        P = request.POST
        p.nome = " ".join((P.get("nome") or "").split())[:80]
        p.descricao = (P.get("descricao") or "").strip()[:250]
        p.max_empresas, p.max_usuarios = _int(P.get("max_empresas"), 0), _int(P.get("max_usuarios"), 0)
        p.modulos = _modulos(P)
        try:
            p.preco_mensal = Decimal((P.get("preco_mensal") or "0").replace(".", "").replace(",", ".")) \
                if "," in (P.get("preco_mensal") or "") else Decimal(P.get("preco_mensal") or "0")
        except InvalidOperation:
            p.preco_mensal = Decimal("0")
        p.ativo = bool(P.get("ativo"))
        p.ordem = _int(P.get("ordem"), 0)
        if not p.nome:
            erro = "Informe o nome do plano."
        elif Plano.objects.filter(nome__iexact=p.nome).exclude(pk=p.pk).exists():
            erro = "Já existe um plano com esse nome."
        else:
            p.save()
            for c in p.clientes.all():
                pf.ajustar_modulos(c)
            auditar(request, usuario=request.usuario, acao="EDITAR", entidade="Plano", entidade_id=p.id,
                    descricao=f"{p.nome}: {p.max_empresas} empresa(s), {p.max_usuarios} usuário(s)")
            _aviso(request, f"Plano “{p.nome}” salvo.")
            return redirect("/admin/staff/planos")
        editar = p
    lista = list(Plano.objects.annotate(n=Count("clientes")))
    mods_atuais = set(editar.modulos) if editar else {m.chave for m in contrataveis()}
    return render(request, "painel/staff/planos.html", {
        "planos": lista, "p": editar, "p_salvo": bool(editar) and not editar._state.adding, "erro": erro, "aviso": request.session.pop("staff_aviso", ""),
        "modulos": [{"chave": m.chave, "nome": m.nome, "marcado": m.chave in mods_atuais} for m in contrataveis()],
        "nomes": {m.chave: m.nome for m in contrataveis()},
    })


@so_staff
@require_POST
def atender(request, pid):
    p = PedidoPlano.objects.filter(id=pid).first()
    if p is None:
        raise Http404
    p.atendido_em = timezone.now()
    p.save(update_fields=["atendido_em"])
    _aviso(request, "Pedido marcado como atendido.")
    return redirect(request.POST.get("voltar") if (request.POST.get("voltar") or "").startswith("/admin/staff") else "/admin/staff")


# ---- O que o cliente vê ----------------------------------------------------------------------

@exige_sessao("usuarios")
def plano_e_uso(request):
    e = Empresa.objects.select_related("cliente__plano").get(pk=request.empresa.pk)
    c = e.cliente
    if request.method == "POST" and c is not None:
        texto = " ".join((request.POST.get("texto") or "").split())[:500]
        if texto and permitir(f"pedido-plano:{c.id}", 5, 3600):
            PedidoPlano.objects.create(cliente=c, empresa=e, usuario=request.usuario, texto=texto)
            auditar(request, usuario=request.usuario, empresa_id=e.id, acao="CRIAR", entidade="Pedido de plano",
                    descricao=texto[:200])
            request.session["plano_ok"] = "Pedido enviado. Nossa equipe vai falar com você."
        return redirect("/admin/plano")
    nomes = {m.chave: m.nome for m in contrataveis()}
    lim = pf.limites(c) if c else None
    return render(request, "painel/plano.html", {
        "c": c, "uso": pf.uso(c) if c else None, "situacao": pf.situacao(c) if c else "",
        "modulos": [nomes[m] for m in nomes if lim is None or lim["modulos"] is None or m in lim["modulos"]],
        "ok": request.session.pop("plano_ok", ""),
        "pendentes": c.pedidos.filter(atendido_em__isnull=True).count() if c else 0,
    })
