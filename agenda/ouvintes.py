from agenda.models import Compromisso, Tarefa
from nucleo.eventos import escutar


@escutar("contatos.mesclado", modulo="agenda")
def contato_mesclado(empresa, tipo, principal_id, mesclados, **_):
    campo = "pessoa_id" if tipo == "pessoa" else "contato_id"
    for model in (Tarefa, Compromisso):
        model.objects.filter(empresa=empresa, **{f"{campo}__in": mesclados}).update(**{campo: principal_id})
