"""Cadências: sequência de passos (e-mail, tarefa) com intervalos, horário comercial e saída
automática quando o contato responde, ganha/perde o negócio, aceita a proposta ou se descadastra."""

from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from contatos.servicos import registrar_atividade
from marketing.envio import email_valido, normalizar, novo_token, suprimidos
from marketing.models import Cadencia, Envio, EstadoInscricao, Inscricao, TipoPasso

SAIDAS = {
    "respondeu": "Respondeu o e-mail",
    "proposta_aceita": "Aceitou uma proposta",
    "negocio_ganho": "Negócio ganho",
    "negocio_perdido": "Negócio perdido",
}
SAIDAS_PADRAO = {"respondeu": True, "proposta_aceita": True, "negocio_ganho": True, "negocio_perdido": True}


def ajustar(quando: datetime, cad: Cadencia) -> datetime:
    """Leva o horário para dentro da janela da cadência (dias úteis, hora início/fim)."""
    local = timezone.localtime(quando)
    inicio = time(min(cad.hora_inicio, 23))
    # hora_fim 24 = até meia-noite (sem limite no fim do dia)
    fim = None if cad.hora_fim >= 24 else time(min(max(cad.hora_fim, cad.hora_inicio + 1), 23))
    for _ in range(10):
        if cad.dias_uteis and local.weekday() >= 5:
            local = timezone.make_aware(datetime.combine(local.date() + timedelta(days=7 - local.weekday()), inicio))
            continue
        if local.time() < inicio:
            local = timezone.make_aware(datetime.combine(local.date(), inicio))
        elif fim is not None and local.time() >= fim:
            local = timezone.make_aware(datetime.combine(local.date() + timedelta(days=1), inicio))
            continue
        break
    return local


PUBLICOS = {"prospeccao": "Prospecção (cliente fica de fora)", "clientes": "Clientes (só quem já é cliente)",
            "todos": "Todos"}


def eh_cliente(empresa, contato=None, pessoa=None, regras=None) -> bool:
    """Já é cliente: negócio ganho, proposta aceita ou etiqueta de cliente (na empresa ou na pessoa)."""
    from nucleo.eventos import consultar

    regras = regras or consultar("automacoes.protecao", empresa, padrao={"proteger": True, "etiquetas": ["cliente"]})
    cids = [contato.id] if contato else []
    pids = [pessoa.id] if pessoa else []
    for fonte in ("comercial.contatos_clientes", "propostas.contatos_clientes"):
        if consultar(fonte, empresa, padrao=set(), contato_ids=cids, pessoa_ids=pids):
            return True
    nomes = {e.lower() for e in regras.get("etiquetas") or []}
    for alvo in (contato, pessoa):
        if alvo is not None and nomes and any(e.nome.lower() in nomes for e in alvo.etiquetas.all()):
            return True
    return False


def conferir_publico(cadencia: Cadencia, contato=None, pessoa=None) -> str:
    """Motivo para não inscrever pelo público da cadência ("" = pode)."""
    from nucleo.eventos import consultar

    publico = cadencia.publico or "prospeccao"
    if publico == "todos" or (contato is None and pessoa is None):
        return ""
    regras = consultar("automacoes.protecao", cadencia.empresa, padrao={"proteger": True, "etiquetas": ["cliente"]})
    if not regras.get("proteger"):
        return ""
    cliente = eh_cliente(cadencia.empresa, contato, pessoa, regras)
    nome = pessoa.nome if pessoa else contato.organizacao
    if publico == "prospeccao" and cliente:
        return f"{nome} já é cliente: use uma cadência para clientes (proteção de clientes)."
    if publico == "clientes" and not cliente:
        return f"{nome} ainda não é cliente: esta cadência é só para clientes."
    return ""


def inscrever(cadencia: Cadencia, *, contato=None, pessoa=None, responsavel=None) -> tuple[Inscricao | None, str]:
    """Inscreve um contato (ou pessoa). Devolve (inscrição, problema)."""
    if not cadencia.ativa:
        return None, "Cadência pausada."
    passos = list(cadencia.passos.all())
    if not passos:
        return None, "A cadência ainda não tem passos."
    if pessoa is not None and contato is None:
        contato = pessoa.organizacao
    problema = conferir_publico(cadencia, contato, pessoa)
    if problema:
        return None, problema
    email = normalizar(pessoa.email if pessoa else contato.email if contato else "")
    nome = pessoa.nome if pessoa else (contato.responsavel or contato.organizacao) if contato else ""
    if any(p.tipo == TipoPasso.EMAIL for p in passos) and not email_valido(email):
        return None, f"{nome or 'Contato'} sem e-mail válido."
    if email and email in suprimidos(cadencia.empresa):
        return None, f"{nome} pediu para não receber e-mails (ou o e-mail voltou antes)."
    tem_email = email and any(p.tipo == TipoPasso.EMAIL for p in passos)
    if tem_email:
        from marketing import verificacao

        r = verificacao.verificar(cadencia.empresa, email)
        if not verificacao.pode_enviar(cadencia.empresa, r):
            return None, f"{nome} ({email}): {verificacao.explicar(r)}"
    try:
        with transaction.atomic():
            i = Inscricao.objects.create(
                empresa=cadencia.empresa, cadencia=cadencia, contato=contato, pessoa=pessoa, email=email,
                nome=nome[:200], responsavel=responsavel,
                proximo_em=ajustar(timezone.now() + timedelta(days=passos[0].espera_dias), cadencia))
    except IntegrityError:
        return None, f"{nome} já está nesta cadência."
    registrar_atividade(cadencia.empresa, titulo=f"Entrou na cadência “{cadencia.nome}”", tipo="cadencia",
                        modulo="marketing", contato_id=contato.id if contato else None,
                        pessoa_id=pessoa.id if pessoa else None, autor=responsavel, registro_id=i.id,
                        link=f"/admin/marketing/cadencias/{cadencia.id}")
    if tem_email:  # verificação completa em segundo plano, antes do primeiro e-mail
        from fila.tarefas import enfileirar

        enfileirar("marketing.verificar_email", empresa=cadencia.empresa, chave=f"verificar:{cadencia.empresa.pk}:{email}",
                   email=email)
    return i, ""


def _email_ok(i: Inscricao) -> bool:
    """Verificação prévia (a guardada ou a básica): e-mail que voltaria tira o contato da cadência."""
    from marketing import verificacao

    r = verificacao.verificar(i.empresa, i.email)
    if verificacao.pode_enviar(i.empresa, r):
        return True
    sair(i, f"E-mail inválido: {r.motivo}"[:120])
    return False


def sair(inscricao: Inscricao, motivo: str, estado=EstadoInscricao.SAIU) -> bool:
    if inscricao.estado not in (EstadoInscricao.ATIVA, EstadoInscricao.PAUSADA):
        return False
    inscricao.estado, inscricao.motivo_saida, inscricao.proximo_em = estado, motivo[:120], None
    inscricao.save(update_fields=["estado", "motivo_saida", "proximo_em", "atualizado_em"])
    registrar_atividade(inscricao.empresa, titulo=f"Saiu da cadência “{inscricao.cadencia.nome}”: {motivo}",
                        tipo="cadencia", modulo="marketing", contato_id=inscricao.contato_id,
                        pessoa_id=inscricao.pessoa_id, registro_id=inscricao.id)
    return True


def sair_por_evento(empresa, chave: str, *, contato_id=None, pessoa_id=None, email=None) -> int:
    """Tira das cadências (que pedem isso) as inscrições ativas desse contato."""
    from django.db.models import Q

    filtro = Q()
    if pessoa_id:
        filtro |= Q(pessoa_id=pessoa_id)
    if contato_id:
        filtro |= Q(contato_id=contato_id)
    if email:
        filtro |= Q(email=normalizar(email))
    if not filtro:
        return 0
    n = 0
    for i in Inscricao.objects.filter(filtro, empresa=empresa, estado__in=[EstadoInscricao.ATIVA, EstadoInscricao.PAUSADA]) \
            .select_related("cadencia"):
        if chave == "descadastro" or {**SAIDAS_PADRAO, **(i.cadencia.sair_quando or {})}.get(chave):
            n += sair(i, SAIDAS.get(chave, "Pediu para não receber e-mails"))
    return n


def executar_passo(i: Inscricao) -> str:
    """Executa o passo da vez e agenda o próximo. Devolve o que fez (para o registro)."""
    from agenda.models import Tarefa

    cad = i.cadencia
    passos = list(cad.passos.all())
    if i.passo_atual >= len(passos):
        sair(i, "Todos os passos concluídos", EstadoInscricao.CONCLUIDA)
        return "concluída"
    p = passos[i.passo_atual]
    feito = ""
    base_proximo = timezone.now()
    if p.tipo == TipoPasso.EMAIL:
        if p.modelo is None or not p.modelo.ativo:
            feito = "e-mail sem modelo: pulado"
        elif i.email in suprimidos(i.empresa):
            sair(i, "Pediu para não receber e-mails")
            return "descadastrado"
        elif not _email_ok(i):
            return "e-mail inválido"
        else:
            from fila.tarefas import enfileirar
            from marketing import ritmo
            from marketing.envio import caixa_da_cadencia, config_de

            config = config_de(i.empresa)
            caixa = caixa_da_cadencia(i.responsavel, config)
            quando = ritmo.reservar(i.empresa, caixa, cad, config) if caixa else timezone.now()
            if quando is None:  # caixa pausada por devoluções: espera, sem pular o passo
                i.proximo_em = ajustar(timezone.now() + timedelta(days=1), cad)
                i.save(update_fields=["proximo_em", "atualizado_em"])
                return "caixa pausada"
            anterior = None
            if p.mesma_conversa:
                anterior = Envio.objects.filter(inscricao=i, estado="enviado").order_by("-enviado_em").first() or \
                    Envio.objects.filter(inscricao=i).order_by("-criado_em").first()
            e = Envio.objects.create(empresa=i.empresa, inscricao=i, contato=i.contato, pessoa=i.pessoa, email=i.email,
                                     nome=i.nome, assunto=p.modelo.assunto, blocos=p.modelo.blocos,
                                     remetente=i.responsavel, token=novo_token(), enviar_em=quando,
                                     em_resposta_a=anterior)
            enfileirar("marketing.enviar_lote", empresa=i.empresa, executar_em=quando, envio_ids=[e.id])
            feito = f"e-mail “{p.modelo.assunto}”"
            base_proximo = quando
    elif p.tipo == TipoPasso.TAREFA:
        if i.responsavel is None:
            feito = "tarefa sem responsável: pulada"
        else:
            titulo = (p.tarefa_titulo or "Falar com {nome}").replace("{nome}", i.nome)
            Tarefa.objects.create(empresa=i.empresa, contato=i.contato, pessoa=i.pessoa, modulo="marketing",
                                  registro_id=i.id, responsavel=i.responsavel, titulo=titulo[:200],
                                  tipo=p.tarefa_tipo or "ligar", prazo=timezone.now(),
                                  notas=f"Passo {i.passo_atual + 1} da cadência “{cad.nome}”.")
            feito = f"tarefa “{titulo}”"
    i.passo_atual += 1
    if i.passo_atual >= len(passos):
        i.estado, i.proximo_em, i.motivo_saida = EstadoInscricao.CONCLUIDA, None, "Todos os passos concluídos"
    else:
        i.proximo_em = ajustar(max(base_proximo, timezone.now()) + timedelta(days=passos[i.passo_atual].espera_dias), cad)
    i.save(update_fields=["passo_atual", "proximo_em", "estado", "motivo_saida", "atualizado_em"])
    return feito


def avancar(limite: int = 200) -> int:
    """Executa os passos vencidos (chamado pela fila a cada minuto)."""
    agora = timezone.now()
    n = 0
    ids = list(Inscricao.objects.filter(estado=EstadoInscricao.ATIVA, proximo_em__lte=agora, cadencia__ativa=True)
               .order_by("proximo_em").values_list("id", flat=True)[:limite])
    for iid in ids:
        with transaction.atomic():
            i = (Inscricao.objects.select_for_update(skip_locked=True).select_related("cadencia", "empresa")
                 .filter(id=iid, estado=EstadoInscricao.ATIVA, proximo_em__lte=agora).first())
            if i is None:
                continue
            from nucleo.modulos import ligado

            if not ligado(i.empresa, "marketing"):
                continue
            # Fora da janela (ex.: virou fim de semana): só reagenda
            ajustado = ajustar(agora, i.cadencia)
            if ajustado > agora + timedelta(minutes=1):
                i.proximo_em = ajustado
                i.save(update_fields=["proximo_em"])
                continue
            executar_passo(i)
            n += 1
    return n
