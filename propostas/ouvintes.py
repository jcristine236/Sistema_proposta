"""O que o módulo Propostas fornece aos outros módulos e como reage aos eventos deles."""

from nucleo.eventos import fornecer
from propostas.models import Produto


@fornecer("catalogo.produtos", modulo="propostas")
def produtos(empresa):
    return [{"id": p.id, "nome": p.nome, "preco": float(p.preco), "recorrencia": p.recorrencia, "categoria": p.categoria}
            for p in Produto.objects.filter(empresa=empresa, ativo=True).order_by("categoria", "ordem", "nome")]


@fornecer("propostas.ligado", modulo="propostas")
def ligado(empresa):
    return True


@fornecer("propostas.sinais", modulo="propostas")
def sinais(empresa, usuario):
    """Para o Meu dia: propostas do usuário abertas ou comentadas nas últimas 48 horas."""
    from datetime import timedelta

    from django.utils import timezone

    from propostas.models import Evento

    desde = timezone.now() - timedelta(hours=48)
    rotulos = {"ABERTA": "abriu a proposta", "REABERTA": "voltou à proposta", "COMENTARIO": "comentou",
               "ACEITA": "aceitou a proposta", "RECUSADA": "recusou a proposta"}
    eventos = (Evento.objects.filter(proposta__empresa=empresa, proposta__autor=usuario, criado_em__gte=desde,
                                     tipo__in=list(rotulos)).select_related("proposta").order_by("-criado_em")[:15])
    return [{"quando": e.criado_em, "texto": f"{e.proposta.cliente_nome} {rotulos[e.tipo]}",
             "codigo": e.proposta.codigo, "link": f"/admin/propostas/{e.proposta.id}", "tipo": e.tipo} for e in eventos]
