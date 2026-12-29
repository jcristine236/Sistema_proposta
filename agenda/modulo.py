"""Agenda: tarefas e compromissos (parte da plataforma; usados por Contatos, Comercial e Meu dia)."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_CONEXOES = ('<rect x="3" y="4" width="18" height="17" rx="2"></rect><path d="M3 9h18M8 2v4M16 2v4"></path>'
                  '<path d="M7 14h4M7 17h7"></path>')
ICONE_DIA = '<rect x="3" y="4" width="18" height="17" rx="2"></rect><path d="M3 9h18M8 2v4M16 2v4M8 14l2.5 2.5L16 12"></path>'

MODULO = Modulo(
    chave="agenda",
    nome="Agenda",
    contratavel=False,
    ordem=5,
    permissoes={"agenda": Permissao("Tarefas e compromissos", ["ver", "criar", "editar", "excluir"], escopo=True)},
    menu=[ItemMenu("/admin/meu-dia", "Meu dia", ICONE_DIA, "agenda", departamento="comercial", ordem=5,
                   favorito_padrao=True),
          ItemMenu("/admin/minha-agenda", "Minha agenda e e-mail", ICONE_CONEXOES, "agenda", departamento="config",
                   secao="Pessoal", ordem=98)],
    perfis={
        "administrador": {"agenda": "*"},
        "gerente": {"agenda": "*"},
        "vendedor": {"agenda": "*"},
        "leitura": {"agenda": ["ver"]},
    },
    escopo_perfis={"administrador": "todos", "gerente": "todos", "leitura": "todos"},
)
