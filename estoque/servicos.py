"""Operações de licenças. Nada é apagado: desativar, trocar e transferir só encerram/registram,
e tudo fica na auditoria (quem fez, quando)."""
from datetime import date

from django.core.exceptions import ValidationError
from django.db import transaction

from core.auditoria import registrar
from core.datas import hoje

from .models import Ativacao, Chave, Transferencia


def _travar(chave: Chave) -> Chave:
    return Chave.objects.select_for_update().get(pk=chave.pk)


@transaction.atomic
def transferir(chave: Chave, para, user=None, data: date | None = None, observacao: str = "") -> Transferencia:
    """Muda o dono da chave (ex.: do estoque da CADDI para o cliente que comprou)."""
    chave = _travar(chave)
    if chave.cliente_id == para.pk:
        raise ValidationError("A licença já pertence a este cliente.")
    if chave.ativacoes.filter(desativada_em__isnull=True).exclude(dispositivo__cliente=para).exists():
        raise ValidationError("A licença está ativa em dispositivos do cliente atual. Desative-a antes de transferir.")
    de = chave.cliente
    t = Transferencia.objects.create(chave=chave, de=de, para=para, data=data or hoje(), observacao=observacao,
                                     registrado_por=user)
    chave.cliente = para
    chave.save(update_fields=["cliente"])
    registrar(user, chave, "transferiu", f"de {de} para {para}" + (f" · {observacao}" if observacao else ""), cliente=para)
    registrar(user, chave, "transferiu", f"de {de} para {para}" + (f" · {observacao}" if observacao else ""), cliente=de,
              vincular=False)
    return t


@transaction.atomic
def ativar(chave: Chave, dispositivo, user=None, data: date | None = None, observacao: str = "") -> Ativacao:
    """Ativa a chave no dispositivo. Se a chave é de outro cliente (ex.: estoque da CADDI), ela é
    transferida para o cliente do dispositivo antes — e isso fica registrado."""
    chave = _travar(chave)
    if chave.invalida:
        raise ValidationError("Esta licença está inutilizada e não pode ser ativada.")
    if chave.vencida:
        raise ValidationError("Esta licença está vencida.")
    if chave.ativacoes.filter(desativada_em__isnull=True).count() >= chave.ativacoes_max:
        raise ValidationError("Esta licença já atingiu o limite de ativações.")
    if chave.ativacoes.filter(desativada_em__isnull=True, dispositivo=dispositivo).exists():
        raise ValidationError("Esta licença já está ativa neste dispositivo.")
    if chave.cliente_id != dispositivo.cliente_id:
        transferir(chave, dispositivo.cliente, user, data, "ao ativar em " + dispositivo.nome)
        chave.refresh_from_db()
    a = Ativacao.objects.create(chave=chave, dispositivo=dispositivo, ativada_por=user,
                                ativada_em=data or hoje(), observacao=observacao)
    registrar(user, chave, "ativou", f"em {dispositivo.nome}" + (f" · {observacao}" if observacao else ""),
              cliente=dispositivo.cliente)
    return a


def _inutilizar(chave: Chave, data: date, motivo: str):
    chave.invalida = True
    chave.invalida_em = data
    chave.motivo_invalida = motivo[:200]
    chave.save(update_fields=["invalida", "invalida_em", "motivo_invalida"])


@transaction.atomic
def desativar(ativacao: Ativacao, motivo: str, user=None, data: date | None = None, observacao: str = "",
              inutilizar_chave: bool = False) -> Ativacao:
    if not ativacao.ativa:
        raise ValidationError("Esta ativação já foi desativada.")
    data = data or hoje()
    if data < ativacao.ativada_em:
        raise ValidationError("A data de desativação não pode ser anterior à ativação.")
    ativacao.desativada_em = data
    ativacao.desativada_por = user
    ativacao.motivo = motivo
    ativacao.observacao_desativacao = observacao
    ativacao.save()
    rotulo = Ativacao.Motivo(motivo).label
    registrar(user, ativacao.chave, "desativou", f"em {ativacao.dispositivo.nome} · {rotulo}" + (f" · {observacao}" if observacao else ""),
              cliente=ativacao.dispositivo.cliente)
    if inutilizar_chave:
        _inutilizar(ativacao.chave, data, observacao or rotulo)
        registrar(user, ativacao.chave, "inutilizou", observacao or rotulo)
    return ativacao


@transaction.atomic
def trocar(ativacao: Ativacao, nova_chave: Chave, motivo: str, user=None, data: date | None = None,
           observacao: str = "", inutilizar_antiga: bool = True) -> Ativacao:
    """Desativa a chave atual do dispositivo e ativa outra no lugar, ligando as duas no histórico."""
    if nova_chave.pk == ativacao.chave_id:
        raise ValidationError("Escolha uma licença diferente da atual.")
    data = data or hoje()
    desativar(ativacao, motivo, user, data, observacao, inutilizar_chave=inutilizar_antiga)
    nova = ativar(nova_chave, ativacao.dispositivo, user, data,
                  observacao or f"Substitui a licença {ativacao.chave.chave_curta}")
    ativacao.substituida_por = nova
    ativacao.save(update_fields=["substituida_por"])
    registrar(user, ativacao.dispositivo, "trocou licença",
              f"{ativacao.chave.chave_curta} → {nova.chave.chave_curta} · {Ativacao.Motivo(motivo).label}")
    return nova


@transaction.atomic
def inutilizar(chave: Chave, motivo: str, data: date | None = None, user=None):
    """Marca a chave como inutilizada. Se estiver ativa em algum dispositivo, encerra essas ativações."""
    data = data or hoje()
    for a in chave.ativacoes.filter(desativada_em__isnull=True):
        a.desativada_em, a.motivo, a.observacao_desativacao, a.desativada_por = data, Ativacao.Motivo.ERRO_LICENCA, motivo, user
        a.save()
    _inutilizar(chave, data, motivo)
    registrar(user, chave, "inutilizou", motivo)


@transaction.atomic
def reativar_chave(chave: Chave, user=None):
    chave.invalida, chave.invalida_em, chave.motivo_invalida = False, None, ""
    chave.save(update_fields=["invalida", "invalida_em", "motivo_invalida"])
    registrar(user, chave, "reativou", "voltou a ficar disponível")
