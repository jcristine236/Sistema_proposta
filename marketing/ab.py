"""Teste A/B do assunto das campanhas.

Uma amostra do público (ab_amostra %) é dividida ao meio: metade recebe o assunto A (o do modelo), metade o B.
Depois de `ab_horas`, vence quem teve mais aberturas (ou cliques) e o resto do público recebe o assunto vencedor.
"""

import random
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from marketing.models import Campanha, Envio, EstadoEnvio, StatusCampanha

MINIMO_PUBLICO = 20  # menos que isso não dá para comparar
AMOSTRAS = (10, 20, 30, 40, 50)
CRITERIOS = {"aberturas": "Mais aberturas", "cliques": "Mais cliques"}


def tamanho_amostra(total: int, pct: int) -> int:
    n = max(2, round(total * pct / 100))
    n -= n % 2  # metade para cada lado
    return min(n, total - 1)


def separar_amostra(c: Campanha, pendentes: list[Envio]) -> list[Envio]:
    """Marca a amostra (metade A, metade B), agenda a decisão e devolve só a amostra para enviar agora."""
    from fila.tarefas import enfileirar

    if len(pendentes) < MINIMO_PUBLICO:  # público encolheu desde o agendamento: envia tudo com o assunto A
        Campanha.objects.filter(pk=c.pk).update(ab_vencedor="a", ab_decidido_em=timezone.now())
        return pendentes
    lista = list(pendentes)
    random.SystemRandom().shuffle(lista)
    n = tamanho_amostra(len(lista), c.ab_amostra)
    a_ids = [e.id for e in lista[:n // 2]]
    b_ids = [e.id for e in lista[n // 2:n]]
    Envio.objects.filter(id__in=a_ids).update(variante="a")
    Envio.objects.filter(id__in=b_ids).update(variante="b", assunto=c.assunto_b)
    enfileirar("marketing.decidir_ab", empresa=c.empresa, chave=f"ab:{c.id}",
               executar_em=timezone.now() + timedelta(hours=c.ab_horas or 4), campanha_id=c.id)
    return [e for e in lista[:n]]


def placar(c: Campanha) -> dict:
    r = {}
    for v in ("a", "b"):
        q = Envio.objects.filter(campanha=c, variante=v).aggregate(
            total=Count("id"), enviados=Count("id", filter=Q(estado=EstadoEnvio.ENVIADO)),
            abertos=Count("id", filter=Q(aberto_em__isnull=False)), clicados=Count("id", filter=Q(clicado_em__isnull=False)))
        base = q["enviados"] or 0
        q["taxa_abertura"] = round(100 * q["abertos"] / base, 1) if base else 0
        q["taxa_clique"] = round(100 * q["clicados"] / base, 1) if base else 0
        q["assunto"] = c.assunto if v == "a" else c.assunto_b
        r[v] = q
    return r


def decidir(c: Campanha) -> str:
    """Escolhe o vencedor e libera o resto do público. Devolve 'a' ou 'b' ('' se não havia o que decidir)."""
    with transaction.atomic():
        c = Campanha.objects.select_for_update().get(pk=c.pk)
        if c.ab_vencedor or c.status != StatusCampanha.ENVIANDO or not c.tem_ab:
            return ""
        p = placar(c)
        chave = "taxa_clique" if c.ab_criterio == "cliques" else "taxa_abertura"
        desempate = "taxa_abertura" if chave == "taxa_clique" else "taxa_clique"
        a, b = p["a"], p["b"]
        vencedor = "b" if (b[chave], b[desempate]) > (a[chave], a[desempate]) else "a"
        c.ab_vencedor, c.ab_decidido_em = vencedor, timezone.now()
        c.save(update_fields=["ab_vencedor", "ab_decidido_em"])
        resto = Envio.objects.filter(campanha=c, estado=EstadoEnvio.FILA, variante="")
        resto.update(assunto=c.assunto_b if vencedor == "b" else "")
        pendentes = list(resto)
    from marketing import envio

    if pendentes:
        envio.agendar_lotes(c.empresa, pendentes)
    else:
        from marketing.tarefas import _fechar_campanhas

        _fechar_campanhas([c.id])
    return vencedor
