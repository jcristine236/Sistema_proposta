"""Módulo Assistente de IA: lê o histórico do lead em todos os canais e sugere o que responder, por onde e
quando. Também avisa quando um lead fica dias sem responder, já com a mensagem de retomada pronta."""

from nucleo.modulos import ItemMenu, Modulo, Permissao

ICONE_IA = ('<path d="M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8z"></path>'
            '<path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z"></path>')
ICONE_PLAYBOOK = '<path d="M4 4h11a3 3 0 013 3v13H7a3 3 0 01-3-3z"></path><path d="M4 17a3 3 0 013-3h11"></path><path d="M8 8h6"></path>'
ICONE_CONF = '<circle cx="12" cy="12" r="3"></circle><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"></path>'

MODULO = Modulo(
    chave="assistente",
    nome="Assistente de IA",
    descricao="Sugere respostas a partir do histórico do lead (e-mail, WhatsApp e redes), avisa quando ele "
              "fica dias sem responder e indica o melhor canal e horário para chamar de novo.",
    ordem=23,
    permissoes={"assistente": Permissao("Assistente de IA", ["ver", "usar", "configurar"])},
    menu=[
        ItemMenu("/admin/assistente", "Sugestões da IA", ICONE_IA, "assistente", departamento="conversas",
                 secao="cadastro", ordem=3, ativo_exato=True),
        ItemMenu("/admin/assistente/playbook", "Playbook comercial", ICONE_PLAYBOOK, "assistente",
                 departamento="comercial", ordem=40),
        ItemMenu("/admin/assistente/config", "Assistente de IA", ICONE_CONF, "assistente", acao="configurar",
                 departamento="config", secao="Integrações", ordem=98),
        ItemMenu("/admin/assistente/planos", "Planos da IA", ICONE_IA, "super", departamento="config",
                 secao="Integrações", ordem=99),
    ],
    perfis={
        "administrador": {"assistente": "*"},
        "gerente": {"assistente": "*"},
        "vendedor": {"assistente": ["ver", "usar"]},
        "leitura": {"assistente": ["ver"]},
    },
)
