"""Retorno do marketing: quanto cada campanha e cada origem de lead trouxe em negócios e vendas.

Regra de atribuição ("último toque"): um negócio conta para a última campanha de e-mail que o contato abriu ou
clicou antes de o negócio ser criado, dentro da janela (padrão 90 dias). Cada negócio conta para uma campanha só.
"""

from collections import defaultdict
from datetime import timedelta

from django.db.models import Q

from contatos.models import Contato, Pessoa
from marketing.models import Campanha, Envio
from nucleo.eventos import consultar

JANELA_DIAS = 90


def _vazio():
    return {"negocios": 0, "ganhos": 0, "perdidos": 0, "abertos": 0, "valor_ganho": 0.0, "valor_aberto": 0.0,
            "lista": []}


def _somar(x, n):
    x["negocios"] += 1
    if n["status"] == "ganho":
        x["ganhos"] += 1
        x["valor_ganho"] += n["valor"]
    elif n["status"] == "perdido":
        x["perdidos"] += 1
    else:
        x["abertos"] += 1
        x["valor_aberto"] += n["valor"]
    x["lista"].append(n)


def por_campanha(empresa, desde, ate=None, janela_dias: int = JANELA_DIAS) -> list[dict]:
    negocios = consultar("comercial.negocios_periodo", empresa, padrao=[], desde=desde, ate=ate) or []
    if not negocios:
        return []
    # pessoa → empresa dela, para o negócio feito com a empresa contar o e-mail aberto pela pessoa
    pessoas_org = dict(Pessoa.objects.filter(empresa=empresa, organizacao__isnull=False)
                       .values_list("id", "organizacao_id"))
    contatos = {n["contato_id"] for n in negocios if n["contato_id"]}
    pessoas = {n["pessoa_id"] for n in negocios if n["pessoa_id"]}
    pessoas |= {p for p, o in pessoas_org.items() if o in contatos}
    toques = defaultdict(list)  # contato_id ou ("p", pessoa_id) → [(quando, campanha_id)]
    inicio = desde - timedelta(days=janela_dias)
    envios = (Envio.objects.filter(empresa=empresa, campanha__isnull=False, enviado_em__gte=inicio)
              .filter(Q(contato_id__in=contatos) | Q(pessoa_id__in=pessoas))
              .filter(Q(aberto_em__isnull=False) | Q(clicado_em__isnull=False))
              .values_list("campanha_id", "contato_id", "pessoa_id", "aberto_em", "clicado_em"))
    for cid, contato_id, pessoa_id, aberto, clicado in envios:
        quando = min(x for x in (aberto, clicado) if x)
        if pessoa_id:
            toques[("p", pessoa_id)].append((quando, cid))
            org = pessoas_org.get(pessoa_id)
            if org:
                toques[org].append((quando, cid))
        elif contato_id:
            toques[contato_id].append((quando, cid))
    por = defaultdict(_vazio)
    for n in negocios:
        candidatos = toques.get(("p", n["pessoa_id"]), []) + toques.get(n["contato_id"], [])
        validos = [t for t in candidatos if n["criado_em"] - timedelta(days=janela_dias) <= t[0] <= n["criado_em"]]
        if validos:
            _somar(por[max(validos)[1]], n)
    campanhas = Campanha.objects.filter(empresa=empresa, id__in=list(por)).only("id", "nome", "assunto", "iniciada_em")
    saida = []
    for c in campanhas:
        x = por[c.id]
        x.update({"campanha": c, "conversao": round(100 * x["ganhos"] / x["negocios"]) if x["negocios"] else 0})
        saida.append(x)
    return sorted(saida, key=lambda x: (-x["valor_ganho"], -x["negocios"]))


def por_origem(empresa, desde, ate=None) -> list[dict]:
    """Negócios agrupados pela origem do contato (landing page, formulário, Google Maps, indicação...)."""
    negocios = consultar("comercial.negocios_periodo", empresa, padrao=[], desde=desde, ate=ate) or []
    origem_contato = dict(Contato.objects.filter(empresa=empresa, id__in={n["contato_id"] for n in negocios
                                                                         if n["contato_id"]})
                          .values_list("id", "origem"))
    origem_pessoa = dict(Pessoa.objects.filter(empresa=empresa, id__in={n["pessoa_id"] for n in negocios
                                                                       if n["pessoa_id"]})
                         .values_list("id", "origem"))
    por = defaultdict(_vazio)
    for n in negocios:
        origem = (origem_contato.get(n["contato_id"]) or origem_pessoa.get(n["pessoa_id"]) or n["origem"]
                  or "Sem origem informada")
        _somar(por[origem], n)
    saida = []
    for origem, x in por.items():
        x.update({"origem": origem, "conversao": round(100 * x["ganhos"] / x["negocios"]) if x["negocios"] else 0})
        saida.append(x)
    return sorted(saida, key=lambda x: (-x["valor_ganho"], -x["negocios"]))
