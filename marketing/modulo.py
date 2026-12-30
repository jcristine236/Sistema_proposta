"""Módulo Marketing: modelos de e-mail, campanhas e cadências."""

from nucleo.modulos import ItemMenu, Modulo, Passo, Permissao

ICONE_QUENTE = ('<path d="M12 22c4 0 7-3 7-7 0-3-2-5.5-3.5-7.5-.5 2-1.5 3-3 3.5C13 7 12 4 9 2c0 4-4 6.5-4 11 0 5 3 9 7 9z">'
                '</path>')
ICONE_RETORNO = '<path d="M3 17l6-6 4 4 8-8"></path><path d="M15 7h6v6"></path>'
ICONE_MODELO = '<rect x="3" y="5" width="18" height="14" rx="2"></rect><path d="M3 7l9 6 9-6"></path>'
ICONE_CADENCIA = '<path d="M4 6h4v4H4zM10 14h4v4h-4zM16 6h4v4h-4z"></path><path d="M8 8h8M12 10v4"></path>'
ICONE_NOVA = '<path d="M22 2L11 13"></path><path d="M22 2l-7 20-4-9-9-4z"></path>'
ICONE_CAMPANHAS = '<path d="M3 11v2a1 1 0 001 1h3l5 4V6L7 10H4a1 1 0 00-1 1z"></path><path d="M16 8.5a5 5 0 010 7"></path>'
ICONE_PAINEL = '<path d="M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 9h8V3h-8z"></path>'
ICONE_ENVIO = '<path d="M4 4h16v12H5.2L4 17.2z"></path><path d="M8 9h8M8 12h5"></path>'
ICONE_ASSINATURA = '<path d="M3 17c3-1 4-6 6-6s1 5 3 5 3-3 4-3 2 2 5 2"></path><path d="M3 21h18"></path>'
ICONE_SAUDE = '<path d="M3 12h4l3-8 4 16 3-8h4"></path>'
ICONE_REDES = '<rect x="3" y="4" width="18" height="17" rx="2"></rect><path d="M3 9h18M8 2v4M16 2v4"></path><path d="M8 14h3v3H8z"></path>'
ICONE_NOVO_POST = '<rect x="3" y="3" width="18" height="18" rx="4"></rect><path d="M12 8v8M8 12h8"></path>'
ICONE_SUPRESSAO = '<circle cx="12" cy="12" r="9"></circle><path d="M5.6 5.6l12.8 12.8"></path>'

ICONE_RELATORIO = '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"></path>'

MODULO = Modulo(
    chave="marketing",
    nome="Marketing",
    descricao="Modelos de e-mail, campanhas com rastreio de aberturas e cliques, cadências de prospecção e posts agendados nas redes sociais.",
    ordem=20,
    permissoes={
        "emails": Permissao("Modelos de e-mail e campanhas", ["ver", "criar", "editar", "excluir"]),
        "cadencias": Permissao("Cadências", ["ver", "criar", "editar", "excluir"], escopo=True),
        "envio_email": Permissao("Configurar envio de e-mail", ["ver", "editar"]),
        "redes": Permissao("Posts nas redes sociais", ["ver", "criar", "editar", "excluir"]),
    },
    menu=[
        ItemMenu("/admin/marketing/modelos", "Modelos de e-mail", ICONE_MODELO, "emails", departamento="marketing",
                 secao="cadastro", ordem=1),
        ItemMenu("/admin/marketing/cadencias", "Cadências", ICONE_CADENCIA, "cadencias", departamento="marketing",
                 secao="cadastro", ordem=2),
        ItemMenu("/admin/marketing/campanhas/tipo", "Nova campanha", ICONE_NOVA, "emails",
                 departamento="marketing", ordem=10, ativo_prefixo="/admin/marketing/campanhas/tipo"),
        ItemMenu("/admin/marketing/campanhas", "Campanhas de e-mail", ICONE_CAMPANHAS, "emails", departamento="marketing",
                 ordem=11),
        ItemMenu("/admin/marketing/descadastros", "Descadastros", ICONE_SUPRESSAO, "emails", departamento="marketing",
                 ordem=12),
        ItemMenu("/admin/marketing/redes/central", "Central de redes sociais", ICONE_REDES, "redes",
                 departamento="marketing", ordem=9, favorito_padrao=False),
        ItemMenu("/admin/marketing/redes/novo", "Novo post", ICONE_NOVO_POST, "redes", acao="criar",
                 departamento="marketing", ordem=13),
        ItemMenu("/admin/marketing/redes", "Calendário editorial", ICONE_REDES, "redes", departamento="marketing",
                 ordem=8),
        ItemMenu("/admin/marketing/painel", "Painel de marketing", ICONE_PAINEL, "emails", departamento="marketing",
                 secao="relatorios", ordem=20),
        ItemMenu("/admin/marketing/leads-quentes", "Leads quentes", ICONE_QUENTE, "emails", departamento="marketing",
                 ordem=7),
        ItemMenu("/admin/marketing/retorno", "Retorno das campanhas", ICONE_RETORNO, "emails", departamento="marketing",
                 secao="relatorios", ordem=19),
        ItemMenu("/admin/relatorios/marketing", "Relatórios", ICONE_RELATORIO, "emails", departamento="marketing",
                 secao="relatorios", ordem=22, ativo_prefixo="/admin/relatorios/marketing"),
        ItemMenu("/admin/marketing/assinatura", "Minha assinatura de e-mail", ICONE_ASSINATURA, "cadencias",
                 departamento="marketing", secao="cadastro", ordem=3),
        ItemMenu("/admin/marketing/saude", "Saúde do envio", ICONE_SAUDE, "envio_email", departamento="marketing",
                 secao="relatorios", ordem=21),
        ItemMenu("/admin/marketing/envio", "Envio de e-mail", ICONE_ENVIO, "envio_email", acao="editar",
                 departamento="config", secao="Integrações", ordem=95),
    ],
    perfis={
        "administrador": {"emails": "*", "cadencias": "*", "envio_email": "*", "redes": "*"},
        "gerente": {"emails": "*", "cadencias": "*", "envio_email": ["ver"], "redes": "*"},
        "vendedor": {"emails": ["ver"], "cadencias": ["ver", "criar", "editar"], "redes": ["ver"]},
        "leitura": {"emails": ["ver"], "cadencias": ["ver"], "redes": ["ver"]},
    },
    escopo_perfis={"administrador": "todos", "gerente": "todos", "leitura": "todos"},
)


def _tem_envio(empresa, usuario):
    from marketing.models import ConfigEnvio

    return ConfigEnvio.objects.filter(empresa=empresa).exclude(email_remetente="").exists()


def _tem_assinatura(empresa, usuario):
    from marketing.models import Assinatura

    a = Assinatura.objects.filter(empresa=empresa, usuario=usuario).first()
    return a is not None and bool(a.texto.strip() or a.dados)


MODULO.passos = [
    Passo("assinatura", "Crie a sua assinatura de e-mail",
          "Nome, cargo, foto e telefone em todos os e-mails das cadências, iguais para toda a equipe.",
          "/admin/marketing/assinatura", "Criar assinatura", "cadencias", "ver", _tem_assinatura, pessoal=True,
          ordem=40),
    Passo("envio", "Configure o envio de e-mail marketing",
          "Remetente e servidor das campanhas, com a checagem de SPF e DKIM para os e-mails não caírem no spam.",
          "/admin/marketing/envio", "Configurar envio", "envio_email", "editar", _tem_envio, ordem=80),
]
