from agenda.models import Compromisso, Tarefa, TipoTarefa
from nucleo.eventos import escutar, fornecer


@escutar("contatos.mesclado", modulo="agenda")
def contato_mesclado(empresa, tipo, principal_id, mesclados, **_):
    campo = "pessoa_id" if tipo == "pessoa" else "contato_id"
    for model in (Tarefa, Compromisso):
        model.objects.filter(empresa=empresa, **{f"{campo}__in": mesclados}).update(**{campo: principal_id})


@fornecer("agenda.criar_tarefa", modulo="agenda")
def criar_tarefa(empresa, *, titulo, responsavel_id, prazo, tipo="outro", notas="", contato_id=None, pessoa_id=None,
                 modulo=None, registro_id=None):
    """Cria uma tarefa (ex.: pelas Automações). Não repete uma igual ainda em aberto. Devolve o id."""
    from nucleo.models import Membro, Usuario

    u = Usuario.objects.filter(id=responsavel_id, ativo=True).first()
    if u is None or not (u.super_admin or u.todas_empresas or Membro.objects.filter(usuario=u, empresa=empresa).exists()):
        return None
    tipo = tipo if tipo in TipoTarefa.values else TipoTarefa.OUTRO
    igual = Tarefa.objects.filter(empresa=empresa, responsavel=u, titulo=titulo[:200], concluida_em__isnull=True,
                                  modulo=modulo, registro_id=registro_id).first()
    if igual:
        return igual.id
    t = Tarefa.objects.create(empresa=empresa, responsavel=u, titulo=titulo[:200], tipo=tipo, prazo=prazo,
                              notas=notas[:4000], contato_id=contato_id, pessoa_id=pessoa_id, modulo=modulo,
                              registro_id=registro_id)
    return t.id
