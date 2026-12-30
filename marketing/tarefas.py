"""Trabalhos em segundo plano do Marketing."""

import logging
import smtplib
from datetime import timedelta

from django.db import IntegrityError
from django.db.models import Q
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
        if c.tem_ab and not c.ab_vencedor:
            from marketing import ab

            pendentes = ab.separar_amostra(c, pendentes)
        envio.agendar_lotes(c.empresa, pendentes)
        if not pendentes:
            Campanha.objects.filter(pk=c.pk).update(status=StatusCampanha.ENVIADA, concluida_em=timezone.now())
        return {"destinatarios": len(lista)}


@tarefa("marketing.decidir_ab", modulo="marketing", max_tentativas=3)
def decidir_ab(trabalho, campanha_id):
    from marketing import ab

    c = Campanha.objects.filter(pk=campanha_id, empresa=trabalho.empresa).select_related("empresa").first()
    if c is None:
        return {"vencedor": ""}
    return {"vencedor": ab.decidir(c)}


def _fechar_campanhas(ids):
    for cid in set(i for i in ids if i):
        if not Envio.objects.filter(campanha_id=cid, estado=EstadoEnvio.FILA).exists():
            Campanha.objects.filter(pk=cid, status=StatusCampanha.ENVIANDO).update(
                status=StatusCampanha.ENVIADA, concluida_em=timezone.now())


@tarefa("marketing.enviar_lote", modulo="marketing", max_tentativas=4)
def enviar_lote(trabalho, envio_ids):
    from integracoes.microsoft import ErroMicrosoft

    lista = list(Envio.objects.filter(id__in=envio_ids, estado=EstadoEnvio.FILA)
                 .select_related("empresa", "campanha", "contato", "pessoa__organizacao", "remetente",
                                 "inscricao__cadencia", "em_resposta_a"))
    if not lista:
        return {"enviados": 0}
    empresa = lista[0].empresa
    config = envio.config_de(empresa)
    precisa_smtp = config is None or any(envio.canal(e, config) != "microsoft365" for e in lista)
    con = None
    try:
        if config is None:
            raise envio.EnvioNaoConfigurado("Envio de e-mail não configurado na empresa.")
        if precisa_smtp:
            con = envio.conexao(empresa, config)
    except (envio.EnvioNaoConfigurado, CofreIlegivel) as erro:
        Envio.objects.filter(id__in=[e.id for e in lista]).update(estado=EstadoEnvio.FALHOU, erro=str(erro))
        _fechar_campanhas([e.campanha_id for e in lista])
        raise Desistir(str(erro)) from erro
    if con is not None:
        con.open()  # se o servidor estiver fora, a fila tenta o lote inteiro de novo
    enviados = 0
    from marketing import verificacao

    try:
        for e in lista:
            r = verificacao.verificar(empresa, e.email, profunda=True, smtp=bool(e.inscricao_id))
            if not verificacao.pode_enviar(empresa, r, config):
                e.estado, e.erro = EstadoEnvio.INVALIDO, f"Verificação prévia: {verificacao.explicar(r)}"[:1000]
                e.save(update_fields=["estado", "erro"])
                if e.inscricao_id:
                    cadencias.sair(e.inscricao, f"E-mail inválido: {r.motivo}"[:120])
                continue
            try:
                enviados += envio.enviar(e, conexao_aberta=con if envio.canal(e, config) != "microsoft365" else None)
            except ErroMicrosoft as erro:
                if erro.temporario:
                    raise  # a fila tenta de novo (os já enviados não saem duas vezes: estado mudou)
                e.estado, e.erro = EstadoEnvio.FALHOU, str(erro)[:1000]
                e.save(update_fields=["estado", "erro"])
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, smtplib.SMTPSenderRefused, ValueError) as erro:
                e.estado, e.erro = EstadoEnvio.FALHOU, str(erro)[:1000]
                e.save(update_fields=["estado", "erro"])
    finally:
        if con is not None:
            con.close()
    _fechar_campanhas([e.campanha_id for e in lista])
    return {"enviados": enviados}


@tarefa("marketing.verificar_email", modulo="marketing", max_tentativas=2)
def verificar_email(trabalho, email):
    from marketing import verificacao

    r = verificacao.verificar(trabalho.empresa, email, profunda=True)
    return {"situacao": r.situacao, "motivo": r.motivo}


@periodica("marketing.reavaliar_alertas", a_cada=timedelta(hours=1), modulo=None)
def reavaliar_alertas(trabalho):
    """Tira a tarja "Sem e-mail para marketing" de quem ganhou um e-mail que funciona."""
    from marketing import alertas
    from marketing.models import ConfigEnvio

    return {"liberados": sum(alertas.reavaliar(c.empresa) for c in ConfigEnvio.objects.select_related("empresa"))}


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


@periodica("marketing.ler_caixas", a_cada=timedelta(minutes=5), modulo=None)
def ler_caixas(trabalho):
    """Agenda a leitura das caixas: a de cada vendedor no Microsoft 365 e a IMAP da empresa."""
    from integracoes import cofre, microsoft
    from marketing.models import CaixaEnvio, ConfigEnvio
    from nucleo.modulos import ligado

    n = 0
    recente = timezone.now() - timedelta(days=60)
    for config in ConfigEnvio.objects.select_related("empresa"):
        empresa = config.empresa
        if not ligado(empresa, "marketing") or config.provedor == "teste":
            continue
        if config.canal_cadencias == "microsoft365" and microsoft.configurado(empresa):
            caixas = set(Envio.objects.filter(empresa=empresa, enviado_em__gte=recente).exclude(caixa="")
                         .values_list("caixa", flat=True).distinct())
            # e as caixas que o dono pediu para sincronizar com Conversas
            for c in CaixaEnvio.objects.filter(empresa=empresa).filter(Q(email__in=caixas) | Q(sincronizar=True)):
                enfileirar("marketing.ler_caixa", empresa=empresa, chave=f"ler-caixa:{c.id}", caixa_id=c.id)
                n += 1
        if cofre.ler(empresa, "email.imap"):
            enfileirar("marketing.ler_imap", empresa=empresa, chave=f"ler-imap:{empresa.pk}")
            n += 1
        # caixas próprias dos usuários (Gmail, Hostgator, UOL...)
        from integracoes.models import ContaEmail

        for conta in ContaEmail.objects.filter(empresa=empresa, ativa=True, ler_respostas=True).exclude(imap_host=""):
            enfileirar("marketing.ler_conta", empresa=empresa, chave=f"ler-conta:{conta.id}", conta_id=conta.id)
            n += 1
    return {"leituras": n}


@tarefa("marketing.ler_conta", modulo="marketing", max_tentativas=2)
def ler_conta(trabalho, conta_id):
    import imaplib

    from django.utils import timezone

    from integracoes import contas
    from integracoes.models import ContaEmail
    from marketing.caixa_entrada import ler_imap as ler

    conta = ContaEmail.objects.filter(empresa=trabalho.empresa, id=conta_id, ativa=True).first()
    if conta is None:
        return {"processadas": 0}
    try:
        n = ler(trabalho.empresa, contas.dados_imap(conta), conta.email.lower())
    except (imaplib.IMAP4.error, OSError) as e:
        conta.erro = f"Leitura (IMAP): {str(e)[:200] or type(e).__name__}"
        conta.save(update_fields=["erro"])
        raise Desistir(conta.erro)
    conta.ultima_leitura_em, conta.erro = timezone.now(), ""
    conta.save(update_fields=["ultima_leitura_em", "erro"])
    return {"processadas": n}


@tarefa("marketing.ler_caixa", modulo="marketing", max_tentativas=3)
def ler_caixa(trabalho, caixa_id):
    from marketing.caixa_entrada import ler_microsoft
    from marketing.models import CaixaEnvio

    c = CaixaEnvio.objects.select_related("empresa").filter(pk=caixa_id).first()
    return {"processadas": ler_microsoft(c.empresa, c) if c else 0}


@tarefa("marketing.ler_imap", modulo="marketing", max_tentativas=3)
def ler_imap(trabalho):
    from integracoes import cofre
    from marketing.caixa_entrada import ler_imap as ler

    empresa = trabalho.empresa
    dados = cofre.ler(empresa, "email.imap") or {}
    if not dados.get("host"):
        raise Desistir("IMAP não configurado")
    return {"processadas": ler(empresa, dados, normalizar_caixa(dados))}


def normalizar_caixa(dados):
    return (dados.get("usuario") or "").strip().lower()


@tarefa("marketing.publicar_post", modulo="marketing", max_tentativas=3, prioridade=40)
def publicar_post(trabalho, post_id):
    """Publica o post na hora marcada; com o Instagram processando, volta a conferir em 30 s."""
    from django.db import transaction

    from marketing import redes
    from marketing.models import Post

    with transaction.atomic():
        post = Post.objects.select_for_update(skip_locked=True).select_related("empresa").filter(pk=post_id).first()
        if post is None:
            return {"ok": False, "motivo": "ocupado ou apagado"}
        resultado = redes.publicar(post)
    if resultado == "esperar":
        quando = timezone.now() + timedelta(seconds=redes.ESPERA_IG)
        enfileirar("marketing.publicar_post", empresa=post.empresa, executar_em=quando,
                   chave=f"post:{post.id}:espera:{int(quando.timestamp())}", post_id=post.id)
    return {"resultado": resultado}


@periodica("marketing.pontuacao", a_cada=timedelta(hours=1), modulo=None)
def pontuar_leads(trabalho):
    from marketing.pontuacao import recalcular
    from nucleo.models import Empresa
    from nucleo.modulos import ligado

    n = 0
    for empresa in Empresa.objects.filter(ativo=True):
        if ligado(empresa, "marketing"):
            n += recalcular(empresa)["ficaram_quentes"]
    return {"ficaram_quentes": n}
