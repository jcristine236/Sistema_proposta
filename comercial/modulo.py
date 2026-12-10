"""Módulo Comercial: funis, kanban, negócios e previsão de receita."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_FUNIL = '<path d="M3 4h18l-7 8.5V19l-4 2v-8.5z"></path>'
ICONE_LISTA = '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"></path>'
ICONE_RELATORIO = '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"></path>'

MODULO = Modulo(
    chave="comercial",
    nome="Comercial (CRM)",
    descricao="Funis com etapas coloridas, kanban, negócios, tarefas e previsão de receita.",
    ordem=10,
    permissoes={
        "negocios": Permissao("Negócios e funis", ["ver", "criar", "editar", "excluir"], escopo=True),
        "funis": Permissao("Configurar funis", ["ver", "editar"]),
    },
    menu=[
        ItemMenu("/admin/comercial", "Funis", ICONE_FUNIL, "negocios", grupo="Comercial", ordem=11,
                 ativo_prefixo="/admin/comercial/funis"),
        ItemMenu("/admin/comercial/lista", "Negócios", ICONE_LISTA, "negocios", grupo="Comercial", ordem=12),
        ItemMenu("/admin/comercial/relatorios", "Relatórios", ICONE_RELATORIO, "negocios", grupo="Comercial", ordem=13),
    ],
    perfis={
        "administrador": {"negocios": "*", "funis": "*"},
        "gerente": {"negocios": "*", "funis": "*"},
        "vendedor": {"negocios": ["ver", "criar", "editar"], "funis": ["ver"]},
        "leitura": {"negocios": ["ver"], "funis": ["ver"]},
    },
    escopo_perfis={"administrador": "todos", "gerente": "todos", "leitura": "todos"},
)
