"""Plataforma: o que toda empresa tem, independente dos módulos contratados."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_EMPRESA = '<path d="M4 21V5l8-3 8 3v16"></path><path d="M9 21v-5h6v5M8 9h2M14 9h2M8 13h2M14 13h2"></path>'
ICONE_USUARIOS = '<circle cx="12" cy="8" r="4"></circle><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"></path>'
ICONE_EMPRESAS = '<rect x="3" y="7" width="7" height="14" rx="1"></rect><rect x="14" y="3" width="7" height="18" rx="1"></rect>'
ICONE_AUDITORIA = '<path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3z"></path><path d="M9 12l2 2 4-4"></path>'
ICONE_CONTA = '<circle cx="12" cy="12" r="9"></circle><circle cx="12" cy="10" r="3"></circle><path d="M6.5 18.5c1.5-2 3.4-3 5.5-3s4 1 5.5 3"></path>'
ICONE_CONTATOS = '<circle cx="9" cy="8" r="3"></circle><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"></path><circle cx="17" cy="9" r="2.5"></circle><path d="M17 14c2.8 0 4.5 2 4.5 5"></path>'

MODULO = Modulo(
    chave="plataforma",
    nome="Plataforma",
    contratavel=False,
    ordem=90,
    permissoes={
        "clientes": Permissao("Clientes", ["ver", "criar", "editar", "excluir"]),
        "empresa": Permissao("Empresa e marca", ["ver", "editar"]),
        "usuarios": Permissao("Usuários", ["ver", "criar", "editar", "excluir"]),
        "auditoria": Permissao("Auditoria", ["ver"]),
    },
    menu=[
        ItemMenu("/admin/contatos", "Clientes", ICONE_CONTATOS, "clientes", grupo="Cadastros", ordem=41),
        ItemMenu("/admin/empresa", "Empresa e marca", ICONE_EMPRESA, "empresa", grupo="Configurações", ordem=90),
        ItemMenu("/admin/usuarios", "Usuários", ICONE_USUARIOS, "usuarios", grupo="Configurações", ordem=91),
        ItemMenu("/admin/empresas", "Empresas", ICONE_EMPRESAS, "super", grupo="Configurações", ordem=92),
        ItemMenu("/admin/auditoria", "Auditoria", ICONE_AUDITORIA, "auditoria", grupo="Configurações", ordem=93),
        ItemMenu("/admin/conta", "Minha conta", ICONE_CONTA, None, grupo="Configurações", ordem=99),
    ],
    perfis={
        "administrador": {"clientes": "*", "empresa": "*", "usuarios": "*", "auditoria": "*"},
        "gerente": {"clientes": "*", "empresa": ["ver"]},
        "vendedor": {"clientes": ["ver", "criar", "editar"]},
        "leitura": {"clientes": ["ver"], "empresa": ["ver"]},
    },
)
