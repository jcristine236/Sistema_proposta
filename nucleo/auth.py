"""Usuário logado, empresa ativa e checagem de permissões (src/lib/auth.ts e sessao.ts).

A sessão é a do Django (cookie pp_sessao, 12h) e guarda o id do usuário e a
`versao_sessao` do momento do login. Sair, trocar a senha ou desativar o usuário
incrementa a versão no banco, o que derruba todas as sessões abertas.
"""

from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect

from nucleo.models import Empresa, Usuario
from nucleo.modulos import permissao_ligada
from nucleo.permissoes import escopo_de, pode

COOKIE_EMPRESA = "pp_empresa"
SEM_PERMISSAO = "Você não tem permissão para esta ação."


class SessaoMiddleware:
    """Define request.usuario (ou None) a partir da sessão, conferindo a versão."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.usuario = None
        request.sessao_invalida = False
        uid = request.session.get("uid")
        if uid:
            u = Usuario.objects.filter(pk=uid).first()
            if u and u.ativo and u.versao_sessao == request.session.get("v"):
                request.usuario = u
            else:
                request.sessao_invalida = True
        return self.get_response(request)


def entrar(request, usuario: Usuario) -> None:
    request.session.cycle_key()
    request.session["uid"] = usuario.pk
    request.session["v"] = usuario.versao_sessao
    request.usuario = usuario


def opcoes_cookie() -> dict:
    return {
        "max_age": settings.SESSION_COOKIE_AGE,
        "httponly": True,
        "samesite": "Lax",
        "secure": not settings.MODO_HTTP,
        "path": "/",
    }


def empresas_do_usuario(usuario: Usuario) -> list[Empresa]:
    from nucleo.plataforma import q_bloqueadas

    if usuario.super_admin:
        return list(Empresa.objects.filter(ativo=True).order_by("nome"))
    base = Empresa.objects.filter(ativo=True).exclude(q_bloqueadas())
    if usuario.todas_empresas:
        return list(base.order_by("nome"))
    return list(base.filter(membros__usuario=usuario).distinct().order_by("nome"))


def _carregar(request):
    """Preenche request.empresas/request.empresa. Devolve um redirect se não der."""
    if request.usuario is None:
        if request.sessao_invalida:
            return redirect("/login")
        return redirect(f"/login?voltar={quote(request.get_full_path(), safe='/?=&')}")
    empresas = empresas_do_usuario(request.usuario)
    if not empresas:
        return redirect("/login?erro=sem-empresa")
    slug = request.COOKIES.get(COOKIE_EMPRESA)
    request.empresas = empresas
    request.empresa = next((e for e in empresas if e.slug == slug), empresas[0])
    carregar_grupos(request.usuario, request.empresa)
    return None


def carregar_grupos(usuario, empresa) -> None:
    """Soma, só para esta requisição, as permissões dos grupos do usuário na empresa ativa."""
    from nucleo.models import Equipe
    from nucleo.permissoes import combinar, ler_permissoes

    if usuario.super_admin:
        return
    grupos = [g for g in Equipe.objects.filter(empresa=empresa, membros=usuario).values_list("permissoes", flat=True) if g]
    usuario._permissoes_grupos = combinar(*[ler_permissoes(g) for g in grupos]) if grupos else None


def empresa_atual(request) -> Empresa:
    return request.empresa


def pode_na_empresa(usuario, empresa, modulo: str, acao: str) -> bool:
    """Permissão do usuário E módulo ligado na empresa (módulo desligado vale para todos)."""
    return permissao_ligada(empresa, modulo) and pode(usuario, modulo, acao)


def exige_sessao(modulo: str | None = None, acao: str = "ver", permitir_troca_senha: bool = False):
    """Para páginas do painel: exige login e, opcionalmente, uma permissão."""

    def decorador(view):
        @wraps(view)
        def envolvida(request, *args, **kwargs):
            r = _carregar(request)
            if r is not None:
                return r
            u = request.usuario
            if u.trocar_senha and not permitir_troca_senha:
                return redirect("/admin/conta?trocar=1")
            if modulo and not pode_na_empresa(u, request.empresa, modulo, acao):
                return redirect("/admin/sem-permissao")
            return view(request, *args, **kwargs)

        return envolvida

    return decorador


def exige_acao(modulo: str, acao: str):
    """Para endpoints JSON do painel: 403 {"erro": ...} em vez de redirecionar."""

    def decorador(view):
        @wraps(view)
        def envolvida(request, *args, **kwargs):
            if request.usuario is None or _carregar(request) is not None:
                return JsonResponse({"erro": SEM_PERMISSAO}, status=403)
            u = request.usuario
            if u.trocar_senha or not pode_na_empresa(u, request.empresa, modulo, acao):
                return JsonResponse({"erro": SEM_PERMISSAO}, status=403)
            return view(request, *args, **kwargs)

        return envolvida

    return decorador


def pode_agir(request, modulo: str, acao: str) -> bool:
    """Checagem para POST de formulário (que já passou por exige_sessao)."""
    u = request.usuario
    return (u is not None and not u.trocar_senha
            and pode_na_empresa(u, getattr(request, "empresa", None), modulo, acao))


def colegas_de_equipe(usuario, empresa) -> list:
    """IDs de quem está em alguma equipe do usuário nesta empresa (inclui ele mesmo)."""
    from nucleo.models import Equipe

    ids = set(Equipe.membros.through.objects.filter(
        equipe__empresa=empresa, equipe__membros=usuario).values_list("usuario_id", flat=True))
    ids.add(usuario.pk)
    return list(ids)


def filtro_escopo(request, chave: str, campo: str = "autor") -> Q:
    """Q dos registros que o usuário vê no módulo `chave`, já limitado à empresa ativa.

    `campo` é o FK de usuário dono do registro (autor, responsavel...).
    """
    q = Q(empresa=request.empresa)
    escopo = escopo_de(request.usuario, chave)
    if escopo == "equipe":
        q &= Q(**{f"{campo}_id__in": colegas_de_equipe(request.usuario, request.empresa)})
    elif escopo != "todos":
        q &= Q(**{campo: request.usuario})
    return q


def filtro_propostas(request) -> Q:
    """Próprias, da equipe ou de todos, conforme a permissão do usuário."""
    return filtro_escopo(request, "propostas")
