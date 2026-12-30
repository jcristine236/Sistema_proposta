"""Módulo Propostas: propostas comerciais online, modelos, catálogo e contratos."""

from nucleo.modulos import ItemMenu, Modulo, Passo, Permissao

ICONE_PAINEL = '<path d="M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 9h8V3h-8z"></path>'
ICONE_PROPOSTAS = '<path d="M7 3h7l5 5v13H7z"></path><path d="M14 3v5h5M10 13h6M10 17h6"></path>'
ICONE_NOVA = '<circle cx="12" cy="12" r="9"></circle><path d="M12 8v8M8 12h8"></path>'
ICONE_MODELOS = ('<rect x="3" y="3" width="7" height="9" rx="1.5"></rect><rect x="14" y="3" width="7" height="5" rx="1.5"></rect>'
                 '<rect x="14" y="12" width="7" height="9" rx="1.5"></rect><rect x="3" y="16" width="7" height="5" rx="1.5"></rect>')
ICONE_CATALOGO = '<path d="M3 7l9-4 9 4-9 4z"></path><path d="M3 7v10l9 4 9-4V7M12 11v10"></path>'

ICONE_RELATORIO = '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"></path>'

MODULO = Modulo(
    chave="propostas",
    nome="Propostas",
    descricao="Propostas online com rastreio de leitura, aceite e contrato.",
    ordem=20,
    permissoes={
        "painel": Permissao("Painel", ["ver"]),
        "propostas": Permissao("Propostas", ["ver", "criar", "editar", "excluir"], escopo=True),
        "modelos": Permissao("Modelos e seções", ["ver", "criar", "editar", "excluir"]),
        "catalogo": Permissao("Produtos e serviços", ["ver", "criar", "editar", "excluir"]),
    },
    menu=[
        ItemMenu("/admin/propostas/painel", "Painel de propostas", ICONE_PAINEL, "painel", departamento="propostas",
                 secao="relatorios", ordem=30),
        ItemMenu("/admin/relatorios/propostas", "Relatórios", ICONE_RELATORIO, "propostas", departamento="propostas",
                 secao="relatorios", ordem=31, ativo_prefixo="/admin/relatorios/propostas"),
        ItemMenu("/admin/propostas", "Consultar propostas", ICONE_PROPOSTAS, "propostas", departamento="propostas",
                 ordem=21, favorito_padrao=True),
        ItemMenu("/admin/propostas/nova", "Criar proposta", ICONE_NOVA, "propostas", acao="criar", departamento="propostas",
                 ordem=20, favorito_padrao=True),
        ItemMenu("/admin/modelos", "Modelos de proposta", ICONE_MODELOS, "modelos", departamento="propostas", secao="cadastro",
                 ordem=25),
        # O mesmo catálogo aparece no Comercial (oportunidades) e em Propostas (modelos)
        ItemMenu("/admin/comercial/produtos", "Produtos e serviços", ICONE_CATALOGO, "catalogo", departamento="comercial",
                 secao="cadastro", ordem=4),
        ItemMenu("/admin/catalogo", "Produtos e serviços", ICONE_CATALOGO, "catalogo", departamento="propostas", secao="cadastro",
                 ordem=26),
    ],
    perfis={
        "administrador": {"painel": "*", "propostas": "*", "modelos": "*", "catalogo": "*"},
        "gerente": {"painel": "*", "propostas": "*", "modelos": "*", "catalogo": "*"},
        "vendedor": {"painel": ["ver"], "propostas": ["ver", "criar", "editar"], "modelos": ["ver"],
                     "catalogo": ["ver", "criar"]},
        "leitura": {"painel": ["ver"], "propostas": ["ver"], "modelos": ["ver"], "catalogo": ["ver"]},
    },
)


def _tem_produtos(empresa, usuario):
    from propostas.models import Produto

    return Produto.objects.filter(empresa=empresa).exists()


def _tem_modelo(empresa, usuario):
    from propostas.models import Modelo

    return Modelo.objects.filter(empresa=empresa).exists()


MODULO.passos = [
    Passo("produtos", "Cadastre seus produtos e serviços",
          "Com o catálogo pronto, oportunidades e propostas somam valores sozinhas, sem digitar preço toda vez.",
          "/admin/catalogo", "Cadastrar produtos", "catalogo", "criar", _tem_produtos, ordem=60),
    Passo("modelo", "Monte o seu modelo de proposta",
          "A proposta vira uma página com a sua marca, e você vê quando o cliente abre e quanto tempo leu cada parte.",
          "/admin/modelos", "Abrir modelos", "modelos", "editar", _tem_modelo, ordem=70),
]
