"""Contatos: parte da plataforma (todo módulo usa pessoas e empresas clientes)."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_CONTATOS = ('<circle cx="9" cy="8" r="3"></circle><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"></path>'
                  '<circle cx="17" cy="9" r="2.5"></circle><path d="M17 14c2.8 0 4.5 2 4.5 5"></path>')

MODULO = Modulo(
    chave="contatos",
    nome="Contatos",
    contratavel=False,
    ordem=85,
    # A chave "clientes" é mantida para não perder as permissões já gravadas nos usuários
    permissoes={"clientes": Permissao("Contatos", ["ver", "criar", "editar", "excluir"])},
    menu=[ItemMenu("/admin/contatos", "Contatos", ICONE_CONTATOS, "clientes", grupo="Cadastros", ordem=41)],
    perfis={
        "administrador": {"clientes": "*"},
        "gerente": {"clientes": "*"},
        "vendedor": {"clientes": ["ver", "criar", "editar"]},
        "leitura": {"clientes": ["ver"]},
    },
)
