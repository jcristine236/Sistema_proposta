"""O que o módulo Propostas fornece aos outros módulos e como reage aos eventos deles."""

from nucleo.eventos import fornecer
from propostas.models import Produto


@fornecer("catalogo.produtos", modulo="propostas")
def produtos(empresa):
    return [{"id": p.id, "nome": p.nome, "preco": float(p.preco), "recorrencia": p.recorrencia, "categoria": p.categoria}
            for p in Produto.objects.filter(empresa=empresa, ativo=True).order_by("categoria", "ordem", "nome")]


@fornecer("catalogo.criar", modulo="propostas")
def criar_produto(empresa, titulo, preco, recorrencia="MENSAL", categoria="serviços"):
    """Cadastra no catálogo um item digitado na oportunidade (o Comercial confere a permissão)."""
    from decimal import Decimal

    existe = Produto.objects.filter(empresa=empresa, nome__iexact=titulo).first()
    if existe:
        return existe.id
    p = Produto.objects.create(empresa=empresa, nome=titulo[:120], categoria=(categoria or "serviços")[:60],
                               preco=Decimal(str(preco)).quantize(Decimal("0.01")),
                               recorrencia="UNICO" if recorrencia == "UNICO" else "MENSAL")
    return p.id


@fornecer("propostas.ligado", modulo="propostas")
def ligado(empresa):
    return True


@fornecer("propostas.sinais", modulo="propostas")
def sinais(empresa, usuario):
    """Para o Meu dia: propostas do usuário abertas ou comentadas nas últimas 48 horas."""
    from datetime import timedelta

    from django.utils import timezone

    from propostas.models import Evento

    desde = timezone.now() - timedelta(hours=48)
    rotulos = {"ABERTA": "abriu a proposta", "REABERTA": "voltou à proposta", "COMENTARIO": "comentou",
               "ACEITA": "aceitou a proposta", "RECUSADA": "recusou a proposta"}
    eventos = (Evento.objects.filter(proposta__empresa=empresa, proposta__autor=usuario, criado_em__gte=desde,
                                     tipo__in=list(rotulos)).select_related("proposta").order_by("-criado_em")[:15])
    return [{"quando": e.criado_em, "texto": f"{e.proposta.cliente_nome} {rotulos[e.tipo]}",
             "codigo": e.proposta.codigo, "link": f"/admin/propostas/{e.proposta.id}", "tipo": e.tipo} for e in eventos]


# ---- Integração com o Comercial -------------------------------------------------------

@fornecer("propostas.url_nova", modulo="propostas")
def url_nova(empresa, negocio_id, **_):
    """Endereço do formulário de nova proposta já ligado ao negócio (o cliente vem dele)."""
    return f"/admin/propostas/nova?negocio={negocio_id}"


@fornecer("propostas.do_negocio", modulo="propostas")
def do_negocio(empresa, negocio_id):
    from propostas.models import Proposta

    return [{"id": p.id, "codigo": p.codigo, "titulo": p.titulo, "status": p.status, "status_nome": p.get_status_display(),
             "valor_mensal": p.valor_mensal, "valor_unico": p.valor_unico, "publicada_em": p.publicada_em,
             "link": f"/admin/propostas/{p.id}"}
            for p in Proposta.objects.filter(empresa=empresa, negocio_id=negocio_id).order_by("-publicada_em")[:20]]


# Linha do tempo do contato/negócio para cada evento da proposta (None = não registra)
def _atividade(p, tipo: str, d: dict):
    nome = d.get("nome") or "Cliente"
    return {
        "CRIADA": (f"Proposta {p.codigo} enviada", p.titulo),
        "EDITADA": (f"Proposta {p.codigo} editada", ""),
        "ABERTA": (f"Cliente abriu a proposta {p.codigo}", ""),
        "REABERTA": (f"Proposta {p.codigo} aberta por um novo leitor", ""),
        "COMENTARIO": (f"{nome} comentou na proposta {p.codigo}", d.get("texto") or ""),
        "ACEITA": (f"Proposta {p.codigo} aceita por {nome}", d.get("texto") or ""),
        "RECUSADA": (f"Proposta {p.codigo} recusada por {nome}",
                     " · ".join(x for x in (d.get("motivo"), d.get("texto")) if x)),
        "CONTRATO_ENVIADO": (f"Contrato da proposta {p.codigo} enviado para assinatura", ""),
        "CONTRATO_ASSINADO": (f"Contrato da proposta {p.codigo} assinado", ""),
        "CONTRATO_CANCELADO": (f"Contrato da proposta {p.codigo} cancelado", ""),
    }.get(tipo)


def _ao_registrar_evento(sender, instance, created, **_):
    """Cada evento de proposta vira item da linha do tempo e é publicado como `propostas.<tipo>`."""
    if not created:
        return
    from contatos.servicos import registrar_atividade
    from nucleo.eventos import publicar
    from propostas.models import Proposta

    p = Proposta.objects.select_related("empresa").filter(pk=instance.proposta_id).first()
    if p is None:
        return
    d = instance.dados if isinstance(instance.dados, dict) else {}
    item = _atividade(p, instance.tipo, d)
    if item:
        registrar_atividade(p.empresa, titulo=item[0], texto=item[1][:2000], tipo="proposta", modulo="propostas",
                            contato_id=p.contato_id, registro_id=p.negocio_id, link=f"/admin/propostas/{p.id}")
    publicar(f"propostas.{instance.tipo.lower()}", p.empresa, proposta_id=p.id, codigo=p.codigo,
             negocio_id=p.negocio_id, contato_id=p.contato_id, autor_id=p.autor_id, cliente=p.cliente_nome,
             valor_mensal=p.valor_mensal, valor_unico=p.valor_unico, dados=d)


def _ligar_sinais():
    from django.db.models.signals import post_save

    from propostas.models import Evento

    post_save.connect(_ao_registrar_evento, sender=Evento, dispatch_uid="propostas.evento_publicado")


_ligar_sinais()


# ---- Para o módulo Automações ------------------------------------------------------------

def _dados_proposta(p) -> dict:
    return {"proposta_id": p.id, "titulo": f"{p.codigo} · {p.cliente_nome}", "contato_id": p.contato_id,
            "negocio_id": p.negocio_id, "responsavel_id": p.autor_id, "link": f"/admin/propostas/{p.id}",
            "valor": float((p.valor_mensal or 0) + (p.valor_unico or 0))}


@fornecer("propostas.sem_resposta", modulo="propostas")
def sem_resposta(empresa, dias, so_nao_abertas=False, limite=500):
    """Enviadas (ou abertas) há `dias` dias, ainda sem aceite ou recusa."""
    from datetime import timedelta

    from django.utils import timezone

    from propostas.models import Proposta, StatusProposta

    status = [StatusProposta.PUBLICADA] if so_nao_abertas else [StatusProposta.PUBLICADA, StatusProposta.ABERTA]
    qs = Proposta.objects.filter(empresa=empresa, status__in=status,
                                 publicada_em__lt=timezone.now() - timedelta(days=dias))
    return [{**_dados_proposta(p), "chave": p.id} for p in qs.order_by("publicada_em")[:limite]]


@fornecer("propostas.vencendo", modulo="propostas")
def vencendo(empresa, dias, limite=500):
    from datetime import timedelta

    from django.utils import timezone

    from propostas.models import Proposta, StatusProposta

    agora = timezone.now()
    qs = Proposta.objects.filter(empresa=empresa, status__in=[StatusProposta.PUBLICADA, StatusProposta.ABERTA],
                                 valida_ate__gte=agora, valida_ate__lte=agora + timedelta(days=dias))
    return [{**_dados_proposta(p), "chave": f"{p.id}:{p.valida_ate.date().isoformat()}",
             "prazo": timezone.localtime(p.valida_ate).strftime("%d/%m/%Y")} for p in qs[:limite]]


@fornecer("propostas.contatos_clientes", modulo="propostas")
def contatos_clientes(empresa, contato_ids=None, pessoa_ids=None):
    from propostas.models import Proposta, StatusProposta

    if not contato_ids:
        return set()
    return set(Proposta.objects.filter(empresa=empresa, status=StatusProposta.ACEITA, contato_id__in=list(contato_ids))
               .values_list("contato_id", flat=True))


@fornecer("propostas.visitas_por_contato", modulo="propostas")
def visitas_por_contato(empresa, desde):
    """Para a pontuação de leads: quantas sessões de leitura de propostas cada empresa-cliente teve desde `desde`."""
    from django.db.models import Count

    from propostas.models import Visualizacao

    linhas = (Visualizacao.objects.filter(proposta__empresa=empresa, proposta__contato__isnull=False,
                                          iniciada_em__gte=desde)
              .values("proposta__contato_id").annotate(n=Count("id")).order_by())
    return {r["proposta__contato_id"]: r["n"] for r in linhas}
