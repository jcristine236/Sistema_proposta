# Levantamento: Marketing, canais e busca de leads

Dezembro de 2026. Avalia o que é preciso para cada item pedido, o que depende de terceiros
(aprovações, contas, custos) e em que ordem fazer. Preços e regras das plataformas mudam:
confirmar na página oficial de cada uma antes de contratar.

## Resumo

| Item | Depende de terceiros? | Aprovação externa | Custo variável | Esforço* | Risco |
|---|---|---|---|---|---|
| 0. Base: fila de envios e webhooks | Não | — | — | 1–2 sem | baixo |
| 1. Modelos de e-mail | Não | — | — | 1 sem | baixo |
| 2. E-mail marketing (campanhas) | Provedor de envio | Domínio com SPF/DKIM/DMARC | por e-mail enviado | 3–4 sem | médio (reputação) |
| 3. Cadências (sequências) | Item 2 | — | — | 2–3 sem | baixo |
| 4. Leitura de e-mail (caixa no CRM) | Google / Microsoft ou IMAP | Google exige verificação e auditoria anual para ler Gmail de clientes | auditoria anual (Google) | 3–4 sem | médio |
| 5. WhatsApp oficial (API da Meta) | Meta | Verificação da empresa no Meta Business + modelos aprovados | por mensagem enviada | 3–4 sem | baixo |
| 6. WhatsApp não oficial | Serviço à parte (Node) | — | servidor | 2–3 sem | **alto: número pode ser banido** |
| 7. Caixa de conversas única | Itens 4, 5 e 6 | — | — | 2–3 sem | baixo |
| 8. Publicações em redes sociais | Meta, Google, YouTube, LinkedIn | Revisão do app em cada uma | — | 2 sem por rede | médio (aprovações demoram) |
| 9. Busca de leads | Base pública do CNPJ (grátis) e, opcional, Google Places (pago) | — | consultas ao Google | 3–4 sem | baixo |

\* Esforço de desenvolvimento estimado, uma pessoa, já com testes. Não inclui o tempo de espera das
aprovações externas, que corre em paralelo e pode levar de dias a semanas.

## 0. Pré-requisito: fila de tarefas e endereço público

Hoje o sistema só responde a quem acessa a tela. Campanhas, cadências, leitura de caixa e
publicações agendadas precisam de **trabalho em segundo plano** (enviar 5.000 e-mails aos poucos,
checar a caixa a cada minuto, publicar às 9h).

- **Fila no próprio PostgreSQL** (tabela de tarefas + um processo "trabalhador" rodando como
  serviço do Windows, igual ao Django hoje). Evita instalar Redis no servidor Windows.
- **Agendador**: o mesmo trabalhador roda tarefas por horário (cadências, publicações, limpeza).
- **Webhooks**: WhatsApp oficial, provedor de e-mail (aberturas, cliques, devoluções) e D4Sign
  avisam o sistema por um endereço HTTPS público. O Caddy já dá isso; só abrir as rotas.
- **Cofre de credenciais**: tokens de Gmail, Meta, LinkedIn etc. guardados criptografados por
  empresa (cada cliente do SaaS conecta as próprias contas).

## 1. Modelos de e-mail

Editor de e-mail por blocos (como o editor de propostas), com variáveis do contato e do negócio
(`{{contato.nome}}`, `{{negocio.valor}}`), prévia em celular/computador e envio de teste.
Reaproveita a marca da empresa (cores, logo). Não depende de ninguém de fora.

## 2. E-mail marketing (campanhas)

**O que precisa:**
- **Provedor de envio** (não usar o SMTP comum, que é bloqueado em volume). Opções:
  Amazon SES (mais barato, mais técnico), Brevo, SendGrid ou Mailgun. Um único provedor serve
  todas as empresas, cada uma com o próprio domínio remetente.
- **Domínio autenticado**: SPF, DKIM e DMARC no DNS de cada empresa (CADDI, KOLP, FASE e,
  no SaaS, de cada cliente). O sistema mostra os registros a criar e confere se estão certos.
- **Regras de Gmail/Yahoo para quem envia em volume**: descadastro em um clique, taxa de
  reclamação baixa, autenticação. O sistema precisa cumprir isso automaticamente.
- **LGPD**: o campo "aceita marketing" e a base legal já existem no contato; campanhas só vão
  para quem pode receber, e o descadastro atualiza o contato.

**O que construir:** listas/segmentos (por etiqueta, etapa do funil, campo personalizado),
agendamento, envio em lotes, aquecimento de domínio novo, relatório de entregues, aberturas,
cliques, devoluções e descadastros, tudo na linha do tempo do contato.

## 3. Cadências (sequências)

Sequência de passos com intervalos: e-mail → espera 2 dias → tarefa "ligar" → e-mail → WhatsApp.
Para automaticamente quando o contato responde, agenda reunião, aceita a proposta ou se
descadastra. Usa os eventos que já existem (proposta aberta/aceita, mudança de etapa) como
gatilhos de entrada e saída. Os passos de WhatsApp dependem do item 5 ou 6.

## 4. Leitura de e-mail (caixa dentro do CRM)

Mostrar no contato os e-mails trocados e permitir responder pelo sistema.

| Caminho | Como funciona | Exigência |
|---|---|---|
| Gmail / Google Workspace (API) | Cada vendedor conecta a conta | Ler a caixa é escopo "restrito": para uso por clientes do SaaS o Google exige verificação do app e auditoria de segurança (CASA) **anual**, feita por auditor credenciado |
| Microsoft 365 / Outlook (Graph) | Cada vendedor conecta a conta | Consentimento do administrador do domínio do cliente; sem auditoria paga |
| IMAP/SMTP | Usuário informa servidor e senha de app | Funciona com qualquer provedor, inclusive Hostgator; menos elegante, sem custo de aprovação |

**Sugestão:** começar por IMAP (resolve CADDI/KOLP/FASE já) e Microsoft; deixar Gmail via API
para quando o SaaS tiver clientes suficientes para pagar a auditoria anual.

## 5. WhatsApp oficial (API da Meta)

- **Conta**: Meta Business verificada, número dedicado (sai do WhatsApp do celular) e um app na
  Meta. Pode ser direto pela Meta (Cloud API) ou por um parceiro (BSP), que facilita a adesão
  dos clientes do SaaS.
- **Regras**: fora da janela de 24 horas depois da última mensagem do cliente, só se envia
  **modelo aprovado** pela Meta. Dentro da janela, conversa livre.
- **Custo**: cobrança **por mensagem** desde julho/2025, com preço diferente para marketing,
  utilidade e autenticação. Marketing é a categoria mais cara. A Meta anunciou cobrança em reais
  para o Brasil e mudanças a partir de outubro/2026: conferir a tabela oficial atual.
- **Vantagem**: sem risco de banimento por usar API, vários atendentes no mesmo número,
  webhooks confiáveis.

## 6. WhatsApp não oficial

Conecta o WhatsApp comum (lendo o QR code) por bibliotecas que imitam o WhatsApp Web
(Baileys, Evolution API, WPPConnect). Roda como **serviço separado em Node.js** (Docker),
que conversa com o Django por webhook.

- **Risco principal**: vai contra os termos do WhatsApp. O número pode ser **banido**, com mais
  chance em disparo em massa para quem não salvou o contato. Num SaaS, o risco passa a ser do
  cliente, então precisa de aviso claro e aceite.
- **Uso recomendado**: atendimento um-a-um e histórico no CRM; **sem** campanhas em massa.
  Campanhas e cadências de WhatsApp em volume só pelo oficial.
- **Infraestrutura**: o servidor Windows precisa de Docker (ou um servidor Linux pequeno só
  para isso), e cada número conectado é uma sessão para monitorar (cai, pede QR de novo).

## 7. Caixa de conversas única

Uma tela com WhatsApp (oficial e não oficial) e e-mail: conversa por contato, atribuição a um
atendente, respostas rápidas, anexos, transferir, marcar como resolvida e criar negócio/tarefa a
partir da conversa. Tudo cai na linha do tempo do contato. Depende dos itens 4–6.

## 8. Publicações em redes sociais

Agendar e publicar a partir do sistema, com calendário e relatório de alcance.

| Rede | API | O que exige |
|---|---|---|
| Facebook e Instagram | Graph API da Meta | Página e Instagram profissional ligados; app da Meta com revisão das permissões de publicação |
| LinkedIn (página da empresa) | Community Management API | App novo só para isso, página verificada, aprovação em duas fases (Development → Standard) com vídeo mostrando o uso; se negar, precisa criar outro app |
| YouTube | YouTube Data API | Projeto no Google Cloud; cota diária de uso; vídeos enviados por app não auditado ficam privados até a auditoria |
| Google (Perfil da Empresa) | Business Profile API | Pedido de acesso à API aprovado pelo Google |

Cada rede é independente: dá para começar por Meta (onde está o volume) e ir somando.
As aprovações podem levar semanas, então vale pedir cedo, antes de terminar o código.

## 9. Busca de leads dentro do sistema

- **Base pública do CNPJ (Receita Federal, grátis)**: publicada mensalmente, com todos os
  estabelecimentos (CNAE, cidade, UF, porte, data de abertura, situação, telefone e e-mail
  cadastrais). O sistema baixa e importa a base no PostgreSQL uma vez por mês (dezenas de GB
  descompactados: precisa de disco no servidor) e oferece filtros como "clínicas em Campinas,
  abertas há mais de 2 anos, ativas". Um clique transforma o resultado em contato + negócio.
- **Google Places (pago por consulta)**: complementa com site, avaliações e telefone atualizado
  de empresas encontradas no mapa ("contabilidade perto de X").
- **Fornecedores pagos de dados de contato** (decisores, e-mails corporativos): só se a base
  pública não bastar.
- **LinkedIn**: não há API para buscar pessoas/empresas; extrair dados do site viola os termos.
  Fica de fora.
- **LGPD**: prospecção B2B pode usar legítimo interesse, desde que se registre a origem do dado
  (o contato já tem o campo "origem") e se ofereça descadastro na primeira abordagem.

## Ordem sugerida

1. **Base** (fila, webhooks, cofre de credenciais). Em paralelo, **pedir as aprovações**:
   Meta Business (WhatsApp e Instagram/Facebook) e LinkedIn.
2. **Modelos de e-mail + E-mail marketing + Cadências** (entrega valor sem esperar ninguém).
3. **Busca de leads** com a base do CNPJ (alimenta as cadências).
4. **WhatsApp oficial** + **caixa de conversas** (com e-mail por IMAP/Microsoft).
5. **WhatsApp não oficial** só para atendimento, com aviso de risco.
6. **Redes sociais**, começando por Meta, conforme as aprovações saírem.
7. **Gmail via API** quando o volume do SaaS justificar a auditoria anual.

## Decisões que dependem de vocês

- Provedor de e-mail (sugestão: Amazon SES pelo custo, ou Brevo pela simplicidade).
- WhatsApp oficial direto pela Meta ou por um parceiro (BSP).
- Onde rodar o WhatsApp não oficial (Docker no servidor atual ou um servidor Linux pequeno).
- Se a busca de leads deve incluir Google Places (custo por consulta).
- Quem cuida das contas de desenvolvedor (Meta, LinkedIn, Google), que ficam em nome da empresa.
