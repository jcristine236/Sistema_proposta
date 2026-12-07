# Escopo — Plataforma comercial e marketing (CRM + Propostas)

> Versão 1 · 07/12/2026 · Documento de escopo (sem implementação ainda).
> Base: [01-analise-digital-funnel.md](01-analise-digital-funnel.md) e [02-plano-ecossistema-crm-propostas.md](02-plano-ecossistema-crm-propostas.md).

## 1. Princípio central

**Cada módulo funciona de forma independente, mas todos ficam no mesmo painel e no mesmo login.**

Na prática:
- Uma empresa pode contratar **só Propostas**, **só CRM**, ou qualquer combinação — e cada módulo funciona sozinho.
- Quando dois módulos estão ligados, eles **se enriquecem** (ex.: proposta aceita move o negócio no funil),
  mas nenhum **depende** do outro para funcionar.
- Desligar um módulo não quebra os outros nem apaga dados.

## 2. Regras de arquitetura (o "contrato" de um módulo)

### 2.1 O que é compartilhado (a plataforma — `nucleo/` e `painel/`)
| Item | Onde |
|---|---|
| Login, sessão, senha, bloqueio por tentativas | `nucleo` |
| Empresas (tenants), marca/tema, domínio | `nucleo` |
| Usuários, vínculo com empresas, permissões por módulo e ação | `nucleo` |
| Auditoria, uploads, limites de taxa, segurança | `nucleo` |
| **Contatos e empresas-cliente** (cadastro único) | `nucleo` → app `contatos` (ver 2.4) |
| Casca do painel: menu lateral, troca de empresa, topo, notificações | `painel` |
| **Barramento de eventos** entre módulos | `nucleo/eventos.py` (novo) |
| Módulos contratados por empresa | `Empresa.modulos` (novo campo) |

### 2.2 O que cada módulo tem (e não divide com ninguém)
Cada módulo é um app Django com:
- **models próprios** (tabelas com prefixo do app);
- **urls próprias** sob `/admin/<modulo>/…`;
- **templates, estáticos e testes próprios**;
- um **manifesto** (`<app>/modulo.py`) que declara:
  - `chave`, `nome`, `ícone`, `ordem` e itens de **menu**;
  - **ações de permissão** (ver/criar/editar/excluir + específicas);
  - **eventos que publica** e **eventos que escuta**;
  - **widgets** que oferece para o painel inicial e para a ficha do contato.

O painel monta menu, permissões e widgets **lendo os manifestos** dos módulos ligados para a empresa ativa.

### 2.3 Como os módulos conversam
1. **Nunca** um módulo importa models de outro módulo (só do `nucleo`/`contatos`).
2. Integração é feita por **eventos** publicados no barramento:
   `publicar("propostas.aceita", empresa, dados)` → quem escuta reage, se estiver ligado.
3. Referências cruzadas usam **IDs "soltos"** (ex.: `negocio_id` guardado na proposta como texto, sem chave estrangeira),
   para que apagar/desligar um módulo não afete o outro.
4. Widgets na tela de outro módulo (ex.: "Propostas deste negócio" dentro do cartão do CRM) são
   **fornecidos pelo módulo dono do dado**; se ele estiver desligado, o widget simplesmente não aparece.

### 2.4 Contatos: o único dado realmente compartilhado
Hoje `propostas.Contato` pertence ao módulo de propostas. Ele vira o app **`contatos`**, parte da plataforma
(todo módulo precisa saber "com quem está falando"). Propostas continua usando-o normalmente.

### 2.5 Ajuste necessário no sistema atual
As telas de propostas e modelos estão dentro do app `painel`. Para valer a regra 2.2,
elas passam a morar no app `propostas` (ou `propostas_painel`), e o `painel` fica só com a casca.
É uma mudança de organização, sem alterar o comportamento — coberta pelos testes atuais.

## 3. Catálogo de módulos

| Chave | Módulo | Funciona sozinho? | Fica mais forte com… |
|---|---|---|---|
| `propostas` | Propostas (existente) | Sim | Comercial, Conversas |
| `comercial` | Funis, negócios, tarefas, agenda | Sim | Propostas, Conversas, Marketing |
| `conversas` | Inbox WhatsApp (Evolution) + e-mail | Sim | Comercial, Automações |
| `marketing` | Campanhas e sequências de e-mail | Sim | Comercial, Automações |
| `social` | Posts e métricas de redes sociais | Sim | Relatórios |
| `automacoes` | Gatilho → condição → ação | Sim (sobre os módulos ligados) | Todos |
| `relatorios` | Dashboards e relatórios | Sim (sobre os módulos ligados) | Todos |

## 4. Escopo da Fase 1 — Plataforma + Contatos + Comercial

### 4.1 Plataforma
- [ ] `Empresa.modulos`: lista de módulos ligados; tela de super admin para ligar/desligar.
- [ ] Manifesto de módulo + registro automático (menu, permissões, widgets).
- [ ] Barramento de eventos (síncrono na Fase 1, com registro em tabela para auditoria/reprocessamento).
- [ ] Perfis de permissão atualizados (Administrador, Gerente, Vendedor, Leitura) cobrindo os novos módulos.
- [ ] Página inicial com widgets dos módulos ligados.

### 4.2 Contatos
- [ ] **Pessoas** e **empresas-cliente** (uma empresa tem várias pessoas).
  Campos: nome, cargo, e-mail(s), WhatsApp/telefone(s), CNPJ, razão social, cidade/UF, origem, responsável, tags, status (lead/cliente/inativo).
- [ ] **Campos personalizados** por empresa (texto, número, data, lista, sim/não).
- [ ] **Tags** com cor.
- [ ] Lista com busca, filtros combináveis, colunas configuráveis, ações em massa (tag, responsável, excluir, exportar).
- [ ] **Listas inteligentes** (filtros salvos).
- [ ] **Importação CSV/Excel** com mapeamento de colunas, prévia, detecção de duplicados (e-mail/telefone/CNPJ) e histórico.
- [ ] Exportação CSV/Excel.
- [ ] **Ficha do contato**: dados, linha do tempo unificada (eventos de todos os módulos ligados), notas, tarefas, widgets dos módulos.
- [ ] Migração dos contatos atuais de `propostas.Contato` sem perda.

### 4.3 Comercial (funis)
- [ ] **Vários funis por empresa**, com etapas configuráveis (nome, cor, ordem, probabilidade %, tipo: aberta/ganho/perdido).
- [ ] Funis iniciais sugeridos (editáveis): *Prospecção*, *Vendas e Negociações*, *Follow-up*.
- [ ] **Negócio**: título, contato/empresa-cliente, valor mensal + valor único, responsável, origem, previsão de fechamento, tags, campos personalizados, motivo de perda.
- [ ] **Kanban** com arrastar e soltar, totais por etapa (quantidade e valor), filtros (responsável, tag, origem, período), busca.
- [ ] **Cartão personalizável** (escolher campos e layout padrão/compacto) e ações rápidas (WhatsApp, e-mail, tarefa, nota).
- [ ] Visão **lista** com ordenação e exportação.
- [ ] **Ganho / perdido** com motivo obrigatório na perda (motivos cadastráveis).
- [ ] **Tarefas** (ligar, reunião, e-mail, WhatsApp, outro) com prazo, responsável, lembrete e lista "Minhas tarefas" (hoje / atrasadas / próximas).
- [ ] **Previsão** de receita por mês (valor × probabilidade da etapa).
- [ ] Histórico de mudanças de etapa (para medir tempo em cada etapa).
- [ ] Importação de negócios via CSV (com o mesmo assistente dos contatos).

### 4.4 Integração Comercial ↔ Propostas (só quando os dois estão ligados)
| Evento publicado por Propostas | Reação do Comercial (configurável por funil) |
|---|---|
| `propostas.publicada` | Vincula ao negócio; move para etapa "Proposta enviada"; valor do negócio = valor da proposta |
| `propostas.aberta` (1ª vez) | Move para "Proposta visualizada"; registra na linha do tempo |
| `propostas.comentada` | Cria tarefa "Responder comentário" para o responsável |
| `propostas.aceita` | Move para "Contrato enviado" |
| `propostas.contrato_assinado` | Marca **Ganho**; contato vira **Cliente** |
| `propostas.recusada` | Marca **Perdido** com o motivo da recusa |
| `propostas.expirando` | Cria tarefa de follow-up |

E no sentido contrário:
- Botão **"Gerar proposta"** no negócio → abre o formulário de propostas já com contato, empresa e responsável (via parâmetros, sem import de models).
- Widget **"Propostas"** no cartão/ficha do negócio, fornecido pelo módulo de propostas.

### 4.5 Fora da Fase 1 (fica para as próximas)
Inbox/WhatsApp (Fase 2) · campanhas e sequências de e-mail (Fase 3) · construtor de automações (Fase 4) ·
redes sociais e relatórios avançados (Fase 5) · cadastro self-service, planos e cobrança (Fase 6) ·
importação dos dados reais do Digital Funnel (quando houver os CSVs).

### 4.6 Critérios de aceite da Fase 1
1. Uma empresa com só **Propostas** ligado continua exatamente como hoje (todos os testes atuais passam).
2. Uma empresa com só **Comercial** ligado usa funis e contatos sem nenhuma tela ou erro de Propostas.
3. Com os dois ligados, o ciclo *negócio → proposta → aberta → aceita → assinada → ganho* acontece sem ação manual.
4. Desligar um módulo esconde menu, widgets e permissões dele, sem apagar dados; religar restaura tudo.
5. Um usuário vendedor só vê os próprios negócios (quando configurado), como já ocorre com propostas.
6. Importar um CSV de 10 mil contatos funciona com prévia, duplicados identificados e relatório de erros.

## 5. Perguntas para fechar a Fase 1
1. Os **funis iniciais** (Prospecção, Vendas e Negociações, Follow-up) servem para as três empresas, ou cada uma tem os seus?
2. Vendedor deve ver **só os próprios negócios** ou os de toda a equipe?
3. Precisa de **agenda/calendário** já na Fase 1 (reuniões ligadas ao negócio), ou só tarefas com data?
4. Quais **campos personalizados** são indispensáveis no lead hoje (ex.: nº de CNPJs, sistema contábil usado, nº de usuários)?
