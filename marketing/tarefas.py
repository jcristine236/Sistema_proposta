"""Trabalhos em segundo plano do Marketing."""

import logging
import smtplib
from datetime import timedelta

from django.db import IntegrityError
from django.utils import timezone

from fila.tarefas import Desistir, enfileirar, periodica, tarefa
from integracoes.cofre import CofreIlegivel
from marketing import cadencias, envio
from marketing.models import Campanha, Envio, EstadoEnvio, StatusCampanha

log = logging.getLogger("marketing")


@tarefa("marketing.disparar_campanha", modulo="marketing", max_tentativas=3)
def disparar_campanha(trabalho, campanha_id):
    c = Campanha.objects.filter(pk=campanha_id).select_related("empresa").first()
    if c is None or c.status not in (StatusCampanha.AGENDADA, StatusCampanha.ENVIANDO):
        raise Desistir("campanha não está pronta para envio")
    if envio.config_de(c.empresa) is None:
        raise Desistir("envio de e-mail não configurado na empresa")
    if c.status == StatusCampanha.AGENDADA:
        Campanha.objects.filter(pk=c.pk).update(status=StatusCampanha.ENVIANDO, iniciada_em=timezone.now())
        lista = envio.destinatarios(c.empresa, c.publico or {})
        novos = []
        for d in lista:
            try:
                novos.append(Envio.objects.create(empresa=c.empresa, campanha=c, contato_id=d["contato_id"],
                                                  pessoa_id=d["pessoa_id"], email=d["email"], nome=d["nome"][:200],
                                                  remetente=c.criado_por, token=envio.novo_token()))
            except IntegrityError:  # já criado numa tentativa anterior
                pass
        pendentes = list(Envio.objects.filter(campanha=c, estado=EstadoEnvio.FILA))
        envio.agendar_lotes(c.empresa, pendentes)
        if not pendentes:
            Campanha.objects.filter(pk=c.pk).update(status=StatusCampanha.ENVIADA, concluida_em=timezone.now())
        return {"destinatarios": len(lista)}


def _fechar_campanhas(ids):
    for cid in set(i for i in ids if i):
        if not Envio.objects.filter(campanha_id=cid, estado=EstadoEnvio.FILA).exists():
            Campanha.objects.filter(pk=cid, status=StatusCampanha.ENVIANDO).update(
                status=StatusCampanha.ENVIADA, concluida_em=timezone.now())


@tarefa("marketing.enviar_lote", modulo="marketing", max_tentativas=4)
def enviar_lote(trabalho, envio_ids):
    lista = list(Envio.objects.filter(id__in=envio_ids, estado=EstadoEnvio.FILA)
                 .select_related("empresa", "campanha", "contato", "pessoa__organizacao", "remetente"))
    if not lista:
        return {"enviados": 0}
    empresa = lista[0].empresa
    config = envio.config_de(empresa)
    try:
        if config is None:
            raise envio.EnvioNaoConfigurado("Envio de e-mail não configurado na empresa.")
        con = envio.conexao(empresa, config)
    except (envio.EnvioNaoConfigurado, CofreIlegivel) as erro:
        Envio.objects.filter(id__in=[e.id for e in lista]).update(estado=EstadoEnvio.FALHOU, erro=str(erro))
        _fechar_campanhas([e.campanha_id for e in lista])
        raise Desistir(str(erro)) from erro
    con.open()  # se o servidor estiver fora, a fila tenta o lote inteiro de novo
    enviados = 0
    try:
        for e in lista:
            try:
                enviados += envio.enviar(e, conexao_aberta=con)
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, smtplib.SMTPSenderRefused, ValueError) as erro:
                e.estado, e.erro = EstadoEnvio.FALHOU, str(erro)[:1000]
                e.save(update_fields=["estado", "erro"])
    finally:
        con.close()
    _fechar_campanhas([e.campanha_id for e in lista])
    return {"enviados": enviados}


@periodica("marketing.campanhas_agendadas", a_cada=timedelta(minutes=1), modulo=None)
def campanhas_agendadas(trabalho):
    n = 0
    for c in Campanha.objects.filter(status=StatusCampanha.AGENDADA, agendada_para__lte=timezone.now()):
        enfileirar("marketing.disparar_campanha", empresa=c.empresa, chave=f"campanha:{c.id}", campanha_id=c.id)
        n += 1
    return {"campanhas": n}


@periodica("marketing.cadencias", a_cada=timedelta(minutes=1), modulo=None)
def avancar_cadencias(trabalho):
    return {"passos": cadencias.avancar()}
