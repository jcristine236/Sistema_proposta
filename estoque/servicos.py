"""Operações do estoque CADDI. Nenhuma ativação é apagada: desativar e trocar só encerram o registro."""
from datetime import date

from django.core.exceptions import ValidationError
from django.db import transaction

from licencas.models import hoje
from licencas.servicos import marco_atual

from .models import Ativacao, Chave, Modalidade, Notificacao


def _travar(chave: Chave) -> Chave:
    return Chave.objects.select_for_update().get(pk=chave.pk)


@transaction.atomic
def ativar(chave: Chave, dispositivo, user=None, data: date | None = None, observacao: str = "") -> Ativacao:
    chave = _travar(chave)
    if chave.invalida:
        raise ValidationError("Esta chave está inutilizada e não pode ser ativada.")
    if chave.vencida:
        raise ValidationError("Esta chave está vencida.")
    if chave.ativacoes.filter(desativada_em__isnull=True).count() >= chave.ativacoes_max:
        raise ValidationError("Esta chave já atingiu o limite de ativações.")
    if chave.ativacoes.filter(desativada_em__isnull=True, dispositivo=dispositivo).exists():
        raise ValidationError("Esta chave já está ativa neste dispositivo.")
    return Ativacao.objects.create(chave=chave, dispositivo=dispositivo, ativada_por=user,
                                   ativada_em=data or hoje(), observacao=observacao)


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
    if inutilizar_chave:
        _inutilizar(ativacao.chave, data, observacao or Ativacao.Motivo(motivo).label)
    return ativacao


@transaction.atomic
def trocar(ativacao: Ativacao, nova_chave: Chave, motivo: str, user=None, data: date | None = None,
           observacao: str = "", inutilizar_antiga: bool = True) -> Ativacao:
    """Desativa a chave atual do dispositivo e ativa outra no lugar, ligando as duas no histórico."""
    if nova_chave.pk == ativacao.chave_id:
        raise ValidationError("Escolha uma chave diferente da atual.")
    data = data or hoje()
    desativar(ativacao, motivo, user, data, observacao, inutilizar_chave=inutilizar_antiga)
    nova = ativar(nova_chave, ativacao.dispositivo, user, data,
                  observacao or f"Substitui a chave {ativacao.chave.chave_curta}")
    ativacao.substituida_por = nova
    ativacao.save(update_fields=["substituida_por"])
    return nova


@transaction.atomic
def inutilizar(chave: Chave, motivo: str, data: date | None = None):
    """Marca a chave como inutilizada. Se estiver ativa em algum dispositivo, encerra essas ativações."""
    data = data or hoje()
    for a in chave.ativacoes.filter(desativada_em__isnull=True):
        a.desativada_em, a.motivo, a.observacao_desativacao = data, Ativacao.Motivo.ERRO_LICENCA, motivo
        a.save()
    _inutilizar(chave, data, motivo)


@transaction.atomic
def reativar_chave(chave: Chave):
    chave.invalida, chave.invalida_em, chave.motivo_invalida = False, None, ""
    chave.save(update_fields=["invalida", "invalida_em", "motivo_invalida"])


# ---------------------------------------------------------------- avisos de vencimento (chaves não perpétuas)
def avisos_pendentes(ref: date | None = None) -> list[Chave]:
    ref = ref or hoje()
    qs = (Chave.objects.filter(invalida=False, vencimento__isnull=False).exclude(modalidade=Modalidade.PERPETUA)
          .select_related("produto").com_uso().order_by("vencimento"))
    enviados = set(Notificacao.objects.filter(chave__in=qs).values_list("chave_id", "vencimento", "marco"))
    out = []
    for c in qs:
        marco = marco_atual(c.vencimento, ref)
        if marco and (c.id, c.vencimento, marco) not in enviados:
            c.marco, c.dias_ref = marco, (c.vencimento - ref).days
            out.append(c)
    return out


def registrar_avisos(chaves: list[Chave]):
    Notificacao.objects.bulk_create([Notificacao(chave=c, vencimento=c.vencimento, marco=c.marco) for c in chaves],
                                    ignore_conflicts=True)
