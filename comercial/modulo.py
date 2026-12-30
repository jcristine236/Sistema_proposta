"""Módulo Comercial: funis, kanban, negócios e previsão de receita."""

from nucleo.modulos import ItemMenu, Modulo, Passo, Permissao

ICONE_FUNIL = '<path d="M3 4h18l-7 8.5V19l-4 2v-8.5z"></path>'
ICONE_NOVO = '<circle cx="12" cy="12" r="9"></circle><path d="M12 8v8M8 12h8"></path>'
ICONE_ETAPAS = '<rect x="3" y="4" width="5" height="16" rx="1"></rect><rect x="10" y="4" width="5" height="11" rx="1"></rect><rect x="17" y="4" width="4" height="7" rx="1"></rect>'
ICONE_PAINEL = '<path d="M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 9h8V3h-8z"></path>'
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
        ItemMenu("/admin/comercial?novo=1", "Nova oportunidade", ICONE_NOVO, "negocios", acao="criar",
                 departamento="comercial", secao="cadastro", ordem=3),
        ItemMenu("/admin/comercial/configurar", "Funis e etapas", ICONE_ETAPAS, "funis", acao="editar",
                 departamento="comercial", secao="cadastro", ordem=4),
        ItemMenu("/admin/comercial", "Funil de vendas", ICONE_FUNIL, "negocios", departamento="comercial", ordem=11,
                 ativo_prefixo="/admin/comercial/funis", favorito_padrao=True),
        ItemMenu("/admin/comercial/lista", "Negócios", ICONE_LISTA, "negocios", departamento="comercial", ordem=12),
        ItemMenu("/admin/comercial/painel", "Painel do comercial", ICONE_PAINEL, "negocios", departamento="comercial",
                 secao="relatorios", ordem=13),
        ItemMenu("/admin/comercial/relatorios", "Gráficos do funil", ICONE_RELATORIO, "negocios",
                 departamento="comercial", secao="relatorios", ordem=15),
        ItemMenu("/admin/relatorios/comercial", "Relatórios", ICONE_RELATORIO, "negocios", departamento="comercial",
                 secao="relatorios", ordem=14, ativo_prefixo="/admin/relatorios/comercial"),
    ],
    perfis={
        "administrador": {"negocios": "*", "funis": "*"},
        "gerente": {"negocios": "*", "funis": "*"},
        "vendedor": {"negocios": ["ver", "criar", "editar"], "funis": ["ver"]},
        "leitura": {"negocios": ["ver"], "funis": ["ver"]},
    },
    escopo_perfis={"administrador": "todos", "gerente": "todos", "leitura": "todos"},
)


MODULO.passos = [
    Passo("funil", "Ajuste o funil às suas etapas de venda",
          "O funil já vem pronto. Renomeie as etapas para o jeito que vocês vendem e defina os motivos de perda.",
          "/admin/comercial/configurar", "Revisar o funil", "funis", "editar", ordem=65),
]
