"""Módulo Busca de leads: empresas da base aberta do CNPJ, filtradas por atividade, região e porte."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_BUSCA = '<circle cx="11" cy="11" r="7"></circle><path d="M21 21l-4.3-4.3"></path><path d="M8 11h6M11 8v6"></path>'
ICONE_BASE = '<ellipse cx="12" cy="5" rx="8" ry="3"></ellipse><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"></path><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"></path>'

MODULO = Modulo(
    chave="leads",
    nome="Busca de leads",
    descricao="Encontre empresas na base aberta do CNPJ por atividade, cidade e porte e leve para os contatos.",
    ordem=25,
    permissoes={"leads": Permissao("Busca de leads", ["ver", "criar"])},
    menu=[
        ItemMenu("/admin/leads", "Busca de leads", ICONE_BUSCA, "leads", departamento="marketing", ordem=5),
        ItemMenu("/admin/sistema/cnpj", "Base de CNPJ", ICONE_BASE, "super", departamento="config", secao="Sistema",
                 ordem=98),
    ],
    perfis={
        "administrador": {"leads": "*"},
        "gerente": {"leads": "*"},
        "vendedor": {"leads": ["ver", "criar"]},
        "leitura": {"leads": ["ver"]},
    },
)
