"""Contatos: parte da plataforma (todo módulo usa pessoas e empresas clientes)."""

from nucleo.modulos import ItemMenu, Modulo, Passo, Permissao

ICONE_NOVO_CONTATO = '<circle cx="9" cy="8" r="3"></circle><path d="M3 20c0-3.3 2.7-6 6-6 1.6 0 3 .6 4.1 1.6M18 14v6M15 17h6"></path>'
ICONE_DUPLICADOS = '<rect x="8" y="8" width="12" height="12" rx="2"></rect><path d="M16 8V6a2 2 0 00-2-2H6a2 2 0 00-2 2v8a2 2 0 002 2h2"></path>'
ICONE_CAMPOS = '<path d="M4 6h16M4 12h10M4 18h7"></path><circle cx="18" cy="15" r="3"></circle>'
ICONE_CONTATOS = ('<circle cx="9" cy="8" r="3"></circle><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"></path>'
                  '<circle cx="17" cy="9" r="2.5"></circle><path d="M17 14c2.8 0 4.5 2 4.5 5"></path>')

MODULO = Modulo(
    chave="contatos",
    nome="Contatos",
    contratavel=False,
    ordem=85,
    # A chave "clientes" é mantida para não perder as permissões já gravadas nos usuários
    permissoes={"clientes": Permissao("Contatos", ["ver", "criar", "editar", "excluir"])},
    menu=[
        ItemMenu("/admin/contatos", "Contatos", ICONE_CONTATOS, "clientes", departamento="comercial", secao="cadastro",
                 ordem=1),
        ItemMenu("/admin/contatos?novo=1#nova-empresa", "Novo contato", ICONE_NOVO_CONTATO, "clientes", acao="criar",
                 departamento="comercial", secao="cadastro", ordem=2),
        ItemMenu("/admin/contatos/duplicados", "Contatos duplicados", ICONE_DUPLICADOS, "clientes", acao="editar",
                 departamento="comercial", ordem=14),
        ItemMenu("/admin/contatos/configurar", "Campos e etiquetas", ICONE_CAMPOS, "empresa", acao="editar",
                 departamento="config", secao="Personalização", ordem=95),
    ],
    perfis={
        "administrador": {"clientes": "*"},
        "gerente": {"clientes": "*"},
        "vendedor": {"clientes": ["ver", "criar", "editar"]},
        "leitura": {"clientes": ["ver"]},
    },
)


def _tem_contatos(empresa, usuario):
    from contatos.models import Contato

    return Contato.objects.filter(empresa=empresa, excluido_em__isnull=True)[:5].count() >= 5


def _onde_importar(empresa):
    from nucleo.modulos import ligado

    return "/admin/leads/importar" if ligado(empresa, "leads") else "/admin/contatos?novo=1#nova-empresa"


MODULO.passos = [
    Passo("contatos", "Traga seus clientes e contatos",
          "Importe a planilha que você já tem: o CRM junta empresas e pessoas e avisa sobre duplicados.",
          _onde_importar, "Importar contatos", "clientes", "criar", _tem_contatos, ordem=50),
]
