"""Clientes da plataforma (SaaS): planos, limites e quem é staff.

Limites (0 = sem limite) valem por cliente, somando todas as empresas dele:
- empresas ativas;
- usuários ativos com acesso a alguma empresa do cliente (superadmin e "todas as empresas" não contam);
- módulos contratáveis que as empresas podem ter ligados.
Cliente suspenso (ou com o teste vencido) fica sem acesso às empresas dele. Só o staff mexe nisso: o cliente vê o
uso e pede ampliação.
"""

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

AVISO_LIMITE = "Fale com a nossa equipe para ampliar o plano (Configurações → Plano e uso)."


def eh_staff(usuario) -> bool:
    """Criadores da plataforma: superadmin e, se STAFF_EMAILS estiver definido, só esses e-mails."""
    if usuario is None or not usuario.super_admin:
        return False
    lista = getattr(settings, "STAFF_EMAILS", None) or []
    return not lista or usuario.email.lower() in lista


def limites(cliente) -> dict:
    """{"empresas": int, "usuarios": int, "modulos": set | None} (0 / None = sem limite)."""
    p = cliente.plano
    mods = cliente.modulos if cliente.modulos is not None else (p.modulos if p else None)
    return {
        "empresas": cliente.max_empresas if cliente.max_empresas is not None else (p.max_empresas if p else 0),
        "usuarios": cliente.max_usuarios if cliente.max_usuarios is not None else (p.max_usuarios if p else 0),
        "modulos": set(mods) if mods is not None else None,
    }


def situacao(cliente) -> str:
    """ativo, teste, vencido ou suspenso."""
    if cliente.situacao == "suspenso":
        return "suspenso"
    if cliente.situacao == "teste":
        return "vencido" if cliente.teste_ate and cliente.teste_ate < timezone.localdate() else "teste"
    return "ativo"


def q_bloqueadas() -> Q:
    """Empresas sem acesso: cliente suspenso ou com teste vencido."""
    return Q(cliente__situacao="suspenso") | Q(cliente__situacao="teste", cliente__teste_ate__lt=timezone.localdate())


def usuarios_do_cliente(cliente):
    from nucleo.models import Usuario

    return Usuario.objects.filter(ativo=True, super_admin=False, todas_empresas=False,
                                  membros__empresa__cliente=cliente).distinct()


def uso(cliente) -> dict:
    lim = limites(cliente)
    empresas = cliente.empresas.filter(ativo=True).count()
    usuarios = usuarios_do_cliente(cliente).count()
    return {"empresas": empresas, "usuarios": usuarios, "lim": lim,
            "empresas_pct": _pct(empresas, lim["empresas"]), "usuarios_pct": _pct(usuarios, lim["usuarios"])}


def _pct(n, limite):
    return min(100, round(n * 100 / limite)) if limite else 0


def problema_usuario(usuario_id, empresa_ids, ativo: bool) -> str:
    """Motivo para não salvar o usuário com estas empresas ("" = pode). Só conta quem passa a ocupar uma vaga."""
    from nucleo.models import ClientePlataforma

    if not ativo:
        return ""
    for c in ClientePlataforma.objects.filter(empresas__id__in=list(empresa_ids)).distinct().select_related("plano"):
        lim = limites(c)["usuarios"]
        if not lim:
            continue
        atuais = usuarios_do_cliente(c)
        if usuario_id and atuais.filter(id=usuario_id).exists():
            continue  # já ocupa a vaga
        if atuais.count() >= lim:
            return f"O plano de {c.nome} permite {lim} usuário(s) e já estão todos em uso. {AVISO_LIMITE}"
    return ""


def problema_empresa(cliente, empresa=None) -> str:
    """Motivo para não ter mais uma empresa ativa neste cliente ("" = pode)."""
    if cliente is None:
        return ""
    lim = limites(cliente)["empresas"]
    if not lim:
        return ""
    ativas = cliente.empresas.filter(ativo=True)
    if empresa is not None:
        ativas = ativas.exclude(pk=empresa.pk)
    if ativas.count() >= lim:
        return f"O plano de {cliente.nome} permite {lim} empresa(s). {AVISO_LIMITE}"
    return ""


def modulos_permitidos(empresa) -> set | None:
    if empresa is None or not empresa.cliente_id:
        return None
    return limites(empresa.cliente)["modulos"]


def ajustar_modulos(cliente) -> int:
    """Tira das empresas do cliente os módulos que o plano não inclui. Devolve quantas mudaram."""
    permitidos = limites(cliente)["modulos"]
    if permitidos is None:
        return 0
    mudou = 0
    for e in cliente.empresas.all():
        novos = [m for m in (e.modulos or []) if m in permitidos]
        if novos != list(e.modulos or []):
            e.modulos = novos
            e.save(update_fields=["modulos", "atualizado_em"])
            mudou += 1
    return mudou
