"""Reações de Conversas a eventos de outros módulos e dados que fornece a eles."""

from conversas import correio
from conversas.models import Conversa
from nucleo.eventos import escutar, fornecer
from nucleo.permissoes import escopo_de


@escutar("email.recebido", modulo="conversas")
def email_recebido(empresa, mensagem, envio_id=None, **_):
    correio.registrar_recebida(empresa, mensagem, envio_id)


def visiveis(empresa, usuario):
    """Conversas que o usuário vê: as dele, da equipe ou todas, conforme a permissão."""
    from nucleo.auth import colegas_de_equipe

    qs = Conversa.objects.filter(empresa=empresa)
    escopo = escopo_de(usuario, "conversas")
    if escopo == "equipe":
        return qs.filter(responsavel_id__in=colegas_de_equipe(usuario, empresa))
    if escopo != "todos":
        return qs.filter(responsavel=usuario)
    return qs


@fornecer("conversas.ligado", modulo="conversas")
def ligado(empresa):
    return True


@fornecer("conversas.do_contato", modulo="conversas")
def do_contato(empresa, usuario, contato_id=None, pessoa_id=None, limite=8):
    """Últimas conversas de e-mail com o contato (empresa e as pessoas dela) ou com a pessoa."""
    qs = visiveis(empresa, usuario)
    if pessoa_id:
        qs = qs.filter(pessoa_id=pessoa_id)
    elif contato_id:
        from django.db.models import Q

        qs = qs.filter(Q(contato_id=contato_id) | Q(pessoa__organizacao_id=contato_id))
    else:
        return []
    return [{"id": c.id, "assunto": c.assunto or "(sem assunto)", "previa": c.previa, "ultima_em": c.ultima_em,
             "nao_lida": c.nao_lida, "entrada": c.ultima_direcao == "entrada", "link": correio.link(c)}
            for c in qs.order_by("-ultima_em")[:limite]]
