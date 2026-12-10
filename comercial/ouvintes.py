"""Reações do Comercial a eventos da plataforma e o que ele fornece aos outros módulos."""

from comercial.models import Negocio
from nucleo.eventos import escutar, fornecer


@fornecer("comercial.registro", modulo="comercial")
def registro(empresa, registro_id):
    """Dados de um negócio para a Agenda (tarefas/compromissos ligados a ele)."""
    n = Negocio.objects.filter(id=registro_id, empresa=empresa, excluido_em__isnull=True).first()
    if n is None:
        return {}
    return {"titulo": n.titulo, "contato_id": n.contato_id, "pessoa_id": n.pessoa_id,
            "link": f"/admin/comercial/negocios/{n.id}"}


@escutar("agenda.atividade", modulo="comercial")
def atividade_no_negocio(empresa, modulo, registro_id, **_):
    if modulo == "comercial":
        from comercial.servicos import tocar

        tocar(registro_id)


@escutar("contatos.mesclado", modulo="comercial")
def contato_mesclado(empresa, tipo, principal_id, mesclados, **_):
    campo = "pessoa_id" if tipo == "pessoa" else "contato_id"
    Negocio.objects.filter(empresa=empresa, **{f"{campo}__in": mesclados}).update(**{campo: principal_id})


@fornecer("comercial.alertas", modulo="comercial")
def alertas(empresa, usuario):
    """Para o Meu dia: negócios do usuário esfriando e sem próxima ação."""
    from comercial.models import Status
    from comercial.servicos import com_sinais, q_esfriando

    meus = Negocio.objects.filter(empresa=empresa, responsavel=usuario, status=Status.ABERTO, excluido_em__isnull=True)
    esfriando = list(meus.filter(q_esfriando()).select_related("etapa", "contato")[:10])
    sem_acao = list(com_sinais(meus).filter(tem_proxima=False, atrasada=False).select_related("etapa", "contato")
                    .order_by("ultima_atividade_em")[:10])
    return {"esfriando": esfriando, "sem_acao": sem_acao}
