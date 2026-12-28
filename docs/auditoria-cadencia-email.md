# Auditoria de entregabilidade: cadências de e-mail

Objetivo: o e-mail da cadência deve se comportar como um e-mail escrito pelo vendedor no Outlook
(Microsoft 365), para não prejudicar a reputação do domínio (pontuação de spam no Microsoft,
Google e filtros corporativos).

Situação de cada achado: **corrigido** (no código), **configurar** (depende da empresa, fora do
sistema) ou **orientação** (boa prática que o sistema avisa, mas não impõe).

## 1. Origem do envio

| # | Achado (como era) | Risco | Situação |
|---|---|---|---|
| 1 | A cadência saía do remetente da empresa (`contato@...`), não do vendedor | Parece envio automático; a resposta vai para uma caixa genérica | **Corrigido**: com Microsoft 365, sai da caixa do vendedor responsável; via SMTP, sai em nome do vendedor quando o e-mail dele é do mesmo domínio |
| 2 | Cadências usavam o mesmo servidor SMTP das campanhas em massa | Uma campanha com reclamações derruba a reputação das cadências (e vice-versa) | **Corrigido**: canal próprio para cadências (Microsoft Graph, `integracoes/microsoft.py`) |
| 3 | O e-mail não aparecia em Itens Enviados do vendedor | Vendedor sem histórico; respostas fora de contexto | **Corrigido**: Graph cria a mensagem na caixa e envia (fica em Itens Enviados) |
| 4 | SMTP AUTH básico do Exchange está sendo desligado pela Microsoft | Envio pararia de funcionar | **Corrigido**: Graph com permissões de aplicativo (OAuth, client credentials) |

## 2. Conteúdo e cabeçalhos

| # | Achado | Risco | Situação |
|---|---|---|---|
| 5 | Layout de campanha (tabelas, cabeçalho colorido, logo, rodapé, pré-cabeçalho oculto) | Classificado como propaganda (aba Promoções, Lixo Eletrônico) | **Corrigido**: estilo "pessoal" (padrão) gera HTML simples, Calibri 11pt, como o Outlook; o estilo campanha continua disponível |
| 6 | Pixel de abertura em todo e-mail | Filtros corporativos (Defender, Proofpoint, Mimecast) penalizam; aberturas são imprecisas (Apple MPP, pré-carregamento) | **Corrigido**: desligado por padrão nas cadências (opção na tela) |
| 7 | Links trocados por `/e/c/...` em outro domínio | Link cujo destino difere do texto é sinal de phishing | **Corrigido**: desligado por padrão nas cadências |
| 8 | Cabeçalhos `List-Unsubscribe` em e-mail 1 a 1 | Marca o e-mail como envio em massa | **Corrigido**: só nas campanhas; nas cadências pessoais vai uma frase de saída ("responda sair"), que é lida automaticamente |
| 9 | Cabeçalho próprio `X-Envio` | Identifica envio por sistema | **Corrigido**: removido |
| 10 | Sem `Message-ID` próprio e sem conversa | Acompanhamentos chegam como e-mails soltos; sem ligação com as respostas | **Corrigido**: `Message-ID` no domínio do remetente; acompanhamentos com `In-Reply-To`/`References` e assunto "RE:" (no Microsoft 365, `createReply` na mesma conversa, com o histórico citado) |
| 11 | Sem assinatura (o Graph não aplica a assinatura do Outlook) | E-mail sem identificação parece automático | **Corrigido**: "Minha assinatura de e-mail" por vendedor (texto simples) |
| 12 | Imagens, botões, muitos links, palavras de propaganda, MAIÚSCULAS, `{{contato.primeiro_nome}}` sem padrão | Pontuação de spam e "Olá, ," | **Orientação**: revisão de entregabilidade na tela da cadência (`marketing/revisao.py`) |

## 3. Volume e ritmo

| # | Achado | Risco | Situação |
|---|---|---|---|
| 13 | Todos os inscritos recebiam no mesmo minuto (rajada) | Padrão típico de robô; limite de envio do Exchange | **Corrigido**: cada caixa tem intervalo sorteado entre envios (padrão 90–300 s) |
| 14 | Sem limite diário por caixa | Caixa bloqueada por "envio suspeito" pelo Microsoft | **Corrigido**: limite por caixa/dia (padrão 40); o excedente vai para o próximo dia útil no início do horário |
| 15 | Seguimentos muito próximos | Denúncia de spam | **Orientação**: a revisão avisa quando a espera é menor que 2 dias |
| 16 | Devoluções não interrompiam os envios | Taxa de devolução alta é o principal sinal de lista ruim | **Corrigido**: a caixa pausa sozinha se mais de 5% dos e-mails dos últimos 30 dias voltarem (mínimo 20 envios); retomada manual em Saúde do envio |

## 4. Qualidade da lista

| # | Achado | Risco | Situação |
|---|---|---|---|
| 17 | Contatos com domínio inexistente entravam na cadência | Devolução certa | **Corrigido**: checagem de MX ao inscrever (`marketing/dns_email.py`) |
| 18 | Devolução não bloqueava o endereço | Reenvio para endereço inexistente | **Corrigido**: devolução definitiva (lida da caixa, por IMAP ou aviso do SES/Brevo) entra na lista de não envio e tira o contato de todas as cadências; devolução temporária (caixa cheia) não bloqueia |
| 19 | Respostas não eram detectadas (só o botão "Respondeu") | O contato continuava recebendo depois de responder: pior cenário para denúncia | **Corrigido**: leitura das caixas a cada 5 minutos; resposta tira da cadência e cria tarefa "Responder" no Meu dia do vendedor |
| 20 | Respostas automáticas (férias) contariam como resposta | Contato sairia da cadência à toa | **Corrigido**: identificadas por `Auto-Submitted`, `X-Autoreply`, assunto etc. e ignoradas |
| 21 | Pedido de saída por resposta ("sair", "remover", "unsubscribe") | Exigência da LGPD; denúncia se ignorado | **Corrigido**: vira descadastro automático |
| 22a | Limite fixo, sem relação com o provedor | Bloqueio da caixa por excesso; ou ritmo alto demais numa caixa nova | **Corrigido**: limite automático = aquecimento (20/dia, +10 por semana) até o teto, nunca acima de 80% do limite do provedor (Microsoft 365: 10.000/dia, 30/min); metade se a devolução passar de 2%. Campanhas respeitam a cota diária e por segundo do plano (80%) |
| 22b | Sem verificação antes do envio | Devoluções evitáveis | **Corrigido**: verificação prévia (`marketing/verificacao.py`) na inscrição e no envio; inválidos não saem (estado "Não enviado (e-mail inválido)") e saem da cadência; serviço externo ou consulta SMTP opcionais |
| 22 | E-mails da base do CNPJ costumam ser do contador ou genéricos (`contato@`, `financeiro@`) | Devolução e denúncia mais altas | **Orientação**: validar antes de inscrever; começar com poucos por dia e acompanhar a taxa de devolução |

## 5. Domínio (DNS) — precisa ser configurado pela empresa

Use **Marketing → Saúde do envio → Checar o domínio**. O sistema verifica:

- **MX** apontando para o Microsoft 365 (`<dominio>.mail.protection.outlook.com`).
- **SPF** único, com `include:spf.protection.outlook.com` (e o do provedor das campanhas, se for o
  mesmo domínio), terminando em `-all` ou `~all`, com no máximo 10 consultas.
- **DKIM** do Microsoft 365 publicado (CNAME `selector1` e `selector2`) e ativado no Defender.
- **DMARC** publicado: comece com `p=none; rua=mailto:...`, acompanhe os relatórios e suba para
  `p=quarantine` quando não houver falhas.
- **Separação de reputação**: campanhas em massa devem sair de um subdomínio próprio (ex.:
  `news.caddi.com.br`) autenticado no provedor. Assim uma campanha ruim não afeta as caixas dos
  vendedores.

## 6. Recomendações de operação

1. Caixas novas ou sem histórico: comece com 15–20 e-mails/dia por vendedor e aumente uns 10 por
   semana até 40–60.
2. Primeiro e-mail curto (até ~120 palavras), sem imagem, com no máximo 1 link e uma pergunta.
3. 3 a 4 passos no total, com 3 a 5 dias entre eles, respondendo na mesma conversa.
4. Acompanhe semanalmente a **Saúde do envio**: devolução acima de 2% pede limpeza da lista;
   respostas abaixo de 1% pedem revisão do texto ou do público.
5. Não use a mesma caixa para cadência e para campanhas em massa.
6. Limite o aplicativo do Entra ID às caixas dos vendedores (política de acesso de aplicativo).
7. Renove o segredo do aplicativo antes de vencer.

## 7. Limitações conhecidas

- A leitura usa consulta a cada 5 minutos (não notificações em tempo real do Graph).
- Resposta enviada de outro endereço do contato (ex.: celular pessoal) só é reconhecida se citar o
  e-mail original (`In-Reply-To`) ou ficar na mesma conversa.
- Sem serviço de verificação nem porta 25, a checagem não garante que a caixa exista (só o domínio).
  Gmail e Microsoft 365 recusam a consulta de caixa vinda de muitos servidores; o serviço contratado é o
  caminho mais preciso.
- Pelo SMTP (sem Microsoft 365) o e-mail não aparece em Itens Enviados do vendedor.
