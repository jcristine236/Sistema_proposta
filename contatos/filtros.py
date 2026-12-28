"""Filtros de contatos por perfil da empresa (nicho, porte, tipo, capital, funcionários, idade, região,
data de cadastro, origem, situação de lead...). Um conjunto de filtros é um dict simples, que vai na URL
da lista e fica salvo em Segmento. Usado pela lista de contatos, cadências e campanhas."""

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.http import QueryDict
from django.utils import timezone

from contatos.firmografia import FUNCIONARIOS, NATUREZA_GRUPOS, PORTES, SITUACOES_LEAD, codigos_do_grupo

LISTAS = ("etiqueta", "porte", "natureza", "funcionarios", "situacao_lead", "uf")
TEXTOS = ("q", "nicho", "cidade", "origem", "dono", "cargo", "sem_etiqueta", "criado_de", "criado_ate",
          "capital_min", "capital_max", "anos_min", "anos_max")
MARCAS = ("com_email", "com_telefone", "aceita_marketing")


def ler(dados) -> dict:
    """Lê os filtros de um QueryDict (GET) ou dict, descartando o que não é filtro."""
    f = {}
    get_list = dados.getlist if isinstance(dados, QueryDict) else (lambda k: dados.get(k) or [])
    for k in LISTAS:
        v = get_list(k)
        v = [v] if isinstance(v, str) else v
        v = [str(x).strip()[:40] for x in v if str(x).strip()][:30]
        if v:
            f[k] = v
    for k in TEXTOS:
        v = str(dados.get(k) or "").strip()[:120]
        if v:
            f[k] = v
    for k in MARCAS:
        if dados.get(k) in ("1", "on", True, "true"):
            f[k] = "1"
    return f


def _decimal(v):
    try:
        return Decimal(str(v).replace(".", "").replace(",", ".")) if v else None
    except InvalidOperation:
        return None


def _data(v):
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def _int(v):
    try:
        return int(v) if v not in (None, "") else None
    except ValueError:
        return None


def q_empresa(f: dict, p: str = "") -> Q:
    """Filtro sobre a empresa cliente. `p` é o prefixo do caminho ("organizacao__" para pessoas)."""
    q = Q()
    if f.get("nicho"):
        termos = [t.strip() for t in re.split(r"[,;]", f["nicho"]) if t.strip()]
        qn = Q()
        for t in termos:
            dig = re.sub(r"\D", "", t)
            so_codigo = bool(re.fullmatch(r"[\d.\-/ ]+", t)) and len(dig) >= 2
            qn |= Q(**{f"{p}cnae__startswith": dig}) if so_codigo else Q(**{f"{p}segmento__icontains": t})
        q &= qn
    if f.get("uf"):
        q &= Q(**{f"{p}uf__in": [u.upper() for u in f["uf"]]})
    if f.get("cidade"):
        q &= Q(**{f"{p}cidade__iexact": f["cidade"]})
    if f.get("porte"):
        q &= Q(**{f"{p}porte__in": [x for x in f["porte"] if x in PORTES]})
    if f.get("natureza"):
        qn = Q()
        for g in f["natureza"]:
            if g not in NATUREZA_GRUPOS:
                continue
            exatos, prefixo = codigos_do_grupo(g)
            if exatos:
                qn |= Q(**{f"{p}natureza__in": exatos})
            if prefixo:
                qn |= Q(**{f"{p}natureza__startswith": prefixo})
            if g == "outras":
                todos = [c for gg in NATUREZA_GRUPOS if gg != "outras" for c in codigos_do_grupo(gg)[0]]
                qn |= Q(**{f"{p}natureza__isnull": False}) & ~Q(**{f"{p}natureza__in": todos}) & \
                    ~Q(**{f"{p}natureza__startswith": "1"}) & ~Q(**{f"{p}natureza__startswith": "3"})
        q &= qn
    lo, hi = _decimal(f.get("capital_min")), _decimal(f.get("capital_max"))
    if lo is not None:
        q &= Q(**{f"{p}capital_social__gte": lo})
    if hi is not None:
        q &= Q(**{f"{p}capital_social__lte": hi})
    if f.get("funcionarios"):
        q &= Q(**{f"{p}funcionarios__in": [x for x in f["funcionarios"] if x in FUNCIONARIOS]})
    hoje = timezone.localdate()
    amin, amax = _int(f.get("anos_min")), _int(f.get("anos_max"))
    if amin is not None:
        q &= Q(**{f"{p}abertura__lte": hoje - timedelta(days=365 * amin)})
    if amax is not None:
        q &= Q(**{f"{p}abertura__gte": hoje - timedelta(days=365 * (amax + 1))})
    if f.get("situacao_lead"):
        sl = [x for x in f["situacao_lead"] if x in SITUACOES_LEAD or x == "nenhuma"]
        qs = Q(**{f"{p}situacao_lead__in": [x for x in sl if x != "nenhuma"]})
        if "nenhuma" in sl:
            qs |= Q(**{f"{p}situacao_lead__isnull": True})
        q &= qs
    return q


def _comuns(f: dict, pessoa: bool) -> Q:
    """Filtros que valem para o próprio registro (empresa ou pessoa)."""
    q = Q()
    de, ate = _data(f.get("criado_de")), _data(f.get("criado_ate"))
    if de:
        q &= Q(criado_em__date__gte=de)
    if ate:
        q &= Q(criado_em__date__lte=ate)
    if f.get("origem"):
        q &= Q(origem__iexact=f["origem"])
    if f.get("dono"):
        q &= Q(dono_id=f["dono"])
    if f.get("com_email"):
        q &= Q(email__contains="@")
    if f.get("com_telefone"):
        q &= ~Q(celular__isnull=True, telefone__isnull=True) & ~Q(celular="", telefone="")
    if f.get("aceita_marketing"):
        q &= Q(aceita_marketing=True)
    if f.get("etiqueta"):
        q &= (Q(etiquetas__id__in=f["etiqueta"]) | Q(organizacao__etiquetas__id__in=f["etiqueta"])) if pessoa \
            else Q(etiquetas__id__in=f["etiqueta"])
    return q


def empresas(empresa, f: dict):
    from contatos.models import Contato

    qs = Contato.objects.filter(empresa=empresa, excluido_em__isnull=True).filter(q_empresa(f) & _comuns(f, False))
    if f.get("q"):
        b = f["q"]
        qs = qs.filter(Q(organizacao__icontains=b) | Q(razao_social__icontains=b) | Q(responsavel__icontains=b)
                       | Q(cnpj__contains=b) | Q(email__icontains=b) | Q(cidade__icontains=b))
    if f.get("sem_etiqueta"):
        qs = qs.exclude(etiquetas__id=f["sem_etiqueta"])
    return qs.distinct()


def pessoas(empresa, f: dict):
    from contatos.models import Pessoa

    qs = Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True)
    perfil = q_empresa(f, "organizacao__")
    if perfil:
        qs = qs.filter(perfil)
    qs = qs.filter(_comuns(f, True))
    if f.get("cargo"):
        termos = [t.strip() for t in re.split(r"[,;]", f["cargo"]) if t.strip()]
        qc = Q()
        for t in termos:
            qc |= Q(cargo__icontains=t)
        qs = qs.filter(qc)
    if f.get("q"):
        b = f["q"]
        qs = qs.filter(Q(nome__icontains=b) | Q(email__icontains=b) | Q(celular__contains=b)
                       | Q(organizacao__organizacao__icontains=b) | Q(cargo__icontains=b))
    if f.get("sem_etiqueta"):
        qs = qs.exclude(etiquetas__id=f["sem_etiqueta"]).exclude(organizacao__etiquetas__id=f["sem_etiqueta"])
    return qs.distinct()


def resumo(f: dict, etiquetas=None) -> str:
    """Texto curto do que está filtrado, para mostrar no segmento."""
    nomes_etq = {e.id: e.nome for e in (etiquetas or [])}
    partes = []
    if f.get("nicho"):
        partes.append(f"nicho {f['nicho']}")
    if f.get("uf"):
        partes.append("/".join(f["uf"]))
    if f.get("cidade"):
        partes.append(f["cidade"])
    for k, d in (("porte", PORTES), ("natureza", NATUREZA_GRUPOS), ("funcionarios", FUNCIONARIOS),
                 ("situacao_lead", SITUACOES_LEAD)):
        if f.get(k):
            partes.append(", ".join(d.get(x, x) for x in f[k]))
    if f.get("capital_min") or f.get("capital_max"):
        partes.append(f"capital {f.get('capital_min') or '0'}–{f.get('capital_max') or '…'}")
    if f.get("anos_min") or f.get("anos_max"):
        partes.append(f"{f.get('anos_min') or '0'}–{f.get('anos_max') or '…'} anos")
    if f.get("cargo"):
        partes.append(f"cargo {f['cargo']}")
    if f.get("etiqueta"):
        partes.append(", ".join(nomes_etq.get(x, "etiqueta") for x in f["etiqueta"]))
    if f.get("origem"):
        partes.append(f"origem {f['origem']}")
    if f.get("criado_de") or f.get("criado_ate"):
        partes.append(f"cadastro {f.get('criado_de') or '…'} a {f.get('criado_ate') or '…'}")
    if f.get("com_email"):
        partes.append("com e-mail")
    if f.get("aceita_marketing"):
        partes.append("aceita marketing")
    return " · ".join(partes) or "todos"


def para_url(f: dict) -> str:
    from urllib.parse import urlencode

    return urlencode([(k, x) for k, v in f.items() for x in (v if isinstance(v, list) else [v])])
