"""Reações do Marketing a eventos de outros módulos e dados que ele fornece."""

from marketing.cadencias import sair_por_evento
from marketing.models import Inscricao
from nucleo.eventos import escutar, fornecer


@fornecer("marketing.registro", modulo="marketing")
def registro(empresa, registro_id):
    """Tarefas criadas por cadências apontam para a inscrição (Meu dia mostra o link)."""
    i = Inscricao.objects.filter(id=registro_id, empresa=empresa).select_related("cadencia").first()
    if i is None:
        return {}
    return {"titulo": f"Cadência: {i.cadencia.nome}", "contato_id": i.contato_id, "pessoa_id": i.pessoa_id,
            "link": f"/admin/marketing/cadencias/{i.cadencia_id}"}


@escutar("propostas.aceita", modulo="marketing")
def proposta_aceita(empresa, contato_id=None, **_):
    sair_por_evento(empresa, "proposta_aceita", contato_id=contato_id)


@escutar("comercial.ganho", modulo="marketing")
def negocio_ganho(empresa, contato_id=None, pessoa_id=None, **_):
    sair_por_evento(empresa, "negocio_ganho", contato_id=contato_id, pessoa_id=pessoa_id)


@escutar("comercial.perdido", modulo="marketing")
def negocio_perdido(empresa, contato_id=None, pessoa_id=None, **_):
    sair_por_evento(empresa, "negocio_perdido", contato_id=contato_id, pessoa_id=pessoa_id)
