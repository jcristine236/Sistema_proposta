"""Módulo Conversas: caixa de entrada única do CRM. Começa pelo e-mail (avulso, respostas e a caixa do
Outlook sincronizada); WhatsApp e redes sociais entram aqui depois."""

from nucleo.modulos import ItemMenu, Modulo, Passo, Permissao

ICONE_CAIXA = '<path d="M21 12a8 8 0 01-11.6 7.1L4 20l1-4.4A8 8 0 1121 12z"></path>'
ICONE_NOVO = '<path d="M12 20h9"></path><path d="M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z"></path>'
ICONE_WA = '<path d="M3 21l1.7-5A9 9 0 1112 21a9 9 0 01-4.4-1.1z"></path><path d="M9 9c0 3 3 6 6 6l1-1.5-2-1-1 1c-1-.5-2-1.5-2.5-2.5l1-1-1-2z"></path>'
ICONE_REDES = '<rect x="3" y="3" width="18" height="18" rx="5"></rect><circle cx="12" cy="12" r="4"></circle><circle cx="17.5" cy="6.5" r="1"></circle>'
ICONE_COMENT = '<path d="M21 12a8 8 0 01-11.6 7.1L4 20l1-4.6A8 8 0 1121 12z"></path><path d="M8 11h8M8 14h5"></path>'
ICONE_PAINEL = '<path d="M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 9h8V3h-8z"></path>'
ICONE_SINC = '<path d="M21 12a9 9 0 01-15.5 6.2L3 16"></path><path d="M3 12a9 9 0 0115.5-6.2L21 8"></path><path d="M21 3v5h-5M3 21v-5h5"></path>'

ICONE_RELATORIO = '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"></path>'

MODULO = Modulo(
    chave="conversas",
    nome="Conversas",
    descricao="Caixa de entrada única: e-mail, WhatsApp, Instagram Direct, Facebook Messenger e Telegram, "
              "com abas por canal e o histórico no contato.",
    ordem=22,
    permissoes={"conversas": Permissao("Conversas", ["ver", "responder", "gerenciar"], escopo=True)},
    menu=[
        ItemMenu("/admin/conversas", "Caixa de entrada", ICONE_CAIXA, "conversas", departamento="conversas",
                 secao="cadastro", ordem=1, ativo_exato=True),
        ItemMenu("/admin/conversas/comentarios", "Comentários", ICONE_COMENT, "conversas", departamento="conversas",
                 secao="cadastro", ordem=2),
        ItemMenu("/admin/conversas/canais", "Canais (WhatsApp, Instagram...)", ICONE_REDES, "conversas",
                 departamento="conversas", secao="cadastro", ordem=3),
        ItemMenu("/admin/conversas/novo", "Escrever e-mail", ICONE_NOVO, "conversas", acao="responder",
                 departamento="conversas", ordem=2),
        ItemMenu("/admin/conversas/caixa", "Sincronizar meu e-mail", ICONE_SINC, "conversas", acao="responder",
                 departamento="conversas", ordem=3),
        ItemMenu("/admin/conversas/painel", "Painel de conversas", ICONE_PAINEL, "conversas", departamento="conversas",
                 secao="relatorios", ordem=40),
        ItemMenu("/admin/relatorios/conversas", "Relatórios", ICONE_RELATORIO, "conversas", departamento="conversas",
                 secao="relatorios", ordem=41, ativo_prefixo="/admin/relatorios/conversas"),
        ItemMenu("/admin/conversas/whatsapp/config", "WhatsApp da empresa", ICONE_WA, "conversas", acao="gerenciar",
                 departamento="config", secao="Integrações", ordem=96),
        ItemMenu("/admin/conversas/redes", "Redes sociais", ICONE_REDES, "conversas", acao="gerenciar",
                 departamento="config", secao="Integrações", ordem=97),
    ],
    perfis={
        "administrador": {"conversas": "*"},
        "gerente": {"conversas": "*"},
        "vendedor": {"conversas": ["ver", "responder"]},
        "leitura": {"conversas": ["ver"]},
    },
    escopo_perfis={"administrador": "todos", "gerente": "todos", "leitura": "todos"},
)


def _tem_whatsapp(empresa, usuario):
    from conversas.models import ConfigWhatsapp

    c = ConfigWhatsapp.objects.filter(empresa=empresa).first()
    return c is not None and bool(c.instancia or c.phone_number_id)


MODULO.passos = [
    Passo("whatsapp", "Ligue o WhatsApp da empresa",
          "As conversas do WhatsApp chegam na Caixa de entrada, ligadas ao contato e ao negócio, para toda a equipe.",
          "/admin/conversas/whatsapp/config", "Ligar WhatsApp", "conversas", "gerenciar", _tem_whatsapp, ordem=85),
]
