from . import registro
from .versao import VERSAO


def portal(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"versao": VERSAO}
    rm = getattr(request, "resolver_match", None)
    atual = rm.view_name if rm else ""
    secoes = []
    for s in registro.menu():
        itens = []
        for i in s.itens:
            if i.perm and not user.has_perm(i.perm):
                continue
            itens.append({"rotulo": i.rotulo, "url": i.url, "icone": i.icone,
                          "ativo": atual in i.ativo_em or atual == i.url,
                          "contador": i.contador(request) if i.contador else None})
        if itens:
            secoes.append({"rotulo": s.rotulo, "itens": itens})
    return {"menu_secoes": secoes, "versao": VERSAO}
