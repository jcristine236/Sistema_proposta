"""Reações de Conversas a eventos de outros módulos e dados que fornece a eles."""

from conversas import correio
from conversas.models import Conversa
from nucleo.eventos import escutar, fornecer
from nucleo.permissoes import escopo_de


@escutar("email.recebido", modulo="conversas")
def email_recebido(empresa, mensagem, envio_id=None, **_):
    correio.registrar_recebida(empresa, mensagem, envio_id)


def visiveis(empresa, usuario):
    """Conversas que o usuário vê: as dele, da equipe ou todas, conforme a permissão."""
    from nucleo.auth import colegas_de_equipe

    from django.db.models import Q

    qs = Conversa.objects.filter(empresa=empresa)
    escopo = escopo_de(usuario, "conversas")
    # conversas sem responsável (ex.: lead novo no WhatsApp da empresa) ficam na fila de todos
    if escopo == "equipe":
        return qs.filter(Q(responsavel_id__in=colegas_de_equipe(usuario, empresa)) | Q(responsavel__isnull=True))
    if escopo != "todos":
        return qs.filter(Q(responsavel=usuario) | Q(responsavel__isnull=True))
    return qs


@fornecer("conversas.ligado", modulo="conversas")
def ligado(empresa):
    return True


def _das(qs, contato_id, pessoa_id):
    from django.db.models import Q

    if pessoa_id and contato_id:
        return qs.filter(Q(pessoa_id=pessoa_id) | Q(contato_id=contato_id) | Q(pessoa__organizacao_id=contato_id))
    if pessoa_id:
        return qs.filter(pessoa_id=pessoa_id)
    return qs.filter(Q(contato_id=contato_id) | Q(pessoa__organizacao_id=contato_id))


@fornecer("conversas.historico", modulo="conversas")
def historico(empresa, usuario, contato_id=None, pessoa_id=None, limite=40):
    """Mensagens de todos os canais com o lead (a empresa e as pessoas dela), da mais antiga para a mais nova."""
    from conversas.models import Mensagem

    if not (contato_id or pessoa_id):
        return []
    conversas = _das(visiveis(empresa, usuario), contato_id, pessoa_id)
    ms = (Mensagem.objects.filter(empresa=empresa, conversa__in=conversas)
          .select_related("conversa", "autor").prefetch_related("arquivos").order_by("-data")[:limite])
    saida = []
    for m in reversed(list(ms)):
        c = m.conversa
        texto = correio.texto_novo(m.texto) if m.direcao == "entrada" else m.texto
        saida.append({
            "canal": c.canal, "canal_rotulo": c.get_canal_display(), "entrada": m.direcao == "entrada",
            "quem": (c.nome or c.email) if m.direcao == "entrada" else (m.autor.nome if m.autor else m.de),
            "data": m.data, "assunto": m.assunto if c.canal == "email" else "", "texto": texto[:1200],
            "cortado": len(texto) > 1200, "origem": m.get_origem_display() if m.origem != "recebida" else "",
            "arquivos": [{"id": a.id, "nome": a.nome, "tamanho": a.tamanho} for a in m.arquivos.all()],
            "anexos_obs": m.anexos_obs, "link": correio.link(c),
        })
    return saida


@fornecer("conversas.canais", modulo="conversas")
def canais(empresa, contato_id=None, pessoa_id=None):
    """Por onde dá para chamar o lead, já com o endereço da tela de Conversas que dispara cada canal."""
    from contatos.models import Contato, Pessoa
    from conversas import whatsapp as wa

    pessoa = Pessoa.objects.filter(empresa=empresa, id=pessoa_id, excluido_em__isnull=True) \
        .select_related("organizacao").first() if pessoa_id else None
    contato = Contato.objects.filter(empresa=empresa, id=contato_id, excluido_em__isnull=True).first() \
        if contato_id else (pessoa.organizacao if pessoa else None)
    saida, vistos = [], set()
    pessoas = [pessoa] if pessoa else []
    if contato is not None:
        pessoas += [p for p in contato.pessoas.filter(excluido_em__isnull=True) if p not in pessoas]
    for p in pessoas:
        if p.email and p.email.lower() not in vistos:
            vistos.add(p.email.lower())
            saida.append({"canal": "email", "rotulo": "E-mail", "nome": p.nome, "destino": p.email.lower(),
                          "url": f"/admin/conversas/novo?pessoa={p.id}&para={p.email.lower()}"})
    if contato is not None and contato.email and contato.email.lower() not in vistos:
        saida.append({"canal": "email", "rotulo": "E-mail", "nome": contato.organizacao, "destino": contato.email.lower(),
                      "url": f"/admin/conversas/novo?contato={contato.id}&para={contato.email.lower()}"})
    for o in wa.numeros(contato, None) if contato else wa.numeros(None, pessoa):
        alvo = f"pessoa={o['pessoa'].id}" if o["pessoa"] else f"contato={o['contato'].id}"
        saida.append({"canal": "whatsapp", "rotulo": "WhatsApp", "nome": o["nome"], "destino": f"+{o['numero']}",
                      "url": f"/admin/conversas/whatsapp?{alvo}&numero={o['numero']}"})
    # Facebook e Instagram: só dá para responder quem já escreveu (a conversa precisa existir)
    from django.db.models import Q

    from conversas.models import Conversa

    filtro = Q(pessoa_id__in=[p.id for p in pessoas]) if pessoas else Q()
    if contato is not None:
        filtro |= Q(contato=contato)
    if filtro:
        for c in Conversa.objects.filter(filtro, empresa=empresa, canal__in=["messenger", "instagram", "telegram"])[:10]:
            saida.append({"canal": c.canal, "rotulo": c.get_canal_display(), "nome": c.nome, "destino": c.email or "",
                          "url": f"/admin/conversas?c={c.id}#fim"})
    return saida
