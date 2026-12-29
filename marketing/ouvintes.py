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


@fornecer("marketing.cadencias", modulo="marketing")
def cadencias_ativas(empresa):
    """Cadências ativas, para outros módulos oferecerem a inscrição (ex.: Leads)."""
    from marketing.models import Cadencia

    return [{"id": c.id, "nome": c.nome} for c in Cadencia.objects.filter(empresa=empresa, ativa=True).order_by("nome")]


@fornecer("marketing.cadencias_publico", modulo="marketing")
def cadencias_publico(empresa):
    from marketing.cadencias import PUBLICOS
    from marketing.models import Cadencia

    return [{"id": c.id, "nome": c.nome, "ativa": c.ativa, "publico": PUBLICOS.get(c.publico, c.publico),
             "link": f"/admin/marketing/cadencias/{c.id}"} for c in Cadencia.objects.filter(empresa=empresa).order_by("nome")]


@fornecer("marketing.inscrever", modulo="marketing")
def inscrever_em_cadencia(empresa, cadencia_id, contato=None, pessoa=None, responsavel=None):
    """Inscreve na cadência. Devolve (ok, problema)."""
    from marketing.cadencias import inscrever
    from marketing.models import Cadencia

    c = Cadencia.objects.filter(empresa=empresa, id=cadencia_id).first()
    if c is None:
        return False, "Cadência não encontrada."
    i, problema = inscrever(c, contato=contato, pessoa=pessoa, responsavel=responsavel)
    return bool(i), problema
