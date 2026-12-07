# Análise do CRM atual (Digital Funnel) — base para o novo sistema

> Fonte: gravação de tela de 07/12/2026 (4min48s, ~25 telas). Dados pessoais de clientes/leads foram omitidos de propósito.

## 0. Constatação importante

A URL (`app.digitalfunnel.io/v2/location/<id>/...`), a estrutura de menus e os termos traduzidos automaticamente
("Oleodutos" = *Pipelines*, "Digitar" = *Type*, "Encomendado" = *Ordered*, "Dados" = *Date*) indicam que o
Digital Funnel é um **white-label do GoHighLevel**. Ou seja: você hoje paga por uma plataforma genérica
americana, traduzida pela metade, com ~25 módulos, dos quais usa de verdade uns 8.

Isso é a nossa oportunidade: **um sistema brasileiro, enxuto, focado em quem vende B2B por e-mail + WhatsApp + proposta.**

---

## 1. Como você usa hoje (o que o vídeo mostra)

### Multiempresa (subcontas)
- Duas empresas na mesma conta: **KOLP** (São Paulo) e **CADDI** (Barueri), trocadas pelo seletor no topo do menu.
- ➜ O novo sistema precisa nascer **multiempresa / multi-tenant** (também é requisito para vender).

### Painel de controle (Dashboard)
- Widgets: status das oportunidades (abertas x perdidas), valor de oportunidade, taxa de conversão,
  funil por etapa, distribuição por etapas, tarefas, ações manuais, Google Analytics, Google Business,
  **pontuação de entregabilidade de e-mail (29 — "Ruim")**, eficiência de vendas.
- Na prática: quase tudo zerado ou "conexão expirada". O dashboard não mostra o que importa para o seu negócio.

### Leads / Pipelines (kanban)
Pipelines encontrados:
| Pipeline | Etapas vistas |
|---|---|
| Prospecção de E-mail | Lead (7.209) → Abordagem → Relacionamento → Agenda de Chamada → Qualificação → Não qualificado… |
| Vendas e Negociações | … → Proposta Enviada → Negociação → Contrato Enviado → Fechamento |
| Fase Sistemas \| Follow UP (KOLP) | Follow Up 1 (1 dia) → 2 (3 dias) → 3 (7 dias) → 4 (15 dias) → Perdido / Ganho |
| Arquivados, Clientes, Cartas | — |

- Cartão do lead: nome, nome comercial, fonte, valor, motivo da perda + ícones de ação rápida
  (ligar, WhatsApp, tarefas, notas, agenda). Cartão é **personalizável** (escolher campos, layout padrão/compacto).
- Abas: Leads, Previsão, Pipelines, Ações em massa. Visão kanban e lista. Importação.

### Conversas (inbox unificada)
- Caixa de entrada da equipe (não lidos, todos, recentes, marcados) + chat + painel lateral do contato.
- Canais por mensagem: SMS, WhatsApp, E-mail, **WhatsApp Não Oficial**, comentário interno.
- Painel lateral: dados do contato, DND, tags, oportunidades, tarefas, notas, documentos, pagamentos, agendamentos.
- ➜ É aqui que o comercial acontece ("vou elaborar sua proposta e qualquer dúvida falamos no WhatsApp").

### WhatsApp Não Oficial (integração externa)
- 1 número conectado, **3.435 mensagens/30 dias** (1.819 enviadas, 1.616 recebidas). Também iMessage e SMS (beta).
- ➜ O WhatsApp é o seu canal nº 1 e no Digital Funnel ele é um "puxadinho" (página externa embutida).

### Contatos
- Listas inteligentes por segmento (ex.: várias listas "CONTABILIDADE…"), milhares de contatos, filtros, colunas,
  tarefas, empresas, campos personalizados. Importação via CSV (vários lotes de 1.500–8.000 contatos) e HubSpot.

### Marketing por e-mail (uso mais pesado)
- **44 sequências** tipo "Campanha – Nuvem para Contabilidades SC/PR/RS/RJ 2026", cada uma com 4–5 e-mails
  espaçados (29/ago → 1/set → 5/set → 8/set → 13/set), condição "e-mail anterior foi entregue".
- Modelos de e-mail ("Seu escritório ainda depende de servidor físico?", "Fechamento", etc.), editor com IA.
- Estatísticas: **12.246 enviados, 11.756 entregues, 1.081 abertos (~10%), 0 cliques**, 486 descadastros/devolvidos, 612 falhas.
- Serviços de e-mail: domínio dedicado `grupocaddi.com.br`, Google Postmaster **desconectado**, avaliação de risco, bounce.

### Automações
Apenas 3 fluxos:
1. **Lead abriu um e-mail → vira Oportunidade** (publicado, 7.300 inscritos)
2. **Mudar de pipeline: Prospecção → Vendas e Negociações** (publicado)
3. **Respondeu e-mail → recebe tag → sai da cadência** (rascunho)

Construtor visual (gatilho → ações → fim), histórico de inscrições, registros de execução.

### Outros módulos vistos
- **Calendários**: 1 calendário "Comercial" (1h, reserva coletiva), visão semanal.
- **Planejador social**: posts da CADDI no Facebook/Instagram (carrosséis "Sempre no ar", "Menos custos", "Dados seguros"…).
- **Mídia Drive**: artes da marca.
- **Campos personalizados**: logotipo, domínio, interesses, etapa do pipeline, campanha, ID da campanha, estado, campos de projeto.
- **Relatórios**: 3 relatórios personalizados simples.
- **Agentes de IA / AI Studio**: disponíveis, **não usados**.
- Menus presentes e aparentemente sem uso: Jobs/Empregos, Projetos, Pagamentos, Sites, Assinaturas, Reputação, Marketplace.

---

## 2. Diagnóstico — o que manter, melhorar e eliminar

### ✅ Manter (o que funciona e você usa)
- Kanban de pipelines com cartão personalizável e ações rápidas.
- Inbox unificada com painel do contato ao lado.
- Sequências de e-mail com cadência e condições.
- Automações visuais simples (gatilho → ação).
- Multiempresa com troca rápida.
- Listas inteligentes de contatos + importação CSV.

### 🔧 Melhorar muito
| Problema observado | Como fazer melhor |
|---|---|
| Tradução automática ruim ("Oleodutos", "Digitar") | Produto nativo em PT-BR, linguagem do vendedor brasileiro |
| Dashboard genérico e zerado | Painel comercial de verdade: leads → reuniões → propostas → fechamentos, por vendedor/campanha/UF |
| Entregabilidade ruim (nota 29, 0% de cliques) | Módulo de saúde de envio: aquecimento de domínio, rodízio de remetentes, limite diário, alerta de bounce |
| WhatsApp como integração externa | WhatsApp **nativo** (oficial API + não oficial), com cadência, templates e automações |
| "Abriu e-mail → vira oportunidade" (abertura é sinal fraco, Apple/Gmail falseiam) | **Lead scoring** combinando abertura, clique, resposta, visita ao site e WhatsApp |
| Proposta é feita fora do CRM ("vou elaborar sua proposta") | **Módulo de Propostas** integrado: gera do template, envia, rastreia visualização, aceite/assinatura, vira contrato |
| 25+ itens no menu, metade sem uso | Módulos que se ligam/desligam por empresa (ecossistema) |
| Telas lentas (muitos carregamentos vistos no vídeo) | Front moderno e rápido |

### ❌ Não precisamos copiar (pelo menos no início)
Sites/funis, reputação, assinaturas/comunidades, jobs, marketplace de apps, iMessage.

---

## 3. Proposta de ecossistema de módulos

```
                    ┌────────────────────────────┐
                    │   NÚCLEO (Core)            │
                    │ empresas · usuários ·      │
                    │ permissões · contatos ·    │
                    │ empresas-cliente · campos  │
                    │ personalizados · tags      │
                    └─────────────┬──────────────┘
     ┌──────────────┬─────────────┼──────────────┬───────────────┐
     ▼              ▼             ▼              ▼               ▼
 COMERCIAL      CONVERSAS     MARKETING      PROPOSTAS       AUTOMAÇÕES
 pipelines      inbox única   sequências     templates       gatilho→ação
 kanban/lista   WhatsApp      e-mail         geração         cadências
 tarefas        e-mail        entregab.      envio/rastreio  multicanal
 agenda         notas         listas/segm.   aceite/assin.   webhooks
 previsão       internos      social (fase2) contrato        
     └──────────────┴─────────────┼──────────────┴───────────────┘
                                  ▼
                    ┌────────────────────────────┐
                    │ INTELIGÊNCIA               │
                    │ dashboards · relatórios ·  │
                    │ lead scoring · IA (resumo, │
                    │ redação, qualificação)     │
                    └────────────────────────────┘
```

### Sugestão de MVP (fase 1) — o que substitui o Digital Funnel no seu dia a dia
1. Núcleo multiempresa (KOLP + CADDI) com contatos, empresas, campos personalizados, importação CSV.
2. Pipelines kanban (com os seus pipelines atuais já pré-configurados).
3. Inbox com WhatsApp + e-mail.
4. **Propostas** (o diferencial — e o nome do repositório 😉).
5. Dashboard comercial.

Fase 2: sequências de e-mail + entregabilidade, automações visuais, lead scoring.
Fase 3: social, IA avançada, white-label para revenda, cobrança/assinatura dos clientes.

---

## 4. Perguntas em aberto (para fecharmos o escopo)
1. Do que você **mais gosta** no Digital Funnel? E o que **mais te irrita**?
2. Quantos usuários vão usar internamente (KOLP + CADDI)?
3. WhatsApp: vai seguir no não oficial, migrar para API oficial (Meta), ou os dois?
4. Como é a proposta hoje (Word/PDF? tem modelo padrão? assinatura digital?)
5. Para vender: o cliente-alvo são escritórios de contabilidade, PMEs em geral, ou agências?
6. Preferência de tecnologia/hospedagem? (sugestão: Next.js + Supabase/PostgreSQL, que é rápido de construir e escala bem)
