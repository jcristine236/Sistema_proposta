"""Módulo Automações: regras "quando acontecer X, se Y, faça Z" (tarefas, mover no funil, etiquetas, notas,
cadências), lembretes de prazo e a proteção que impede cliente de cair em cadência de prospecção."""

from nucleo.modulos import ItemMenu, Modulo, Passo, Permissao

ICONE_AUTO = '<path d="M13 2L4 14h7l-1 8 9-12h-7z"></path>'
ICONE_REGRAS = '<path d="M4 6h10M4 12h16M4 18h7"></path><circle cx="18" cy="6" r="2"></circle><circle cx="15" cy="18" r="2"></circle>'
ICONE_HIST = '<circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 2"></path>'
ICONE_ESCUDO = '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"></path><path d="M9 12l2 2 4-4"></path>'

MODULO = Modulo(
    chave="automacoes",
    nome="Automações",
    descricao="Regras que trabalham sozinhas: lembretes de prazo, tarefa quando o cliente abre ou não responde a "
              "proposta, mover o negócio no funil por gatilho e proteção para cliente não entrar em prospecção.",
    ordem=24,
    permissoes={"automacoes": Permissao("Automações", ["ver", "criar", "editar", "excluir"])},
    menu=[
        ItemMenu("/admin/automacoes/painel", "Visão geral", ICONE_AUTO, "automacoes", departamento="automacoes",
                 secao="cadastro", ordem=1, ativo_exato=True),
        ItemMenu("/admin/automacoes", "Regras", ICONE_REGRAS, "automacoes", departamento="automacoes",
                 secao="cadastro", ordem=2, ativo_exato=True),
        ItemMenu("/admin/automacoes/nova", "Nova automação", ICONE_AUTO, "automacoes", acao="criar",
                 departamento="automacoes", secao="acoes", ordem=3),
        ItemMenu("/admin/automacoes/protecao", "Proteção de clientes", ICONE_ESCUDO, "automacoes", acao="editar",
                 departamento="automacoes", secao="cadastro", ordem=4),
        ItemMenu("/admin/automacoes/historico", "Histórico", ICONE_HIST, "automacoes", departamento="automacoes",
                 secao="relatorios", ordem=5),
    ],
    perfis={
        "administrador": {"automacoes": "*"},
        "gerente": {"automacoes": "*"},
        "leitura": {"automacoes": ["ver"]},
    },
)


def _tem_regra(empresa, usuario):
    from automacoes.models import Regra

    return Regra.objects.filter(empresa=empresa).exists()


MODULO.passos = [
    Passo("automacao", "Crie a sua primeira automação",
          "Comece por um modelo pronto: tarefa quando o lead responde, lembrete de prazo, cliente fora da prospecção.",
          "/admin/automacoes/nova", "Ver modelos prontos", "automacoes", "criar", _tem_regra, ordem=90),
]
