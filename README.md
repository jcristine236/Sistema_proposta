# Plataforma de propostas

Sistema para criar, enviar e acompanhar propostas comerciais online, com várias
empresas na mesma instalação. Hoje atende **CADDI**, **KOLP** e **FASE**: cada uma
com domínio, paleta, logos, catálogo e modelos próprios.

- **Painel:** formulário de preenchimento por modelo, resumo financeiro ao vivo,
  prévia idêntica ao que o cliente vê e link pronto para enviar.
- **Proposta pública** (`https://propostas.<empresa>/p/<link>`): página no visual da
  empresa, com aceite, recusa com motivo e comentários.
- **Acompanhamento:** número de controle (ex.: CAD-2026-0001), aberturas, leitores,
  tempo de leitura por seção, linha do tempo e avisos por e-mail e WhatsApp.
- **Aceite com dados para contrato:** razão social, CNPJ, sócio, e-mail e WhatsApp;
  contrato enviado para assinatura pelo D4Sign ([deploy/D4SIGN.md](deploy/D4SIGN.md)).
- **Editor visual de modelos:** arrastar e soltar blocos, efeitos, seções favoritas reaproveitáveis.
- **Usuários e permissões:** por empresa e por módulo (ver/criar/editar/excluir), com auditoria.

Testar no seu computador: **[TESTE.md](TESTE.md)**.
Implantação no servidor: **[deploy/README.md](deploy/README.md)**.
Segurança (auditoria e checklist): **[SECURITY.md](SECURITY.md)**.
Mapa funcional de referência: [docs/mapa-funcional.md](docs/mapa-funcional.md).

**Continuar com o Claude:** a skill `.claude/skills/modelos-proposta` explica a estrutura
para criar/importar modelos e novos blocos. Numa sessão do Claude Code neste repositório,
peça por exemplo: *“use a skill modelos-proposta e importe este mockup como modelo da KOLP”*.

## Tecnologia

O sistema foi migrado de Next.js para Django; o projeto Django fica na raiz do repositório.

| Camada | Escolha | Por quê |
|---|---|---|
| Aplicação | Django 5.2 (Python 3.13) | Painel, páginas públicas e API num só projeto |
| Banco | PostgreSQL (instalado no Windows) | Migrações versionadas do Django (`python manage.py migrate`) |
| Servidor | waitress (`servir.py`) como serviço do Windows | Servidor WSGI estável no Windows, ouvindo só em 127.0.0.1:8000 |
| Proxy | Caddy para Windows | HTTPS automático por domínio; bloqueia o painel nos domínios públicos |

Atualizar = `git pull`, `pip install -r requirements.txt`, `migrate`, `collectstatic` e
reiniciar o serviço (detalhes em [deploy/README.md](deploy/README.md)).

## Conceitos

```
Empresa ─┬─ Produtos (ex.: planos de servidor)
         ├─ Modelos (tipos de solução) ─┬─ campos do formulário   propostas/regras/campos.py
         │                              ├─ regras de cálculo      propostas/regras/precificacao.py
         │                              └─ seções da proposta     propostas/templates/proposta/secoes/
         └─ Propostas ── visualizações, tempo por seção, eventos
```

- **Modelo**: cada tipo de solução tem seu formulário, cálculo e visual. Já vêm prontos
  (JSON em `seed/modelos/`, carregados por `python manage.py semear`) — edite pelo editor
  visual ou duplique:
  - **CADDI**: Servidor em nuvem, Gestão e Suporte de TI, Consultoria de TI dedicada, Suporte e TI gerenciada, Backup e segurança de dados, Projeto (valor único, campos preenchíveis).
  - **KOLP**: Site e presença digital, Site por assinatura (SaaS, planos mensais), Plataforma SaaS, Projeto sob medida.
  - **FASE**: Fase Web, Fase Food, Fase Pet, Fase Agro, Fase Clínicas e Fase Agenda
    (ERP por planos mensais fixos, um por segmento), Fase X (automação fiscal por volume de CNPJs) e um modelo base para novos módulos.

  Os modelos da FASE e o CADDI "Gestão e Suporte de TI" e "Site" da KOLP foram montados a partir
  de propostas reais. Os planos (preços) vêm no mesmo JSON do modelo e são escolhidos na hora da
  proposta. Números de "quem somos" são exemplos — ajuste no editor.
- **Blocos**: o catálogo do editor (nome, campos editáveis, conteúdo inicial) fica em
  `propostas/blocos.json`; o visual de cada bloco em `propostas/templates/proposta/secoes/<tipo>.html`;
  o editor em `static/js/editor-modelo.js`.
- **Validação**: tudo que o editor salva é conferido no servidor (`propostas/regras/validacao.py`).
- **Textos com variáveis**: `{{cliente}}`, `{{plano.nome}}`, `{{plano.vcpu}}`,
  `{{dispositivos}}`, `{{validade}}`, `{{calc.totalMensal|brl}}`, e `**negrito**`.
- **Proposta congelada**: ao gerar o link, a proposta guarda uma cópia do modelo e
  dos preços, então mudanças futuras não alteram o que já foi enviado.
- **Tema**: cores e logos de cada empresa viram variáveis CSS (`nucleo/tema.py`).
- **Dashboards**: o Início (`/admin`) resume cada departamento e cada um tem seu painel completo
  (`/admin/<departamento>/painel`). Os números vêm do módulo dono, por um fornecedor
  `indicadores.<departamento>` (ex.: `comercial/indicadores.py`), montado com as peças de
  `nucleo/indicadores.py` (período, comparação com o período anterior, minigráficos, colunas,
  barras e tabelas). Para dar painel a um setor novo: escreva o fornecedor, importe-o no
  `apps.py` do módulo e acrescente o departamento em `COM_PAINEL` (`painel/views/inicio.py`).
- **Marketing** (`marketing/`): modelos de e-mail montados por blocos (sem HTML livre;
  `marketing/render.py` gera HTML compatível com programas de e-mail, com as cores e o logo da
  empresa), campanhas para quem aceitou receber marketing (filtros por etiqueta, cidade, UF,
  segmento e origem), cadências (e-mail → espera → tarefa no Meu dia...) com horário comercial e
  saída automática quando o contato responde, ganha/perde o negócio ou aceita a proposta.
  Aberturas, cliques e descadastro (inclusive "um clique", RFC 8058) passam por `/e/...` com o
  token de cada envio; quem sai entra em `Supressao` e perde o "aceita marketing". O envio usa
  SMTP de um provedor (Amazon SES, Brevo, SendGrid, Mailgun...) cuja senha fica no cofre; o modo
  teste não envia nada. Tudo sai pelo trabalhador (fila).
  As **cadências** podem sair da caixa de cada vendedor no **Microsoft 365** (Graph,
  `integracoes/microsoft.py`): estilo pessoal (só texto + assinatura, sem pixel nem links trocados),
  acompanhamentos respondendo na mesma conversa, ritmo por caixa (`marketing/ritmo.py`: limite
  diário e intervalo sorteado; pausa sozinha se as devoluções passarem de 5%). As caixas são lidas a
  cada 5 minutos (`marketing/caixa_entrada.py`, Graph ou IMAP): resposta tira o contato da cadência e
  cria tarefa para o vendedor; "sair" descadastra; devolução bloqueia o e-mail; resposta automática
  (férias) é ignorada. Avisos do Amazon SES e da Brevo chegam por `/webhooks/ses` e `/webhooks/brevo`
  (`marketing/avisos.py`). **Saúde do envio** checa SPF/DKIM/DMARC/MX do domínio
  (`marketing/dominio.py`) e cada cadência mostra uma revisão de entregabilidade
  (`marketing/revisao.py`). Detalhes em `docs/auditoria-cadencia-email.md`.
- **Leads** (`leads/`, departamento próprio no menu): pré-vendas. Todas as fontes passam por
  `leads/captura.py`, que evita duplicados (CNPJ, LinkedIn, site/domínio, e-mail, nome), completa a
  empresa pela base do CNPJ, anota a origem e a base legal (LGPD) e marca a situação do lead
  (novo, em contato, qualificado, descartado). Fontes:
  - **Base do CNPJ**: empresas da Receita Federal filtradas por CNAE (código ou palavra), UF, cidade,
    porte, abertura, capital, e-mail/telefone. Traz CNAE, natureza jurídica, capital, porte e
    abertura. O e-mail da Receita costuma ser do contador: `leads/contador.py` marca o e-mail que
    aparece em 3+ empresas, o domínio (não público) em 5+ empresas e palavras de contabilidade;
    a busca filtra ("sem e-mail de contador" / "só e-mail próprio") e, ao adicionar, esse e-mail
    não entra (vira nota na linha do tempo). A base é da plataforma e é carregada pelo comando
    `importar_cnpj` (`leads/receita.py`). CPFs não são guardados.
  - **Google Maps** (`leads/google.py`): Places API (New) Text Search, com a chave da empresa no
    cofre. O CRM lê o site de cada lugar (`leads/site.py`, só endereços públicos da internet) para
    achar e-mail, CNPJ e LinkedIn; com o CNPJ, completa pela base da Receita.
  - **LinkedIn e páginas**: extensão para Chrome/Edge (`leads/extensao/`, Manifest V3, só
    `activeTab`), baixada pelo sistema com o endereço do CRM preenchido. Lê a aba aberta quando o
    vendedor clica, mostra para conferir e envia para `/api/leads/captura` com a chave pessoal
    (guardada só como hash). Não faz coleta automática.
  - **Planilha** CSV/XLSX com mapeamento de colunas (palpite pelo cabeçalho).
  - **Formulários** (`/f/<token>`, pode ir num iframe) e **integrações** (`/api/leads/formulario/<token>`,
    JSON ou formulário, aceita nomes de campo em inglês) para Zapier, Make, Lead Ads etc. Só quem
    marca o consentimento entra com aceite de marketing.

  A lista de leads tem filtros por perfil e ações em lote: situação, etiqueta, dono, cadência,
  ler o site e "passar para o comercial" (cria o negócio no primeiro funil, sem duplicar). O painel
  mostra novos x qualificados, origem, nichos e porte.
- **Conversas** (`conversas/`, departamento próprio): caixa de entrada única do CRM, começando pelo
  e-mail. O vendedor escreve pelo perfil do contato, pelo negócio ou pela caixa (`conversas/correio.py`):
  sai da caixa dele no Microsoft 365 (fica nos Itens Enviados do Outlook) ou pelo SMTP da empresa, com
  a assinatura, como e-mail pessoal (sem descadastro nem marca). A leitura das caixas do Marketing
  publica `email.recebido`; Conversas guarda a mensagem inteira (só texto) quando é resposta a um
  envio nosso ou vem de um contato para uma caixa sincronizada. Com "Sincronizar meu e-mail"
  (Microsoft 365), entram também os e-mails trocados pelo Outlook com contatos (Itens Enviados), com
  os últimos 30 dias na primeira vez. E-mails com quem não é contato não entram. Conversas têm
  responsável, não lidas, arquivo e escopo (próprias, equipe ou todas). Respostas pelo CRM saem na
  mesma conversa (createReply no Microsoft 365; In-Reply-To/References no SMTP).
  Anexos: ao enviar, até 10 arquivos (15 MB cada, 20 MB no total; tipos executáveis bloqueados),
  com sessão de upload no Microsoft 365 acima de 3 MB; ao receber, o IMAP traz os arquivos na leitura e
  o Microsoft 365 pela fila (`conversas.baixar_anexos`, até 25 MB cada, sem imagens da assinatura).
  Ficam em `UPLOAD_DIR/conversas` e só baixam para quem vê a conversa. No negócio e no perfil do
  contato, "Conversas com o lead" junta as mensagens de todos os canais e o botão **Chamar** leva à tela
  do canal (e-mail ou WhatsApp). O WhatsApp, por enquanto, registra a mensagem no CRM e abre o
  WhatsApp Web/app com o texto pronto enquanto o número da empresa não está ligado.
  O cliente escolhe em Configurações → WhatsApp da empresa: **QR code** (Evolution API do servidor
  da plataforma, uma instância por empresa, `conversas/evolution.py`) ou **API oficial** da Meta
  (cadastro incorporado "Conectar com o Facebook", `conversas/meta.py`; janela de 24 h e modelos
  aprovados para chamar fora dela; webhook assinado em `/api/conversas/whatsapp-oficial`). Servidor ou
  app próprios ficam em "Avançado". O que a plataforma precisa ter antes de vender está em
  `docs/lancamento.md`. Com o número ligado, as mensagens saem do CRM (texto e arquivos) e o webhook
  (`/api/conversas/whatsapp/<token>`) traz respostas, mídias, o que foi mandado pelo celular e o status
  (entregue, lida). Uma conversa por número (com e sem o 9); número desconhecido vira lead (opcional) e
  fica na fila "Sem responsável", que todos os vendedores veem e podem assumir. Grupos ficam fora.
  **Facebook e Instagram** (`conversas/social.py`, Configurações → Facebook e Instagram): login da
  Meta, escolha das páginas (o Instagram profissional ligado vem junto), token de cada página no
  cofre. Messenger e Direct entram pelo webhook `/api/conversas/meta` (assinado), com mídias pela fila,
  ecos do app da Meta e leitura. Resposta livre até 24 h, como atendimento humano até 7 dias; arquivos
  vão por link assinado de 1 hora. Quem escreve vira lead (opcional) ou é vinculado a uma pessoa
  pela Caixa de entrada; a conversa então aparece no negócio e no Chamar.
- **Posts agendados** (Marketing → Calendário de posts, `marketing/redes.py`): editor com texto,
  imagens (PNG/WEBP viram JPG para o Instagram) ou vídeo, prévia, escolha das páginas e perfis, e
  calendário do mês. A fila (`marketing.publicar_post`) publica na hora: Facebook (texto, foto, álbum,
  vídeo) e Instagram (foto, carrossel, Reels, esperando o processamento da Meta). Cada rede fica com
  situação, link da publicação ou o erro explicado; "Tentar de novo" refaz só o que falhou.
- **Comentários** (Conversas → Comentários, `conversas/comentarios.py`): comentários das publicações do
  Facebook e do Instagram chegam pelo webhook (e "Trazer comentários recentes" busca os antigos), agrupados
  por publicação, com fila "sem resposta". Responder em público, mandar no privado (Messenger/Direct),
  ocultar, excluir, criar lead. O post do Marketing mostra quantos comentários recebeu.
- **Outras redes** (Configurações → Redes sociais, `conversas/provedores/`): LinkedIn, YouTube, Google (Perfil da
  Empresa), TikTok, Threads, X, Pinterest e Telegram. Cada rede é um provedor com login OAuth pelo app da plataforma
  (Telegram: token do bot), acesso no cofre com renovação automática, publicação dos posts agendados e, onde a API
  permite, comentários e avaliações (buscados a cada 15 min) e mensagens (bot do Telegram na Caixa de entrada).
  O que criar em cada rede para lançar: `docs/lancamento.md`.
- **Assistente de IA** (módulo `assistente/`, Conversas → Sugestões da IA): lê o histórico do lead em todos os
  canais (e-mail, WhatsApp, Facebook, Instagram, Telegram) e o negócio aberto, e sugere 2 ou 3 mensagens com o
  melhor canal e horário (pelos horários em que o lead costuma responder, dentro do horário comercial). Gera na
  hora pelo painel da conversa ("Sugerir resposta"/"Sugerir retomada") e sozinho a cada 15 min para leads sem
  responder há X dias e para leads que escreveram e ficaram sem resposta. As sugestões aparecem na conversa, na
  lista e no Meu dia ("Toques da IA"); "Usar este texto" leva o rascunho para a tela de envio e "Lembrar no
  horário" cria a tarefa na agenda. A IA nunca envia sozinha. Usa o Claude (Anthropic) com a chave da plataforma
  (`ANTHROPIC_API_KEY`), limite de sugestões por mês por empresa.
  O **Playbook comercial** (Comercial → Playbook comercial) é a fonte que a IA segue: pitch, respostas a objeções,
  cases, preços e condições, follow-ups, roteiros por etapa e regras do que não dizer, cada item com um número.
  Cada opção sugerida mostra em quais itens se baseou, a IA avisa o que faltou no playbook ("O que a IA sentiu
  falta") e o modo estrito a limita ao material aprovado. Método opcional do time (SPIN ou BANT). O CRM mede se a
  mensagem sugerida saiu de fato e se o lead respondeu em até 7 dias: taxa de resposta geral, por tipo e por item.
- **Filtros e segmentos de contatos** (`contatos/filtros.py`): nicho (CNAE ou texto), UF, cidade,
  porte, tipo de empresa (natureza jurídica agrupada: LTDA, S.A. aberta/fechada, individual...),
  capital social, faixa de funcionários, idade da empresa, data de cadastro, origem, situação de lead,
  cargo, dono e etiquetas. Um filtro pode ser salvo como **segmento** e usado para inscrever numa
  cadência ou como público de campanha. A Receita não informa número de funcionários: a faixa vem
  do LinkedIn, de planilhas ou é preenchida à mão.
- **Multiempresa**: todo dado pertence a uma empresa; usuários podem atuar em mais de
  uma; o campo `super_admin` prepara o uso futuro como produto.

## Estrutura

```
Sistema_proposta/
  config/                    settings.py (lê .env), urls, wsgi
  nucleo/                    empresas, usuários, login, permissões, segurança, auditoria
  propostas/                 modelos, propostas, cálculo, validação, blocos e templates da proposta
  painel/                    telas do painel (/admin)
  publico/                   proposta pública (/p/<link>), rastreio, aceite, webhook D4Sign
  marketing/                 modelos de e-mail, campanhas, cadências, descadastros
  leads/                     base aberta do CNPJ e busca de leads (comando importar_cnpj)
  assistente/                assistente de IA: sugestões de resposta e retomada (Claude)
  fila/                      tarefas em segundo plano (comando trabalhador)
  integracoes/               D4Sign, cofre de credenciais, webhooks
  seed/                      empresas e modelos iniciais (comando semear)
  static/                    CSS e JS (painel, editor, proposta)
  publico_raiz/empresas/     logos de cada empresa
  servir.py                  servidor de produção (waitress)
deploy/                      Caddyfile e passo a passo de implantação
```
