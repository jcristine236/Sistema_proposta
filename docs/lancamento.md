# Lançamento como SaaS: o que precisa existir fora do sistema

Lista do que a plataforma precisa **antes de vender**, além do servidor do próprio CRM. Para o uso
interno (CADDI, KOLP, FASE), os itens marcados com "interno" já bastam.

## WhatsApp da empresa (Conversas)

O cliente escolhe em **Configurações → WhatsApp da empresa**: QR code ou API oficial. Ele não vê
servidor, chave nem webhook; isso é da plataforma.

### 1. Servidor da Evolution API (para a opção QR code) — **precisa criar**

- Um servidor Linux com Docker (ou o mesmo servidor do CRM, se tiver folga), com a Evolution API e
  um PostgreSQL próprio para ela. Receita em `deploy/README.md` (seção WhatsApp).
- Endereço com HTTPS (ex.: `whats.suaplataforma.com.br`) atrás do Caddy.
- No `.env` do CRM: `EVOLUTION_URL` e `EVOLUTION_APIKEY` (a mesma chave do `AUTHENTICATION_API_KEY`).
- Cada empresa cliente ganha uma instância sozinha ao clicar em "Conectar pelo QR code".
- Tamanho: cada número conectado usa um pouco de memória; comece com 2 a 4 GB de RAM e acompanhe.
- **Licença:** antes de cobrar, ler a licença da versão escolhida da Evolution API (as recentes têm
  condições extras para uso comercial).
- Contrato com o cliente: deixar claro que a conexão por QR code não é oficial e que o número pode
  ser bloqueado pelo WhatsApp em caso de disparos ou denúncias.

### 2. App da plataforma na Meta (para a opção API oficial em um clique)

- Conta no Meta Business da sua empresa, **verificada** (documentos do CNPJ).
- App em developers.facebook.com do tipo Empresa, com o produto WhatsApp.
- Cadastrar-se como **Tech Provider** (parceiro de tecnologia) e passar pela revisão do app com as
  permissões `whatsapp_business_management` e `whatsapp_business_messaging`. Leva algumas semanas.
- Criar a configuração do **Cadastro incorporado** (Facebook Login para Empresas) → `META_WA_CONFIG_ID`.
- Webhook do app: `https://<domínio público do CRM>/api/conversas/whatsapp-oficial`, com o token de
  verificação igual a `META_WEBHOOK_VERIFY_TOKEN`, assinando o campo `messages`.
- No `.env` do CRM: `META_APP_ID`, `META_APP_SECRET`, `META_WA_CONFIG_ID`,
  `META_WEBHOOK_VERIFY_TOKEN` (e, se quiser fixar, `META_GRAPH_VERSION`).
- Domínio do CRM cadastrado no app (domínios permitidos do login).
- Cobrança: cada cliente cadastra o próprio cartão na Meta; a plataforma não intermedeia.
- **Interno / enquanto o app não é aprovado:** dá para ligar pela opção "app próprio" (Avançado),
  com um app da própria CADDI e um token permanente de usuário do sistema.

## Facebook e Instagram (Conversas)

O cliente clica em **Configurações → Facebook e Instagram → Conectar com o Facebook**, escolhe as
páginas e pronto. Usa o **mesmo app da Meta** do WhatsApp oficial (não precisa criar outro), mas pede
mais permissões na revisão:

- `pages_show_list`, `pages_messaging`, `pages_manage_metadata`, `pages_read_engagement`,
  `instagram_basic`, `instagram_manage_messages`, `business_management`.
- Para responder entre 24 h e 7 dias: recurso **Human Agent** (pedido junto da revisão do app).
- Webhooks do app: objetos **Page** e **Instagram**, campo `messages` (e `messaging_postbacks`,
  `message_echoes`, `message_reads`, `message_deliveries` para a página), endereço
  `https://<domínio público do CRM>/api/conversas/meta`, com o mesmo `META_WEBHOOK_VERIFY_TOKEN`.
- Opcional: configuração do "Login do Facebook para Empresas" → `META_SOCIAL_CONFIG_ID` (sem ela, o
  login pede as permissões pela lista acima).
- O CRM entrega à Meta os arquivos enviados por um link temporário (1 hora) em
  `/api/conversas/arquivo/...`, que precisa ser acessível pela internet.
- **Não precisa de servidor extra.**
- **Interno / antes da aprovação:** "Avançado → app próprio" com o token permanente da página da
  CADDI (o app em modo de desenvolvimento já atende quem administra a página).

## Posts agendados (Marketing → Calendário de posts)

Usa as mesmas páginas ligadas em Facebook e Instagram e o mesmo app da Meta. Na revisão do app, pedir
também `pages_manage_posts` e `instagram_content_publish`. Páginas ligadas antes dessa mudança precisam
**conectar de novo** para aceitar as permissões de publicação.

- A Meta busca imagens e vídeos em `https://<domínio público>/api/marketing/midia/...` (link assinado,
  24 horas): precisa ser acessível pela internet.
- O Instagram aceita até 50 publicações por dia por perfil (limite da Meta).

## Comentários das publicações (Conversas → Comentários)

Na revisão do app, pedir também `pages_read_user_content`, `pages_manage_engagement` e
`instagram_manage_comments`. No painel do app (Webhooks), assinar o campo **feed** do objeto Página e
**comments** do objeto Instagram, na mesma URL `/api/conversas/meta`. Páginas ligadas antes precisam
conectar de novo para aceitar as permissões. Responder no privado segue a regra da Meta: uma mensagem por
comentário, até 7 dias depois.
- **Não precisa de servidor extra.** O trabalhador da fila (`manage.py trabalhador`) precisa estar
  rodando, porque é ele que publica na hora marcada.

### 3. Endereço público

Os webhooks (WhatsApp, Facebook e Instagram) chegam pelo domínio público (o mesmo das propostas ou `PUBLIC_BASE_URL`). O painel
pode continuar restrito, mas `/api/conversas/` precisa ser acessível pela internet.

## Outras redes sociais (Configurações → Redes sociais)

O cliente só clica em "Conectar com o ...". Para isso, a plataforma cria **um app em cada rede** (uma vez, não
por cliente) e coloca as chaves no `.env`. Rede sem chave aparece como "em breve" para os clientes. **Nenhuma
precisa de servidor extra**: o trabalhador da fila publica e busca os comentários a cada 15 minutos.

Em todas, cadastre como endereço de retorno (redirect URI):
`https://<domínio do painel>/admin/conversas/redes/<rede>/retorno` (`linkedin`, `youtube`, `google`, `tiktok`,
`threads`, `x`, `pinterest`). As imagens e vídeos são buscados em `https://<domínio público>/api/marketing/midia/...`.

| Rede | O que faz no CRM | Onde criar o app | Variáveis | Aprovação da rede |
|---|---|---|---|---|
| LinkedIn | posts na página da empresa, comentários (responder, excluir) | linkedin.com/developers, produto **Community Management API** | `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` | sim: o LinkedIn analisa o pedido do produto (semanas) |
| YouTube | enviar vídeos, comentários (responder, ocultar, excluir) | Google Cloud Console: ativar **YouTube Data API v3**, tela de consentimento e cliente OAuth "Aplicativo da Web" | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | sim: verificação do app pelo Google (escopos sensíveis); a cota diária do YouTube permite ~6 vídeos/dia por projeto até pedir aumento |
| Google (Perfil da Empresa) | novidades no perfil do Google/Maps, avaliações com estrelas (responder) | mesmo projeto do Google: ativar as APIs **My Business** (Account Management, Business Information e a v4) | as mesmas do Google | sim: pedir acesso à Business Profile API pelo formulário do Google |
| TikTok | vídeos e carrosséis de fotos | developers.tiktok.com: produto **Content Posting API** (Direct Post); verificar o domínio público para as fotos | `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` | sim: até a auditoria, os posts saem **privados** |
| Threads | posts, respostas (responder, ocultar) | no mesmo app da Meta, adicionar o caso de uso **Threads API** | `THREADS_APP_ID`, `THREADS_APP_SECRET` | sim: revisão da Meta para as permissões `threads_*` |
| X (Twitter) | posts com texto e até 4 imagens | developer.x.com: app com OAuth 2.0 (tipo "Web App") | `X_CLIENT_ID`, `X_CLIENT_SECRET` | a API do X é **paga** conforme o uso; ler respostas custa caro, por isso os comentários ficam no app do X |
| Pinterest | pins (imagem ou carrossel) nas pastas escolhidas | developers.pinterest.com | `PINTEREST_APP_ID`, `PINTEREST_APP_SECRET` | sim: começa com acesso de teste; pedir o acesso padrão |
| Telegram | bot com mensagens na Caixa de entrada, posts no canal | nada a criar: cada cliente cria o bot dele no @BotFather e cola o token | — | não |

O que as APIs não permitem (e por isso não está no CRM): mensagens privadas no LinkedIn, YouTube, TikTok, X e
Pinterest; comentários no TikTok, no X e no Pinterest; grupos do Facebook.

## Assistente de IA (Conversas → Sugestões da IA)

O assistente usa o **Claude**, da Anthropic, com uma chave **da plataforma**: o cliente final não cria conta nem
vê nada de fora; ele só liga/desliga e ajusta tom, horário e limite em Configurações → Assistente de IA.

1. Crie a conta da empresa em console.anthropic.com, cadastre a forma de pagamento e gere uma chave de API.
   Defina um limite de gasto mensal no próprio console.
2. No `.env` do servidor: `ANTHROPIC_API_KEY=<chave>`. Opcional: `IA_MODELO` (padrão `claude-opus-5-6`) e
   `IA_ESFORCO` (`low`, `medium` ou `high`; padrão `medium`; mais alto pensa mais e custa mais).
3. Rode `pip install -r requirements.txt` (biblioteca `anthropic`) e reinicie o painel e o trabalhador da fila.
4. O servidor precisa chegar em `api.anthropic.com` (HTTPS de saída).

Custo: cada sugestão manda até 40 mensagens do histórico e recebe 2 ou 3 textos. Na tabela atual do modelo padrão
(US$ 4 por milhão de tokens de entrada e US$ 20 por milhão de saída), fica em torno de **US$ 0,03 a 0,10 por
sugestão**, conforme o tamanho do histórico e o esforço. O limite por empresa (padrão 300 sugestões/mês) e o uso do
mês aparecem na configuração; ajuste o limite conforme o plano vendido. Para baratear, `IA_MODELO=claude-sonnet-5-6`
custa metade.

Cuidados:
- **LGPD**: o histórico do lead é enviado à Anthropic só para gerar a sugestão. Inclua a Anthropic como operadora
  na política de privacidade e no contrato com os clientes.
- O modelo padrão exige a retenção de dados de 30 dias da Anthropic (o padrão da conta). Em conta com retenção zero,
  use `IA_MODELO=claude-opus-5-5`.
- A chamada pede ao servidor da Anthropic para tentar outro modelo se o primeiro recusar (fallback automático).
- A IA nunca envia nada: o vendedor revisa o texto e envia pela tela de sempre.

**Planos e cotas (venda da IA).** Em Configurações → **Planos da IA** (só o superadministrador vê) ficam os planos
vendidos aos clientes: sugestões por mês, modelo (avançado, intermediário ou leve), preço mensal e o pacote extra.
Partida: Essencial (100/mês, intermediário, embutido no CRM), Profissional (500/mês, R$ 497) e Empresa (2.000/mês,
R$ 1.997), pacotes de R$ 149 e R$ 597; ajuste à vontade. Na mesma tela:
- o plano de cada empresa (sem plano = uso interno, com limite próprio: CADDI, KOLP e FASE);
- os pedidos de pacote extra dos clientes (liberar ou recusar) e o lançamento de pacote avulso;
- por mês e por empresa: uso, custo real da IA (tokens × tabela da Anthropic, em US$ e em reais pela
  `IA_COTACAO_DOLAR`), custo por sugestão, receita (plano + pacotes) e margem.

O cliente vê o consumo em Configurações → Assistente de IA, recebe e-mail (em "e-mail de notificação" da empresa)
aos 80% e aos 100% da cota e pede pacote extra por um botão; o pedido chega no `IA_AVISO_EMAIL`. Esgotada a cota, as
sugestões param até o mês seguinte ou até um pacote ser liberado. Chamada cobrada que não vira sugestão (recusa,
resposta incompleta) entra no custo, mas não gasta a cota do cliente. Não há cobrança automática: o cliente solicita
mais sugestões, a equipe combina e libera o pacote, e cobra por fora com base no valor do mês mostrado na tela.

**Playbook de partida.** CADDI, KOLP e FASE já têm um playbook inicial tirado dos próprios modelos de proposta
(pitch de cada produto, objeções do FAQ, provas, condições, roteiros e regras).
Para carregar: botão **Carregar material de partida** em Comercial → Playbook comercial, ou
`python manage.py semear_playbook` (todas) / `python manage.py semear_playbook caddi`. Só acrescenta o que falta pelo
título: não altera itens editados e, se o time excluir um item, ele só volta se alguém carregar a partida de novo.
O texto de fábrica fica em `seed/playbook.py`.

**Regras do time (parâmetros).** Em Configurações → Assistente de IA ficam os números que a IA segue em todas as
sugestões: a sequência de retomada (até 5 toques, dias de espera de cada um, último toque de encerramento e o que fazer
quando o lead não responde: parar ou levar o negócio ao funil "Follow-up"), o desconto máximo do vendedor e quem
aprova acima dele, desconto só por último, o prazo de retomada do "vai ficar para depois" e no máximo uma pergunta
por mensagem. A mesma página traz o **Manual do assistente**, montado das mesmas regras que vão para a IA.
