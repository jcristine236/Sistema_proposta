"""Como o módulo Licenças se pluga no portal (registrado em apps.py)."""
from datetime import timedelta

from django.db.models import Count, Min, Q, Sum
from django.urls import reverse

from core.datas import hoje, marco_atual
from core.models import Configuracao
from core.registro import ItemAviso, Resultado

from .models import Ativacao, Chave, Dispositivo, Modalidade, Notificacao

NAO_PERPETUA = ~Q(modalidade=Modalidade.PERPETUA)


def contagens(qs):
    return {s: qs.situacao(s).count() for s in ("disponivel", "em_uso", "vencida", "invalida")}


# ---------------------------------------------------------------- tela inicial


def bloco_inicio(request):
    from .views import resumo_produtos
    if not Chave.objects.exists() and not Dispositivo.objects.exists():
        return {"vazio": True}
    ref = hoje()
    empresa = Configuracao.atual().empresa()
    estoque = Chave.objects.filter(cliente=empresa) if empresa else Chave.objects.none()
    vencendo = (Chave.objects.filter(NAO_PERPETUA, invalida=False, vencimento__gte=ref, vencimento__lte=ref + timedelta(days=30))
                .select_related("produto", "cliente").com_uso().order_by("vencimento"))
    movimentos = []
    for a in Ativacao.objects.select_related("chave__produto", "dispositivo__cliente").order_by("-registrado_em")[:10]:
        movimentos.append({"data": a.ativada_em, "tipo": "ativou", "a": a, "ordem": (a.ativada_em, a.id, 0)})
    for a in (Ativacao.objects.filter(desativada_em__isnull=False).select_related("chave__produto", "dispositivo__cliente")
              .order_by("-desativada_em", "-id")[:10]):
        movimentos.append({"data": a.desativada_em, "tipo": "trocou" if a.substituida_por_id else "desativou", "a": a,
                           "ordem": (a.desativada_em, a.id, 1)})
    movimentos.sort(key=lambda m: m["ordem"], reverse=True)
    produtos = [x for x in resumo_produtos(somente_ativos=True) if x["total"] or x["p"].estoque_minimo]
    produtos.sort(key=lambda x: (not x["baixo"], -x["total"]))
    return {
        "empresa": empresa, "cont": contagens(Chave.objects.all()),
        "url_estoque": reverse("estoque:chaves") + (f"?situacao=disponivel&cliente={empresa.pk}" if empresa else ""),
        "estoque_disp": estoque.situacao("disponivel").count(),
        "valor_estoque": estoque.situacao("disponivel").aggregate(s=Sum("valor"))["s"],
        "ativas": Ativacao.objects.filter(desativada_em__isnull=True).count(),
        "dispositivos": Dispositivo.objects.filter(ativo=True).count(),
        "vencendo": vencendo, "produtos": produtos[:8], "baixo": [x for x in produtos if x["baixo"]],
        "movimentos": movimentos[:10],
    }


# ---------------------------------------------------------------- painel do cliente


def aba_licencas(request, cliente):
    from .views import anotar_ativas, contexto_filtros, filtrar
    qs, ordem = filtrar(request, Chave.objects.filter(cliente=cliente))
    lista = anotar_ativas(list(qs))
    # licenças de outros donos ativas em dispositivos deste cliente (ex.: legado)
    de_outros = (Ativacao.objects.filter(dispositivo__cliente=cliente, desativada_em__isnull=True)
                 .exclude(chave__cliente=cliente).select_related("chave__produto", "chave__cliente", "dispositivo"))
    ctx = {"chaves": lista, "ordem": ordem, "de_outros": de_outros, "cont": contagens(Chave.objects.filter(cliente=cliente))}
    ctx.update(contexto_filtros(request))
    return ctx


def aba_licencas_contador(cliente):
    return cliente.chaves.filter(invalida=False).count()


def aba_dispositivos(request, cliente):
    from .views import filtrar_dispositivos
    lista, ordem = filtrar_dispositivos(request, Dispositivo.objects.filter(cliente=cliente))
    return {"dispositivos": lista, "ordem": ordem, "f": request.GET}


def aba_dispositivos_contador(cliente):
    return cliente.dispositivos.filter(ativo=True).count()


def resumo(cliente):
    qs = Chave.objects.filter(cliente=cliente)
    if not qs.exists() and not cliente.dispositivos.exists():
        return []
    c = contagens(qs)
    cards = [{"rotulo": "Licenças em uso", "valor": c["em_uso"], "classe": "primary", "icone": "bi-pc-display",
              "url": "?aba=licencas&situacao=em_uso"},
             {"rotulo": "Disponíveis", "detalhe": "licenças sem uso", "valor": c["disponivel"], "classe": "good", "icone": "bi-box-seam",
              "url": "?aba=licencas&situacao=disponivel"},
             {"rotulo": "Dispositivos", "valor": cliente.dispositivos.filter(ativo=True).count(), "classe": "neutral",
              "icone": "bi-laptop", "url": "?aba=dispositivos"}]
    if c["vencida"]:
        cards.append({"rotulo": "Assinaturas vencidas", "valor": c["vencida"], "classe": "serious", "icone": "bi-calendar-x",
                      "url": "?aba=licencas&situacao=vencida"})
    return cards


def indicadores(ids, ref):
    linhas = (Chave.objects.filter(NAO_PERPETUA, cliente_id__in=ids, invalida=False).values("cliente_id").annotate(
        itens=Count("id"),
        vencidas=Count("id", filter=Q(vencimento__lt=ref)),
        proximas=Count("id", filter=Q(vencimento__gte=ref, vencimento__lte=ref + timedelta(days=30))),
        proximo=Min("vencimento", filter=Q(vencimento__gte=ref)),
    ))
    out = {l.pop("cliente_id"): l for l in linhas}
    for cid, n in Chave.objects.filter(cliente_id__in=ids, invalida=False, modalidade=Modalidade.PERPETUA).values_list(
            "cliente_id").annotate(n=Count("id")):
        out.setdefault(cid, {"itens": 0})["itens"] += n
    return out


# ---------------------------------------------------------------- busca


def buscar_chaves(q):
    qs = (Chave.objects.filter(Q(chave__icontains=q) | Q(produto__nome__icontains=q) | Q(nota_fiscal__icontains=q)
                               | Q(conta__icontains=q)).select_related("produto__tipo", "cliente")[:15])
    return [Resultado("Licenças", f"{c.produto} · {c.chave_curta}", c.get_absolute_url(), f"{c.cliente} · {c.situacao_label}",
                      c.produto.tipo.icone) for c in qs]


def buscar_dispositivos(q):
    qs = (Dispositivo.objects.filter(Q(nome__icontains=q) | Q(usuario__icontains=q) | Q(patrimonio__icontains=q)
                                     | Q(serial_equipamento__icontains=q)).select_related("cliente")[:15])
    return [Resultado("Dispositivos", d.nome, d.get_absolute_url(), f"{d.cliente}{' · ' + d.usuario if d.usuario else ''}",
                      d.icone) for d in qs]


# ---------------------------------------------------------------- avisos por e-mail


def avisos_pendentes(ref, marcos):
    qs = (Chave.objects.filter(NAO_PERPETUA, invalida=False, avisar=True, vencimento__isnull=False)
          .select_related("produto", "cliente").order_by("vencimento"))
    enviados = set(Notificacao.objects.filter(chave__in=qs).values_list("chave_id", "vencimento", "marco"))
    out = []
    for c in qs:
        m = marco_atual(c.vencimento, ref, marcos)
        if m and (c.id, c.vencimento, m) not in enviados:
            out.append(ItemAviso("Licença", c.cliente.nome, str(c.produto), c.chave_curta, c.vencimento,
                                 (c.vencimento - ref).days, reverse("estoque:chave", args=[c.pk]), c, m))
    return out


def avisos_registrar(itens):
    Notificacao.objects.bulk_create([Notificacao(chave=i.obj, vencimento=i.vencimento, marco=i.marco) for i in itens],
                                    ignore_conflicts=True)
