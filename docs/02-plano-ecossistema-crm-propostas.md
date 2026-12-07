# Plano do ecossistema: CRM + Marketing + Propostas

> Decisões do dono do produto (07/12/2026):
> - O que mais agrada no Digital Funnel: **tudo num painel só** — kanban, WhatsApp, e-mail com domínio próprio,
>   posts e relatórios de redes sociais, contatos, campanhas, relatórios.
> - Propostas: **o sistema de propostas deste repositório** (branches `dev`/`prod`) é a ferramenta oficial.
> - WhatsApp: **continua não oficial** (Evolution API, já suportada pelo sistema de propostas).
> - Público: uso próprio (CADDI, KOLP, FASE) e depois **venda para qualquer empresa ou agência** (SaaS multiempresa).

## 1. Decisão de arquitetura: uma plataforma, vários módulos

**Recomendação: construir o CRM dentro do mesmo projeto Django das propostas**, como novos apps,
e não um sistema separado.

| | Mesmo projeto (recomendado) | Sistemas separados + API |
|---|---|---|
| Login, empresas, usuários, permissões | Reaproveita o que já existe (`nucleo/`) | Duplica ou exige SSO |
| Contato/cliente | Um cadastro só | Sincronização entre bancos |
| Proposta ↔ negócio no funil | Chave estrangeira direta | Webhooks, risco de divergência |
| Tema/marca por empresa, auditoria, segurança | Já prontos | Refazer |
| Vender como produto | Liga/desliga módulos por empresa | Dois produtos para cobrar e manter |

O sistema de propostas já foi desenhado para isso: `Empresa` = tenant, `Usuario.super_admin` previsto
"para uso futuro como produto", permissões por módulo em `nucleo/permissoes.py`.

## 2. Mapa de módulos (apps Django)

```
nucleo/        (existe)  empresas · usuários · permissões · auditoria · tema · segurança
contatos/      (novo)    pessoas + empresas-cliente, campos personalizados, tags, listas inteligentes,
                         importação CSV, linha do tempo unificada  ← evolui o propostas.Contato
comercial/     (novo)    pipelines, etapas, negócios (kanban/lista), tarefas, agenda, previsão
propostas/     (existe)  modelos, propostas, rastreio, aceite, D4Sign  ← passa a nascer do negócio
conversas/     (novo)    inbox unificada: WhatsApp (Evolution), e-mail (SMTP/IMAP do domínio), notas internas
marketing/     (novo)    campanhas e sequências de e-mail com domínio próprio, entregabilidade, descadastro
social/        (novo)    agendamento de posts e métricas (Facebook, Instagram, LinkedIn…)
automacoes/    (novo)    gatilho → condição → ação (entre todos os módulos)
relatorios/    (novo)    dashboards e relatórios por empresa, vendedor, campanha, canal
```

Cada empresa terá `Empresa.modulos` (quais módulos contratou) — base para planos de assinatura.

## 3. Onde CRM e Propostas se encontram (o diferencial)

```
Lead (contato) ──► Negócio no funil ──► [Gerar proposta] ──► Proposta publicada
                                                                   │
        ┌──────────────────────────────────────────────────────────┤ eventos já existentes
        ▼                                                          ▼
  Linha do tempo do contato                         Negócio anda sozinho no funil
  "abriu a proposta 3x, leu 6 min,                 Publicada  → etapa "Proposta enviada"
   passou 4 min no Investimento"                   Aberta     → etapa "Proposta visualizada"
        │                                          Aceita     → "Contrato enviado" (D4Sign)
        ▼                                          Assinada   → "Ganho" + contato vira Cliente
  Aviso no WhatsApp do vendedor                    Recusada   → "Perdido" com o motivo da recusa
  + pontuação do lead sobe                         Expirando  → tarefa de follow-up automática
```

- Botão **"Gerar proposta"** no cartão do negócio: já preenche cliente, contato, valor estimado e vendedor.
- O valor do negócio passa a ser o valor real da proposta (mensal + único).
- Comentários do cliente na proposta caem na **inbox** como mensagem.
- Relatório comercial completo: lead → reunião → proposta → aberta → aceita → assinada, com tempos de cada etapa.

## 4. Fases de entrega

| Fase | Entrega | Substitui no Digital Funnel |
|---|---|---|
| **1. Comercial** | `contatos` + `comercial` (pipelines kanban, negócios, tarefas) + integração com propostas + importação CSV do Digital Funnel | Contatos, Leads/Pipelines, Painel |
| **2. Conversas** | Inbox com WhatsApp (Evolution: receber e enviar) + e-mail + notas | Conversas, WhatsApp não oficial |
| **3. Marketing** | Campanhas e sequências de e-mail com domínio próprio, descadastro, entregabilidade, estatísticas | Marketing → E-mails |
| **4. Automações** | Construtor gatilho/ação (ex.: "respondeu → sai da cadência", "abriu proposta → tarefa") | Automações |
| **5. Social + Relatórios** | Agendamento de posts, métricas das redes, dashboards configuráveis | Planejador social, Relatórios |
| **6. Produto (SaaS)** | Cadastro self-service de empresas, planos por módulo, cobrança, white-label para agências | — |

Ao fim da fase 2 o uso diário já pode sair do Digital Funnel; as fases 3–5 eliminam a assinatura de vez.

## 5. Pontos técnicos a resolver

- **Tarefas em segundo plano**: sequências, envios agendados e recebimento de WhatsApp precisam de um worker
  (sugestão: Django-Q2 usando o próprio PostgreSQL — roda bem no Windows, sem Redis).
- **Inbox em tempo real**: atualização por polling curto/SSE com htmx (sem reescrever o front).
- **E-mail em massa com domínio próprio**: o SMTP atual serve para avisos; campanhas exigem um provedor de envio
  (Amazon SES, Brevo ou Resend) com SPF/DKIM/DMARC e domínio de envio separado para proteger o domínio principal.
- **Migração do Digital Funnel**: exportar contatos e oportunidades em CSV e importar com mapeamento de campos/etapas.
- **Servidor**: hoje Windows + waitress + Caddy. Funciona para a fase 1–2; para vender como SaaS, avaliar Linux/nuvem.
- O desenvolvimento do CRM parte do branch `dev` do sistema de propostas.
