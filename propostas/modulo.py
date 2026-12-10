"""Módulo Propostas: propostas comerciais online, modelos, catálogo e contratos."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_PAINEL = '<path d="M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 9h8V3h-8z"></path>'
ICONE_PROPOSTAS = '<path d="M7 3h7l5 5v13H7z"></path><path d="M14 3v5h5M10 13h6M10 17h6"></path>'
ICONE_NOVA = '<circle cx="12" cy="12" r="9"></circle><path d="M12 8v8M8 12h8"></path>'
ICONE_MODELOS = ('<rect x="3" y="3" width="7" height="9" rx="1.5"></rect><rect x="14" y="3" width="7" height="5" rx="1.5"></rect>'
                 '<rect x="14" y="12" width="7" height="9" rx="1.5"></rect><rect x="3" y="16" width="7" height="5" rx="1.5"></rect>')
ICONE_CATALOGO = '<path d="M3 7l9-4 9 4-9 4z"></path><path d="M3 7v10l9 4 9-4V7M12 11v10"></path>'

MODULO = Modulo(
    chave="propostas",
    nome="Propostas",
    descricao="Propostas online com rastreio de leitura, aceite e contrato.",
    ordem=20,
    permissoes={
        "painel": Permissao("Painel", ["ver"]),
        "propostas": Permissao("Propostas", ["ver", "criar", "editar", "excluir"], escopo=True),
        "modelos": Permissao("Modelos e seções", ["ver", "criar", "editar", "excluir"]),
        "catalogo": Permissao("Produtos e planos", ["ver", "criar", "editar", "excluir"]),
    },
    menu=[
        ItemMenu("/admin", "Painel", ICONE_PAINEL, "painel", ordem=10, ativo_exato=True),
        ItemMenu("/admin/propostas", "Propostas", ICONE_PROPOSTAS, "propostas", grupo="Propostas", ordem=20),
        ItemMenu("/admin/propostas/nova", "Nova proposta", ICONE_NOVA, "propostas", acao="criar", grupo="Propostas", ordem=21),
        ItemMenu("/admin/modelos", "Modelos", ICONE_MODELOS, "modelos", grupo="Propostas", ordem=22),
        ItemMenu("/admin/catalogo", "Produtos e planos", ICONE_CATALOGO, "catalogo", grupo="Cadastros", ordem=40),
    ],
    perfis={
        "administrador": {"painel": "*", "propostas": "*", "modelos": "*", "catalogo": "*"},
        "gerente": {"painel": "*", "propostas": "*", "modelos": "*", "catalogo": "*"},
        "vendedor": {"painel": ["ver"], "propostas": ["ver", "criar", "editar"], "modelos": ["ver"], "catalogo": ["ver"]},
        "leitura": {"painel": ["ver"], "propostas": ["ver"], "modelos": ["ver"], "catalogo": ["ver"]},
    },
)
