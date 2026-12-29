"""Relatórios de atividades (tarefas) por pessoa, no setor Comercial."""

from collections import defaultdict

from django.utils import timezone

from agenda.models import Tarefa, TipoTarefa
from nucleo import relatorios as rel
from nucleo.auth import filtro_escopo
from nucleo.relatorios import Coluna, Filtro, Resultado, relatorio


def _tipos(_empresa):
    return [(t.value, t.label) for t in TipoTarefa]


def _base(ctx):
    qs = Tarefa.objects.filter(filtro_escopo(ctx.request, "agenda", "responsavel"), empresa=ctx.empresa)
    if ctx.responsavel:
        qs = qs.filter(responsavel_id=ctx.responsavel)
    if ctx.valores.get("tipo"):
        qs = qs.filter(tipo=ctx.valores["tipo"])
    return qs.select_related("responsavel", "contato", "pessoa")


@relatorio("comercial", "atividades", "Atividades por pessoa",
           "Tarefas (ligações, reuniões, e-mails...) de cada pessoa: criadas, feitas, no prazo e atrasadas.",
           ("agenda", "ver"), "agenda", [Filtro("tipo", "Tipo", _tipos)], ordem=11)
def atividades(ctx):
    agora = timezone.now()
    por = defaultdict(lambda: {"previstas": 0, "feitas": 0, "no_prazo": 0, "atrasadas": 0, "abertas": 0})
    for t in _base(ctx).filter(**ctx.no_periodo("prazo")):
        v = por[t.responsavel.nome]
        v["previstas"] += 1
        if t.concluida_em:
            v["feitas"] += 1
            v["no_prazo"] += t.concluida_em <= t.prazo or t.dia_todo and t.concluida_em.date() <= t.prazo.date()
        elif t.prazo < agora:
            v["atrasadas"] += 1
        else:
            v["abertas"] += 1
    linhas = [{"nome": k, **v, "pct": rel.pct(v["feitas"], v["previstas"]), "pct_prazo": rel.pct(v["no_prazo"], v["feitas"])}
              for k, v in sorted(por.items(), key=lambda x: -x[1]["feitas"])]
    feitas = sum(li["feitas"] for li in linhas)
    atrasadas = sum(li["atrasadas"] for li in linhas)
    return Resultado(
        [Coluna("nome", "Pessoa"), Coluna("previstas", "Previstas", "inteiro", True), Coluna("feitas", "Feitas", "inteiro", True),
         Coluna("pct", "% feitas", "pct"), Coluna("no_prazo", "Feitas no prazo", "inteiro", True),
         Coluna("pct_prazo", "% no prazo", "pct"), Coluna("atrasadas", "Atrasadas", "inteiro", True),
         Coluna("abertas", "A fazer", "inteiro", True)],
        linhas, [("Atividades feitas", str(feitas)), ("Atrasadas", str(atrasadas))],
        nota="Considera as tarefas com prazo dentro do período.")


@relatorio("comercial", "tarefas", "Lista de tarefas", "Todas as tarefas com prazo no período, feitas ou não.",
           ("agenda", "ver"), "agenda", [Filtro("tipo", "Tipo", _tipos)], ordem=12)
def tarefas(ctx):
    agora = timezone.now()
    rot = dict(TipoTarefa.choices)
    linhas = []
    for t in _base(ctx).filter(**ctx.no_periodo("prazo")).order_by("prazo"):
        situacao = "Feita" if t.concluida_em else ("Atrasada" if t.prazo < agora else "A fazer")
        linhas.append({"titulo": t.titulo, "tipo": rot.get(t.tipo, t.tipo), "pessoa": t.responsavel.nome,
                       "cliente": t.contato.organizacao if t.contato else (t.pessoa.nome if t.pessoa else ""),
                       "prazo": t.prazo, "situacao": situacao, "feita_em": t.concluida_em, "resultado": t.resultado})
    return Resultado(
        [Coluna("titulo", "Tarefa"), Coluna("tipo", "Tipo"), Coluna("pessoa", "Responsável"), Coluna("cliente", "Cliente"),
         Coluna("prazo", "Prazo", "datahora"), Coluna("situacao", "Situação"), Coluna("feita_em", "Feita em", "datahora"),
         Coluna("resultado", "Resultado")],
        linhas, [("Tarefas", str(len(linhas))), ("Feitas", str(sum(1 for li in linhas if li["situacao"] == "Feita")))])
