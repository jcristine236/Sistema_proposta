"""Reações do Comercial a eventos da plataforma e o que ele fornece aos outros módulos."""

from comercial.models import Negocio
from nucleo.eventos import escutar, fornecer


@fornecer("comercial.registro", modulo="comercial")
def registro(empresa, registro_id):
    """Dados de um negócio para a Agenda (tarefas/compromissos ligados a ele)."""
    n = Negocio.objects.filter(id=registro_id, empresa=empresa, excluido_em__isnull=True).first()
    if n is None:
        return {}
    return {"titulo": n.titulo, "contato_id": n.contato_id, "pessoa_id": n.pessoa_id,
            "link": f"/admin/comercial/negocios/{n.id}"}


@escutar("agenda.atividade", modulo="comercial")
def atividade_no_negocio(empresa, modulo, registro_id, **_):
    if modulo == "comercial":
        from comercial.servicos import tocar

        tocar(registro_id)


@escutar("contatos.mesclado", modulo="comercial")
def contato_mesclado(empresa, tipo, principal_id, mesclados, **_):
    campo = "pessoa_id" if tipo == "pessoa" else "contato_id"
    Negocio.objects.filter(empresa=empresa, **{f"{campo}__in": mesclados}).update(**{campo: principal_id})


@fornecer("comercial.alertas", modulo="comercial")
def alertas(empresa, usuario):
    """Para o Meu dia: negócios do usuário esfriando e sem próxima ação."""
    from comercial.models import Status
    from comercial.servicos import com_sinais, q_esfriando

    meus = Negocio.objects.filter(empresa=empresa, responsavel=usuario, status=Status.ABERTO, excluido_em__isnull=True)
    esfriando = list(meus.filter(q_esfriando()).select_related("etapa", "contato")[:10])
    sem_acao = list(com_sinais(meus).filter(tem_proxima=False, atrasada=False).select_related("etapa", "contato")
                    .order_by("ultima_atividade_em")[:10])
    return {"esfriando": esfriando, "sem_acao": sem_acao}


# ---- Propostas -> negócio ------------------------------------------------------------
# A proposta carrega `negocio_id` (de onde saiu ou o único negócio aberto do cliente).
# O Comercial reage: guarda a proposta no negócio, avança a etapa, cria a próxima ação
# e marca ganho no aceite. A recusa não perde o negócio sozinha: vira tarefa para o
# vendedor (dá para mandar outra versão).

@fornecer("comercial.negocio_do_contato", modulo="comercial")
def negocio_do_contato(empresa, contato_id):
    from comercial.models import Status

    ids = list(Negocio.objects.filter(empresa=empresa, contato_id=contato_id, status=Status.ABERTO,
                                      excluido_em__isnull=True).values_list("id", flat=True)[:2])
    return ids[0] if len(ids) == 1 else None


@fornecer("comercial.negocios_dos_contatos", modulo="comercial")
def negocios_dos_contatos(empresa, ids):
    """Para relatórios de outros setores: {contato_id: {"negocios", "ganhos", "valor_ganho"}}."""
    from decimal import Decimal

    from comercial.models import Negocio, Status

    saida = {}
    for cid, status, mensal, unico in (Negocio.objects.filter(empresa=empresa, contato_id__in=list(ids),
                                                              excluido_em__isnull=True)
                                       .values_list("contato_id", "status", "valor_mensal", "valor_unico")):
        x = saida.setdefault(cid, {"negocios": 0, "ganhos": 0, "valor_ganho": Decimal("0")})
        x["negocios"] += 1
        if status == Status.GANHO:
            x["ganhos"] += 1
            x["valor_ganho"] += mensal + unico
    return saida


@fornecer("comercial.para_funil", modulo="comercial")
def para_funil(empresa, contato_id, funil: str, origem: str = "") -> bool:
    """Leva o negócio aberto do contato para a primeira etapa do funil com esse nome (ex.: Follow-up).
    Não faz nada se o contato não tem um negócio aberto só, se o funil não existe ou se já está nele."""
    from comercial.models import Etapa, TipoEtapa
    from comercial.servicos import MovimentoInvalido, mover

    nid = negocio_do_contato(empresa, contato_id)
    n = Negocio.objects.select_related("funil", "etapa").filter(id=nid, empresa=empresa).first() if nid else None
    if n is None or n.funil.nome.strip().lower() == funil.strip().lower():
        return False
    etapa = (Etapa.objects.filter(funil__empresa=empresa, funil__nome__iexact=funil.strip(), tipo=TipoEtapa.ABERTA)
             .order_by("ordem").first())
    if etapa is None:
        return False
    try:
        return mover(n, etapa, origem_evento=origem or None)
    except MovimentoInvalido:
        return False


def _negocio(empresa, negocio_id):
    if not negocio_id:
        return None
    return (Negocio.objects.select_related("etapa", "empresa").filter(id=negocio_id, empresa=empresa,
                                                                       excluido_em__isnull=True).first())


def _tarefa(n, titulo: str, tipo: str = "ligar"):
    """Próxima ação para o responsável, para hoje (sem repetir uma igual em aberto)."""
    from django.utils import timezone

    from agenda.models import Tarefa

    base = Tarefa.objects.filter(empresa=n.empresa, modulo="comercial", registro_id=n.id, concluida_em__isnull=True)
    if base.filter(titulo=titulo[:200]).exists():
        return None
    return Tarefa.objects.create(empresa=n.empresa, titulo=titulo[:200], tipo=tipo, prazo=timezone.now(),
                                 responsavel_id=n.responsavel_id, contato_id=n.contato_id, pessoa_id=n.pessoa_id,
                                 modulo="comercial", registro_id=n.id)


def _avancar(n, gatilho: str, origem: str):
    """Leva o negócio à etapa com este gatilho, só se ela estiver à frente da atual."""
    from comercial.models import Etapa, Status, TipoEtapa
    from comercial.servicos import MovimentoInvalido, mover

    if n.status != Status.ABERTO:
        return
    alvo = (Etapa.objects.select_related("funil").filter(funil_id=n.funil_id, gatilho=gatilho, tipo=TipoEtapa.ABERTA)
            .order_by("ordem").first())
    if alvo is None or alvo.ordem <= n.etapa.ordem:
        return
    try:
        mover(n, alvo, origem_evento=origem)
    except MovimentoInvalido as e:
        _tarefa(n, f"Mover para “{alvo.nome}”: {e}", "outro")


def _valores_da_proposta(n, valor_mensal, valor_unico):
    """Sem itens próprios, o valor do negócio passa a ser o da proposta."""
    if n.itens.exists() or (valor_mensal is None and valor_unico is None):
        return
    n.valor_mensal, n.valor_unico = valor_mensal or 0, valor_unico or 0
    Negocio.objects.filter(id=n.id).update(valor_mensal=n.valor_mensal, valor_unico=n.valor_unico)


@escutar("propostas.criada", modulo="comercial")
def proposta_criada(empresa, negocio_id, proposta_id, valor_mensal=None, valor_unico=None, **_):
    n = _negocio(empresa, negocio_id)
    if n is None:
        return
    from django.utils import timezone

    Negocio.objects.filter(id=n.id).update(proposta_id=proposta_id, ultima_atividade_em=timezone.now())
    n.proposta_id = proposta_id
    _valores_da_proposta(n, valor_mensal, valor_unico)
    _avancar(n, "proposta_enviada", "proposta enviada")


@escutar("propostas.editada", modulo="comercial")
def proposta_editada(empresa, negocio_id, proposta_id, valor_mensal=None, valor_unico=None, **_):
    n = _negocio(empresa, negocio_id)
    if n is not None and n.proposta_id == proposta_id:
        _valores_da_proposta(n, valor_mensal, valor_unico)


@escutar("propostas.aberta", modulo="comercial")
def proposta_aberta(empresa, negocio_id, codigo, cliente, **_):
    n = _negocio(empresa, negocio_id)
    if n is None:
        return
    from comercial.servicos import tocar

    tocar(n.id)
    _tarefa(n, f"Ligar para {cliente}: abriu a proposta {codigo}")
    _avancar(n, "proposta_aberta", "cliente abriu a proposta")


@escutar("propostas.reaberta", modulo="comercial")
@escutar("propostas.contrato_assinado", modulo="comercial")
def proposta_movimento(empresa, negocio_id, **_):
    from comercial.servicos import tocar

    if _negocio(empresa, negocio_id) is not None:
        tocar(negocio_id)


@escutar("propostas.comentario", modulo="comercial")
def proposta_comentada(empresa, negocio_id, codigo, **_):
    n = _negocio(empresa, negocio_id)
    if n is None:
        return
    from comercial.servicos import tocar

    tocar(n.id)
    _tarefa(n, f"Responder o comentário na proposta {codigo}", "email")


@escutar("propostas.aceita", modulo="comercial")
def proposta_aceita(empresa, negocio_id, codigo, valor_mensal=None, valor_unico=None, **_):
    n = _negocio(empresa, negocio_id)
    if n is None:
        return
    from comercial.models import Etapa, Status, TipoEtapa
    from comercial.servicos import MovimentoInvalido, mover

    if n.status != Status.ABERTO:
        return
    _valores_da_proposta(n, valor_mensal, valor_unico)
    ganho = Etapa.objects.select_related("funil").filter(funil_id=n.funil_id, tipo=TipoEtapa.GANHO).order_by("ordem").first()
    if ganho is None:
        _tarefa(n, f"Proposta {codigo} aceita: marcar o negócio como ganho", "outro")
        return
    try:
        mover(n, ganho, origem_evento=f"proposta {codigo} aceita")
    except MovimentoInvalido as e:
        _tarefa(n, f"Proposta {codigo} aceita: {e}", "outro")


@escutar("propostas.recusada", modulo="comercial")
def proposta_recusada(empresa, negocio_id, codigo, dados=None, **_):
    n = _negocio(empresa, negocio_id)
    if n is None:
        return
    from comercial.servicos import tocar

    tocar(n.id)
    motivo = (dados or {}).get("motivo")
    _tarefa(n, f"Proposta {codigo} recusada{f' ({motivo})' if motivo else ''}: entender e decidir o próximo passo")


@fornecer("comercial.criar_negocio", modulo="comercial")
def criar_negocio(empresa, contato, pessoa=None, responsavel=None, origem: str = "", usuario=None):
    """Lead qualificado vira negócio na primeira etapa do primeiro funil. Devolve o id ou None
    (se o contato já tem negócio aberto, devolve o dele)."""
    from comercial.models import Etapa, Status, TipoEtapa
    from comercial.servicos import garantir_inicio
    from contatos.servicos import registrar_atividade

    aberto = Negocio.objects.filter(empresa=empresa, contato=contato, status=Status.ABERTO,
                                    excluido_em__isnull=True).first()
    if aberto:
        return aberto.id
    funis = garantir_inicio(empresa)
    if not funis:
        return None
    etapa = Etapa.objects.filter(funil=funis[0], tipo=TipoEtapa.ABERTA).order_by("ordem").first()
    if etapa is None:
        return None
    primeiro = Negocio.objects.filter(etapa=etapa).order_by("posicao").first()
    n = Negocio.objects.create(empresa=empresa, funil=funis[0], etapa=etapa, titulo=contato.organizacao[:200],
                               contato=contato, pessoa=pessoa, responsavel=responsavel or usuario,
                               origem=(origem or "")[:60] or None, posicao=(primeiro.posicao - 1) if primeiro else 0)
    registrar_atividade(empresa, titulo=f"Negócio criado a partir do lead: {n.titulo} ({funis[0].nome} · {etapa.nome})",
                        tipo="negocio", modulo="comercial", contato_id=contato.id, pessoa_id=n.pessoa_id,
                        registro_id=n.id, autor=usuario, link=f"/admin/comercial/negocios/{n.id}")
    return n.id


# ---- Para o módulo Automações ------------------------------------------------------------

def _dados_negocio(n) -> dict:
    return {"negocio_id": n.id, "titulo": n.titulo, "contato_id": n.contato_id, "pessoa_id": n.pessoa_id,
            "responsavel_id": n.responsavel_id, "funil_id": n.funil_id, "etapa_id": n.etapa_id,
            "etapa": n.etapa.nome, "valor": float(n.valor_mensal + n.valor_unico), "status": n.status,
            "link": f"/admin/comercial/negocios/{n.id}"}


@fornecer("comercial.negocio", modulo="comercial")
def negocio_dados(empresa, negocio_id):
    n = Negocio.objects.select_related("etapa").filter(id=negocio_id, empresa=empresa, excluido_em__isnull=True).first()
    return _dados_negocio(n) if n else {}


@fornecer("comercial.etapas", modulo="comercial")
def etapas(empresa):
    """[{funil_id, funil, etapas: [{id, nome, tipo}]}] para montar regras."""
    from comercial.models import Funil

    return [{"funil_id": f.id, "funil": f.nome, "etapas": [{"id": e.id, "nome": e.nome, "tipo": e.tipo}
                                                          for e in f.etapas.order_by("ordem")]}
            for f in Funil.objects.filter(empresa=empresa).order_by("ordem", "nome")]


@fornecer("comercial.mover_negocio", modulo="comercial")
def mover_negocio(empresa, negocio_id, etapa_id, origem=""):
    from comercial.models import Etapa
    from comercial.servicos import MovimentoInvalido, mover

    n = _negocio(empresa, negocio_id)
    e = Etapa.objects.filter(id=etapa_id, funil__empresa=empresa).first() if n else None
    if n is None or e is None or n.etapa_id == e.id:
        return False
    try:
        return mover(n, e, motivo="Automação" if e.tipo == "perdido" else None, origem_evento=origem or None)
    except MovimentoInvalido:
        return False


def _abertos(empresa, funil_id=None, etapa_id=None):
    from comercial.models import Status

    qs = Negocio.objects.select_related("etapa").filter(empresa=empresa, status=Status.ABERTO, excluido_em__isnull=True)
    if funil_id:
        qs = qs.filter(funil_id=funil_id)
    if etapa_id:
        qs = qs.filter(etapa_id=etapa_id)
    return qs


@fornecer("comercial.negocios_parados", modulo="comercial")
def negocios_parados(empresa, dias, funil_id=None, etapa_id=None, limite=500):
    """Abertos sem atividade há `dias` dias. A chave muda a cada nova parada (não repete o aviso)."""
    from datetime import timedelta

    from django.utils import timezone

    corte = timezone.now() - timedelta(days=dias)
    saida = []
    for n in _abertos(empresa, funil_id, etapa_id).filter(ultima_atividade_em__lt=corte)[:limite]:
        saida.append({**_dados_negocio(n), "chave": f"{n.id}:{int(n.ultima_atividade_em.timestamp())}"})
    return saida


@fornecer("comercial.fechamento_proximo", modulo="comercial")
def fechamento_proximo(empresa, dias, funil_id=None, etapa_id=None, limite=500):
    from datetime import timedelta

    from django.utils import timezone

    hoje = timezone.localdate()
    saida = []
    for n in _abertos(empresa, funil_id, etapa_id).filter(previsao_fechamento__gte=hoje,
                                                          previsao_fechamento__lte=hoje + timedelta(days=dias))[:limite]:
        saida.append({**_dados_negocio(n), "chave": f"{n.id}:{n.previsao_fechamento.isoformat()}",
                      "prazo": n.previsao_fechamento.strftime("%d/%m/%Y")})
    return saida


@fornecer("comercial.contatos_clientes", modulo="comercial")
def contatos_clientes(empresa, contato_ids=None, pessoa_ids=None):
    """Ids (contato e pessoa) com algum negócio ganho."""
    from django.db.models import Q

    from comercial.models import Status

    q = Q(pk__in=[])
    if contato_ids:
        q |= Q(contato_id__in=list(contato_ids))
    if pessoa_ids:
        q |= Q(pessoa_id__in=list(pessoa_ids))
    ids = set()
    for c, p in Negocio.objects.filter(q, empresa=empresa, status=Status.GANHO, excluido_em__isnull=True).values_list(
            "contato_id", "pessoa_id"):
        ids.update(x for x in (c, p) if x)
    return ids


@fornecer("comercial.negocios_periodo", modulo="comercial")
def negocios_periodo(empresa, desde, ate=None):
    """Para o retorno do Marketing: negócios criados no período, com o contato e a pessoa ligados."""
    from comercial.models import Negocio

    qs = Negocio.objects.filter(empresa=empresa, excluido_em__isnull=True, criado_em__gte=desde)
    if ate is not None:
        qs = qs.filter(criado_em__lt=ate)
    return [{"id": n.id, "titulo": n.titulo, "contato_id": n.contato_id, "pessoa_id": n.pessoa_id,
             "status": n.status, "valor": float(n.valor_mensal + n.valor_unico), "valor_mensal": float(n.valor_mensal),
             "valor_unico": float(n.valor_unico), "criado_em": n.criado_em, "fechado_em": n.fechado_em,
             "origem": n.origem or ""}
            for n in qs.only("id", "titulo", "contato_id", "pessoa_id", "status", "valor_mensal", "valor_unico",
                             "criado_em", "fechado_em", "origem")[:20000]]
