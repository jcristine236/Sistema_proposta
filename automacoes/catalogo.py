"""O que uma regra pode escutar (gatilhos) e o que pode fazer (ações).

Gatilho de evento: roda na hora em que o evento acontece (barramento nucleo.eventos).
Gatilho de tempo: a varredura de hora em hora pergunta ao módulo dono quem está na situação (ex.: negócio
parado há 5 dias) e roda uma vez por caso.
"""

from dataclasses import dataclass, field


@dataclass
class Gatilho:
    chave: str
    nome: str
    grupo: str
    descricao: str
    evento: str = ""  # evento do barramento (gatilho de evento)
    consulta: str = ""  # fornecedor consultado na varredura (gatilho de tempo)
    modulo: str = ""  # módulo que precisa estar ligado
    params: list[str] = field(default_factory=list)  # dias, funil, etapa, valor_min, so_nao_abertas
    sujeito: str = "negocio"  # do que o gatilho trata: negocio, proposta, contato


GATILHOS = {g.chave: g for g in [
    Gatilho("negocio_etapa", "Negócio entrou numa etapa", "Comercial",
            "Quando um negócio muda de etapa (pode escolher qual).", evento="comercial.etapa_mudou",
            modulo="comercial", params=["funil", "etapa", "valor_min"]),
    Gatilho("negocio_ganho", "Negócio ganho", "Comercial", "Quando um negócio é marcado como ganho.",
            evento="comercial.ganho", modulo="comercial", params=["funil", "valor_min"]),
    Gatilho("negocio_perdido", "Negócio perdido", "Comercial", "Quando um negócio é marcado como perdido.",
            evento="comercial.perdido", modulo="comercial", params=["funil", "valor_min"]),
    Gatilho("negocio_parado", "Negócio parado há X dias", "Prazos",
            "Negócio aberto sem nenhuma atividade (tarefa, nota, e-mail...) há X dias.",
            consulta="comercial.negocios_parados", modulo="comercial", params=["dias", "funil", "etapa", "valor_min"]),
    Gatilho("fechamento_proximo", "Previsão de fechamento chegando", "Prazos",
            "Faltam X dias (ou menos) para a previsão de fechamento do negócio.",
            consulta="comercial.fechamento_proximo", modulo="comercial", params=["dias", "funil", "etapa", "valor_min"]),
    Gatilho("proposta_aberta", "Cliente abriu a proposta", "Propostas", "Na primeira vez que o cliente abre o link.",
            evento="propostas.aberta", modulo="propostas", sujeito="proposta"),
    Gatilho("proposta_aceita", "Proposta aceita", "Propostas", "Quando o cliente aceita a proposta.",
            evento="propostas.aceita", modulo="propostas", sujeito="proposta"),
    Gatilho("proposta_recusada", "Proposta recusada", "Propostas", "Quando o cliente recusa a proposta.",
            evento="propostas.recusada", modulo="propostas", sujeito="proposta"),
    Gatilho("proposta_sem_resposta", "Proposta sem resposta há X dias", "Prazos",
            "Proposta enviada há X dias e ainda sem aceite ou recusa.", consulta="propostas.sem_resposta",
            modulo="propostas", params=["dias", "so_nao_abertas", "valor_min"], sujeito="proposta"),
    Gatilho("proposta_vencendo", "Proposta perto de vencer", "Prazos",
            "Faltam X dias (ou menos) para a validade da proposta acabar.", consulta="propostas.vencendo",
            modulo="propostas", params=["dias", "valor_min"], sujeito="proposta"),
    Gatilho("email_respondido", "Respondeu um e-mail", "Marketing",
            "Quando o contato responde um e-mail de cadência ou campanha.", evento="marketing.respondeu",
            modulo="marketing", sujeito="contato"),
    Gatilho("email_clicado", "Clicou num link do e-mail", "Marketing",
            "Quando o contato clica num link de e-mail de cadência ou campanha.", evento="marketing.email_clicado",
            modulo="marketing", sujeito="contato"),
    Gatilho("lead_quente", "Lead ficou quente", "Marketing",
            "Quando a pontuação do lead passa da faixa “quente” (aberturas, cliques, respostas, visitas e "
            "formulários recentes).", evento="marketing.lead_quente", modulo="marketing", sujeito="contato"),
]}

NOMES_PARAMS = {"dias": "Dias", "funil": "Funil", "etapa": "Etapa", "valor_min": "Valor mínimo (R$)",
                "so_nao_abertas": "Só se o cliente ainda não abriu"}


@dataclass
class Acao:
    chave: str
    nome: str
    descricao: str
    modulo: str = ""


ACOES = {a.chave: a for a in [
    Acao("tarefa", "Criar tarefa", "Para o responsável (aparece no Meu dia), com prazo.", "agenda"),
    Acao("mover", "Mover negócio de etapa", "Leva o negócio ligado para outra etapa.", "comercial"),
    Acao("etiqueta", "Pôr etiqueta no contato", "Marca a empresa cliente (cria a etiqueta se não existir)."),
    Acao("nota", "Registrar nota na linha do tempo", "Fica no histórico do contato."),
    Acao("cadencia", "Inscrever em cadência", "Coloca o contato numa cadência (respeita a proteção de clientes).",
         "marketing"),
]}

TIPOS_TAREFA = {"ligar": "Ligar", "whatsapp": "WhatsApp", "email": "E-mail", "visita": "Visita",
                "proposta": "Proposta", "outro": "Outro"}

VARIAVEIS = {"{titulo}": "título do negócio ou da proposta", "{etapa}": "etapa do negócio",
             "{prazo}": "data do prazo (fechamento ou validade)", "{dias}": "dias configurados na regra"}

# Modelos prontos: um clique cria a regra já preenchida (o usuário revisa e salva).
MODELOS = [
    {"id": "parado", "nome": "Cobrar negócio parado", "descricao": "Negócio 5 dias sem atividade → tarefa de ligar.",
     "gatilho": "negocio_parado", "params": {"dias": 5},
     "acoes": [{"tipo": "tarefa", "titulo": "Retomar contato: {titulo}", "tarefa": "ligar", "em_dias": 0}]},
    {"id": "followup", "nome": "Follow-up de proposta", "descricao": "Proposta 3 dias sem resposta → tarefa de follow-up.",
     "gatilho": "proposta_sem_resposta", "params": {"dias": 3},
     "acoes": [{"tipo": "tarefa", "titulo": "Follow-up da proposta {titulo}", "tarefa": "whatsapp", "em_dias": 0}]},
    {"id": "abriu", "nome": "Cliente abriu a proposta", "descricao": "Abriu o link → ligar em seguida (lead quente).",
     "gatilho": "proposta_aberta", "params": {},
     "acoes": [{"tipo": "tarefa", "titulo": "Ligar agora: abriu a proposta {titulo}", "tarefa": "ligar", "em_dias": 0}]},
    {"id": "vencendo", "nome": "Proposta vencendo", "descricao": "Faltam 2 dias para vencer → lembrete.",
     "gatilho": "proposta_vencendo", "params": {"dias": 2},
     "acoes": [{"tipo": "tarefa", "titulo": "Proposta {titulo} vence em {prazo}", "tarefa": "ligar", "em_dias": 0}]},
    {"id": "fechamento", "nome": "Lembrete de fechamento", "descricao": "3 dias antes da previsão → tarefa.",
     "gatilho": "fechamento_proximo", "params": {"dias": 3},
     "acoes": [{"tipo": "tarefa", "titulo": "Fechamento previsto para {prazo}: {titulo}", "tarefa": "ligar", "em_dias": 0}]},
    {"id": "respondeu", "nome": "Respondeu → negociação", "descricao": "Respondeu e-mail → nota e etiqueta “Respondeu”.",
     "gatilho": "email_respondido", "params": {},
     "acoes": [{"tipo": "etiqueta", "etiqueta": "Respondeu"}, {"tipo": "nota", "texto": "Respondeu um e-mail (automação)."}]},
    {"id": "quente", "nome": "Lead quente → ligar hoje", "descricao": "Lead ficou quente → tarefa de ligar para o dono.",
     "gatilho": "lead_quente", "params": {},
     "acoes": [{"tipo": "tarefa", "titulo": "Lead quente: ligar para {titulo}", "tarefa": "ligar", "em_dias": 0},
               {"tipo": "etiqueta", "etiqueta": "Lead quente"}]},
    {"id": "ganho", "nome": "Pós-venda do cliente novo", "descricao": "Negócio ganho → etiqueta Cliente e tarefa de onboarding.",
     "gatilho": "negocio_ganho", "params": {},
     "acoes": [{"tipo": "etiqueta", "etiqueta": "Cliente"},
               {"tipo": "tarefa", "titulo": "Boas-vindas e onboarding: {titulo}", "tarefa": "ligar", "em_dias": 1}]},
]
