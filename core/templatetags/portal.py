from django import template
from django.contrib.contenttypes.models import ContentType
from django.utils.html import format_html

from core.datas import texto_dias

register = template.Library()


@register.filter
def moeda(v):
    if v in (None, ""):
        return "—"
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


@register.filter
def dias_texto(dias):
    return texto_dias(dias)


@register.simple_tag
def badge(situacao, rotulo, icone):
    return format_html('<span class="sit sit-{}"><i class="bi {}"></i> {}</span>', situacao, icone, rotulo)


@register.simple_tag
def categoria_chip(cat, com_nome=True):
    if cat is None:
        return ""
    nome = format_html(" <span>{}</span>", cat.nome) if com_nome else ""
    return format_html('<span class="tipo-chip" style="--tipo:{}" title="{}"><i class="bi {}"></i>{}</span>',
                       cat.cor, cat.nome, cat.icone, nome)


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
def ct_id(obj):
    return ContentType.objects.get_for_model(obj).pk


@register.inclusion_tag("core/componentes/anexos.html", takes_context=True)
def anexos(context, obj):
    from core.models import Anexo
    ct = ContentType.objects.get_for_model(obj)
    return {"obj": obj, "ct": ct, "lista": Anexo.objects.filter(content_type=ct, object_id=str(obj.pk)).select_related("enviado_por"),
            "perms": context.get("perms"), "request": context["request"]}


@register.inclusion_tag("core/componentes/historico.html")
def historico(obj, limite=30):
    from core.auditoria import historico_de
    return {"registros": historico_de(obj, limite)}


@register.inclusion_tag("core/componentes/paginacao.html", takes_context=True)
def paginacao(context, pagina):
    q = context["request"].GET.copy()
    q.pop("page", None)
    return {"pagina": pagina, "querystring": q.urlencode()}


@register.inclusion_tag("core/componentes/kpi.html")
def kpi(rotulo, valor, classe="neutral", icone="", detalhe="", url=""):
    return {"rotulo": rotulo, "valor": valor, "classe": classe, "icone": icone, "detalhe": detalhe, "url": url}
