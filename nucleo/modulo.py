"""Plataforma: o que toda empresa tem, independente dos módulos contratados."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_EMPRESA = '<path d="M4 21V5l8-3 8 3v16"></path><path d="M9 21v-5h6v5M8 9h2M14 9h2M8 13h2M14 13h2"></path>'
ICONE_USUARIOS = '<circle cx="12" cy="8" r="4"></circle><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"></path>'
ICONE_EMPRESAS = '<rect x="3" y="7" width="7" height="14" rx="1"></rect><rect x="14" y="3" width="7" height="18" rx="1"></rect>'
ICONE_AUDITORIA = '<path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3z"></path><path d="M9 12l2 2 4-4"></path>'
ICONE_FILA = '<path d="M4 6h16M4 12h16M4 18h10"></path><circle cx="19" cy="18" r="2"></circle>'
ICONE_CONTA = '<circle cx="12" cy="12" r="9"></circle><circle cx="12" cy="10" r="3"></circle><path d="M6.5 18.5c1.5-2 3.4-3 5.5-3s4 1 5.5 3"></path>'

ICONE_GRUPOS = '<circle cx="9" cy="8" r="3"></circle><circle cx="17" cy="9" r="2.5"></circle><path d="M3 19c0-3 3-5 6-5s6 2 6 5M15 14c3 0 6 1.5 6 4.5"></path>'

ICONE_PLANO = '<rect x="3" y="5" width="18" height="14" rx="2"></rect><path d="M3 10h18M7 15h4"></path>'
ICONE_STAFF = '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"></path><circle cx="12" cy="11" r="2.5"></circle><path d="M8 17c.8-1.6 2.3-2.5 4-2.5s3.2.9 4 2.5"></path>'

MODULO = Modulo(
    chave="plataforma",
    nome="Plataforma",
    contratavel=False,
    ordem=90,
    permissoes={
        "empresa": Permissao("Empresa e marca", ["ver", "editar"]),
        "usuarios": Permissao("Usuários", ["ver", "criar", "editar", "excluir"]),
        "auditoria": Permissao("Auditoria", ["ver"]),
    },
    menu=[
        ItemMenu("/admin/empresa", "Empresa e marca", ICONE_EMPRESA, "empresa", departamento="config", secao="Empresa", ordem=90),
        ItemMenu("/admin/usuarios", "Usuários", ICONE_USUARIOS, "usuarios", departamento="config", secao="Acesso", ordem=91),
        ItemMenu("/admin/grupos", "Grupos e equipes", ICONE_GRUPOS, "usuarios", departamento="config", secao="Acesso",
                 ordem=91),
        ItemMenu("/admin/empresas", "Empresas", ICONE_EMPRESAS, "super", departamento="config", secao="Empresa", ordem=92),
        ItemMenu("/admin/plano", "Plano e uso", ICONE_PLANO, "usuarios", departamento="config", secao="Empresa", ordem=93),
        ItemMenu("/admin/staff", "Painel de staff", ICONE_STAFF, "staff", departamento="config", secao="Plataforma",
                 ordem=95),
        ItemMenu("/admin/sistema/fila", "Tarefas em segundo plano", ICONE_FILA, "super", departamento="config",
                 secao="Sistema", ordem=97),
        ItemMenu("/admin/auditoria", "Auditoria", ICONE_AUDITORIA, "auditoria", departamento="config", secao="Acesso", ordem=93),
        ItemMenu("/admin/conta", "Minha conta", ICONE_CONTA, None, departamento="config", secao="Pessoal", ordem=99),
    ],
    perfis={
        "administrador": {"empresa": "*", "usuarios": "*", "auditoria": "*"},
        "gerente": {"empresa": ["ver"]},
        "leitura": {"empresa": ["ver"]},
    },
)
