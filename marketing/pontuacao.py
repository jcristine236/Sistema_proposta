"""Pontuação de leads: quem está mais interessado agora, para o vendedor saber em quem focar primeiro.

Soma, nos últimos `janela_dias`, os sinais de cada pessoa e empresa:
- abriu um e-mail (por e-mail aberto), clicou num link, respondeu;
- visitou uma proposta (sessões de leitura, módulo Propostas);
- preencheu um formulário ou landing page (módulo Leads).
O total vai de 0 a 100. A empresa soma os próprios sinais e os das pessoas dela.
Quem pediu para sair ou teve e-mail devolvido fica com 0.
"""

from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from contatos.models import Atividade, Contato, Pessoa
from marketing.models import AjustesPontuacao, Envio, Supressao
from nucleo.eventos import consultar, publicar

PESOS = {"abertura": 5, "clique": 10, "resposta": 25, "proposta": 15, "formulario": 20}
NOMES = {"abertura": "Abriu um e-mail", "clique": "Clicou num link do e-mail", "resposta": "Respondeu um e-mail",
         "proposta": "Visitou uma proposta", "formulario": "Preencheu um formulário ou landing page"}
LIMITES = {"abertura": 4, "clique": 4, "resposta": 3, "proposta": 4, "formulario": 3}  # máximo de vezes que conta
MAXIMO = 100


def ajustes(empresa) -> AjustesPontuacao:
    a, _ = AjustesPontuacao.objects.get_or_create(empresa=empresa)
    return a


def pesos_de(a: AjustesPontuacao) -> dict:
    return {k: int((a.pesos or {}).get(k, v)) for k, v in PESOS.items()}


def faixa(pontos: int, a: AjustesPontuacao) -> str:
    return "quente" if pontos >= a.quente else "morno" if pontos >= a.morno else "frio"


def _somar(destino: dict, chave, tipo: str, n: int):
    if chave:
        destino.setdefault(chave, {}).setdefault(tipo, 0)
        destino[chave][tipo] += n


def sinais(empresa, desde) -> tuple[dict, dict]:
    """({pessoa_id: {tipo: n}}, {contato_id: {tipo: n}}) com os sinais desde `desde`."""
    pessoas, contatos = {}, {}
    base = Envio.objects.filter(empresa=empresa, enviado_em__isnull=False)
    contas = [("abertura", Q(aberto_em__gte=desde)), ("clique", Q(clicado_em__gte=desde)),
              ("resposta", Q(respondido_em__gte=desde))]
    for tipo, filtro in contas:
        for r in base.filter(filtro).values("pessoa_id", "contato_id").annotate(n=Count("id")).order_by():
            if r["pessoa_id"]:
                _somar(pessoas, r["pessoa_id"], tipo, r["n"])
            else:
                _somar(contatos, r["contato_id"], tipo, r["n"])
    for r in (Atividade.objects.filter(empresa=empresa, modulo="leads", criado_em__gte=desde)
              .values("pessoa_id", "contato_id").annotate(n=Count("id")).order_by()):
        if r["pessoa_id"]:
            _somar(pessoas, r["pessoa_id"], "formulario", r["n"])
        else:
            _somar(contatos, r["contato_id"], "formulario", r["n"])
    for contato_id, n in (consultar("propostas.visitas_por_contato", empresa, padrao={}, desde=desde) or {}).items():
        _somar(contatos, contato_id, "proposta", n)
    return pessoas, contatos


def pontos(contagem: dict, pesos: dict) -> int:
    total = sum(min(n, LIMITES[t]) * pesos.get(t, 0) for t, n in contagem.items())
    return max(0, min(MAXIMO, total))


def recalcular(empresa) -> dict:
    """Atualiza a pontuação de todos e avisa (evento) quem acabou de ficar quente."""
    a = ajustes(empresa)
    pesos = pesos_de(a)
    agora = timezone.now()
    pessoas, contatos = sinais(empresa, agora - timedelta(days=a.janela_dias or 30))
    bloqueados = set(Supressao.objects.filter(empresa=empresa).values_list("email", flat=True))
    novos_p = {}
    for p in Pessoa.objects.filter(empresa=empresa, id__in=list(pessoas)).only("id", "email", "organizacao_id"):
        novos_p[p.id] = 0 if (p.email or "").strip().lower() in bloqueados else pontos(pessoas[p.id], pesos)
        if p.organizacao_id and novos_p[p.id]:  # a empresa herda os sinais das pessoas dela
            for t, n in pessoas[p.id].items():
                _somar(contatos, p.organizacao_id, t, n)
    novos_c = {}
    for c in Contato.objects.filter(empresa=empresa, id__in=list(contatos)).only("id", "email"):
        novos_c[c.id] = 0 if (c.email or "").strip().lower() in bloqueados else pontos(contatos[c.id], pesos)
    quentes = _gravar(empresa, Pessoa, novos_p, a, agora, "pessoa_id")
    quentes += _gravar(empresa, Contato, novos_c, a, agora, "contato_id")
    return {"pessoas": len(novos_p), "empresas": len(novos_c), "ficaram_quentes": quentes}


def _gravar(empresa, model, novos: dict, a, agora, campo_evento: str) -> int:
    antes = dict(model.objects.filter(empresa=empresa).filter(Q(id__in=list(novos)) | Q(pontuacao__gt=0))
                 .values_list("id", "pontuacao"))
    quentes = 0
    mudou = {}
    for i, antigo in antes.items():
        novo = novos.get(i, 0)
        if novo != antigo:
            mudou.setdefault(novo, []).append(i)
        if novo >= a.quente > antigo:
            quentes += 1
            publicar("marketing.lead_quente", empresa, **{campo_evento: i}, pontuacao=novo,
                     envio_id=f"quente-{i}-{agora.date().isoformat()}")
    for valor, ids in mudou.items():
        model.objects.filter(empresa=empresa, id__in=ids).update(pontuacao=valor, pontuacao_em=agora)
    return quentes


def explicar(empresa, pessoa=None, contato=None) -> list[dict]:
    """De onde vêm os pontos de uma pessoa ou empresa (para mostrar na tela)."""
    a = ajustes(empresa)
    pesos = pesos_de(a)
    pessoas, contatos = sinais(empresa, timezone.now() - timedelta(days=a.janela_dias or 30))
    if pessoa is not None:
        contagem = pessoas.get(pessoa.id, {})
    else:
        contagem = dict(contatos.get(contato.id, {}))
        for pid in Pessoa.objects.filter(empresa=empresa, organizacao=contato).values_list("id", flat=True):
            for t, n in pessoas.get(pid, {}).items():
                contagem[t] = contagem.get(t, 0) + n
    return [{"tipo": t, "nome": NOMES[t], "vezes": n, "pontos": min(n, LIMITES[t]) * pesos[t]}
            for t, n in sorted(contagem.items(), key=lambda x: -x[1] * pesos[x[0]])]
