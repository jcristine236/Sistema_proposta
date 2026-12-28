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
- **Busca de leads** (`leads/`): empresas da base aberta do CNPJ (Receita Federal), filtradas por
  CNAE (código ou palavra), UF, cidade, porte, abertura, capital, e-mail/telefone. As selecionadas
  viram contatos (com etiqueta e, se pedido, os sócios pessoa física), com base legal "legítimo
  interesse" e **sem** aceite de marketing. A base é da plataforma (não de uma empresa) e é carregada
  pelo comando `importar_cnpj` (`leads/receita.py`), que lê os ZIPs da Receita filtrando por UF/CNAE.
  CPFs não são guardados (nem o que a Receita põe no nome do MEI).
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
  fila/                      tarefas em segundo plano (comando trabalhador)
  integracoes/               D4Sign, cofre de credenciais, webhooks
  seed/                      empresas e modelos iniciais (comando semear)
  static/                    CSS e JS (painel, editor, proposta)
  publico_raiz/empresas/     logos de cada empresa
  servir.py                  servidor de produção (waitress)
deploy/                      Caddyfile e passo a passo de implantação
```
