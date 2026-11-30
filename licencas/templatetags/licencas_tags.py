from django import template
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def situacao_badge(lic):
    return format_html('<span class="sit sit-{}"><i class="bi {}"></i> {}</span>',
                       lic.situacao, lic.situacao_icone, lic.situacao_label)


@register.simple_tag
def dias_texto(lic):
    d = lic.dias
    if d is None or not lic.ativo:
        return "—"
    if d < 0:
        return f"{-d} dia{'s' if d != -1 else ''} atrás"
    if d == 0:
        return "hoje"
    return f"em {d} dia{'s' if d != 1 else ''}"


@register.simple_tag
def tipo_chip(tipo, com_nome=True):
    nome = format_html(' <span>{}</span>', tipo.nome) if com_nome else ""
    return format_html('<span class="tipo-chip" style="--tipo:{}"><i class="bi {}"></i>{}</span>',
                       tipo.cor, tipo.icone, nome)


@register.filter
def moeda(v):
    if v in (None, ""):
        return "—"
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


@register.simple_tag(takes_context=True)
def qs_troca(context, **kw):
    """Querystring atual trocando/removendo chaves (valor vazio remove)."""
    q = context["request"].GET.copy()
    q.pop("page", None)
    for k, v in kw.items():
        if v in (None, ""):
            q.pop(k, None)
        else:
            q[k] = v
    s = q.urlencode()
    return f"?{s}" if s else "?"


@register.simple_tag
def badge(situacao, rotulo, icone):
    return format_html('<span class="sit sit-{}"><i class="bi {}"></i> {}</span>', situacao, icone, rotulo)


@register.simple_tag
def chave_badge(c):
    rot = c.situacao_label
    if c.ativacoes_max > 1 and not c.invalida:
        rot = f"{rot} · {c.uso_atual}/{c.ativacoes_max}"
    return badge(c.situacao, rot, c.situacao_icone)


@register.simple_tag
def ativacao_badge(a):
    ic = {"ativa": "bi-check-circle-fill", "substituida": "bi-arrow-left-right", "desativada": "bi-dash-circle"}[a.situacao]
    return badge(a.situacao, a.situacao_label, ic)
