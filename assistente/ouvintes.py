"""O que o assistente fornece às outras telas: o painel da conversa (Caixa de entrada) e os toques do dia
(Meu dia)."""

from datetime import datetime, time, timedelta

from django.utils import timezone

from nucleo.eventos import fornecer


@fornecer("assistente.painel", modulo="assistente")
def painel(empresa, conversa, usuario):
    """Sugestão pendente da conversa (se houver) e se dá para pedir uma nova."""
    from assistente import servicos
    from assistente.models import Situacao, Sugestao
    from nucleo.permissoes import pode

    if not pode(usuario, "assistente", "ver"):
        return None
    s = Sugestao.objects.filter(empresa=empresa, conversa=conversa, situacao=Situacao.PENDENTE) \
        .order_by("-criado_em").first()
    if s is not None and conversa.ultima_em and s.base_em and conversa.ultima_em > s.base_em:
        s.situacao = Situacao.VENCIDA
        s.save(update_fields=["situacao", "atualizado_em"])
        s = None
    servicos.preparar([s])
    return {"sugestao": s, "pode_usar": pode(usuario, "assistente", "usar"),
            "indisponivel": servicos.disponivel(empresa),
            "tipo": "resposta" if conversa.ultima_direcao == "entrada" else "retomada",
            "nomes_canal": servicos.NOMES_CANAL}


@fornecer("assistente.toques", modulo="assistente")
def toques(empresa, usuario):
    """Para o Meu dia: sugestões pendentes do vendedor com horário até o fim de hoje."""
    from assistente.models import Situacao, Sugestao
    from nucleo.permissoes import pode

    if not pode(usuario, "assistente", "ver"):
        return []
    fim = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time.min))
    return list(Sugestao.objects.filter(empresa=empresa, responsavel=usuario, situacao=Situacao.PENDENTE,
                                        enviar_em__lt=fim).select_related("conversa", "pessoa")
                .order_by("enviar_em")[:10])
