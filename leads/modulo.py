"""Módulo Leads (pré-vendas): traz empresas de várias fontes (base do CNPJ, Google Maps, LinkedIn,
planilhas, formulários e outros sistemas), qualifica e passa para o comercial."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_BUSCA = '<circle cx="11" cy="11" r="7"></circle><path d="M21 21l-4.3-4.3"></path><path d="M8 11h6M11 8v6"></path>'
ICONE_BASE = '<ellipse cx="12" cy="5" rx="8" ry="3"></ellipse><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"></path><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"></path>'
ICONE_LEADS = '<path d="M3 4h18l-7 8v6l-4 2v-8z"></path>'
ICONE_FONTES = '<path d="M12 5v14M5 12h14"></path>'
ICONE_MAPA = '<path d="M12 21s-7-6.5-7-12a7 7 0 0114 0c0 5.5-7 12-7 12z"></path><circle cx="12" cy="9" r="2.5"></circle>'
ICONE_LINKEDIN = '<rect x="3" y="3" width="18" height="18" rx="3"></rect><path d="M8 10v7M8 7v.01M12 17v-4a2 2 0 014 0v4M12 10v7"></path>'
ICONE_PLANILHA = '<rect x="4" y="3" width="16" height="18" rx="2"></rect><path d="M4 9h16M4 15h16M10 3v18"></path>'
ICONE_LANDING = ('<rect x="3" y="3" width="18" height="18" rx="2"></rect><path d="M3 8h18"></path>'
                 '<path d="M7 12h6M7 16h4"></path><rect x="15" y="12" width="3" height="5" rx="1"></rect>')
ICONE_FORM = '<rect x="4" y="3" width="16" height="18" rx="2"></rect><path d="M8 8h8M8 12h8M8 16h5"></path>'
ICONE_PAINEL = '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"></path>'

ICONE_RELATORIO = '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"></path>'

MODULO = Modulo(
    chave="leads",
    nome="Leads",
    descricao="Prospecção: leads da base do CNPJ, Google Maps, LinkedIn, planilhas e formulários, com qualificação.",
    ordem=25,
    permissoes={"leads": Permissao("Leads", ["ver", "criar", "configurar"])},
    menu=[
        ItemMenu("/admin/leads/lista", "Leads", ICONE_LEADS, "leads", departamento="leads", secao="cadastro", ordem=1),
        ItemMenu("/admin/leads/fontes", "Trazer leads", ICONE_FONTES, "leads", acao="criar", departamento="leads",
                 ordem=10, ativo_exato=True),
        ItemMenu("/admin/leads", "Base do CNPJ", ICONE_BUSCA, "leads", departamento="leads", ordem=11, ativo_exato=True),
        ItemMenu("/admin/leads/google", "Google Maps", ICONE_MAPA, "leads", departamento="leads", ordem=12),
        ItemMenu("/admin/leads/extensao", "LinkedIn e páginas", ICONE_LINKEDIN, "leads", acao="criar",
                 departamento="leads", ordem=13),
        ItemMenu("/admin/leads/importar", "Importar planilha", ICONE_PLANILHA, "leads", acao="criar",
                 departamento="leads", ordem=14),
        ItemMenu("/admin/leads/formularios", "Formulários e integrações", ICONE_FORM, "leads", departamento="leads",
                 ordem=15),
        ItemMenu("/admin/leads/landing", "Landing pages", ICONE_LANDING, "leads", departamento="marketing", ordem=6),
        ItemMenu("/admin/leads/painel", "Painel de leads", ICONE_PAINEL, "leads", departamento="leads",
                 secao="relatorios", ordem=20),
        ItemMenu("/admin/relatorios/leads", "Relatórios", ICONE_RELATORIO, "leads", departamento="leads",
                 secao="relatorios", ordem=21, ativo_prefixo="/admin/relatorios/leads"),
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
