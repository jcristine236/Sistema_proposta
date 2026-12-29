# Implantação em servidor Windows — passo a passo

Guia para colocar a plataforma no ar num servidor (VPS) Windows com os domínios
das três empresas (CADDI, KOLP e FASE), usando a Hostgator só para o DNS.

## Visão geral

```
Cliente ─► propostas.caddi.com.br ─┐
Cliente ─► propostas.kolp.com.br  ─┼─► servidor (portas 80/443) ─► Caddy (HTTPS automático)
Cliente ─► propostas.fasesistemas.com.br ─┘                              │
Equipe  ─► painel.caddi.com.br ──────────────────────────────────────────┤
                                                                         ▼
                                       Django (waitress, 127.0.0.1:8000) ─► PostgreSQL
```

- **Um servidor** atende as três empresas. Cada proposta só abre no domínio da empresa dona dela.
- **Painel interno** (login, criação de propostas) fica num domínio próprio, ex.: `painel.caddi.com.br`.
  Nos domínios `propostas.*` o painel é bloqueado pelo Caddy.
- **HTTPS** é emitido automaticamente (Let's Encrypt) pelo Caddy assim que o DNS aponta para o servidor.
- O Django (`servir.py`) e o Caddy rodam como **serviços do Windows** (via NSSM): sobem
  sozinhos quando o servidor liga.

Nos exemplos o sistema fica em `C:\propostas`. Use o **PowerShell como administrador**.

## 1. Requisitos do servidor

| Item | Mínimo |
|---|---|
| Sistema | Windows Server 2019/2022 (ou Windows 10/11) |
| CPU / RAM | 2 vCPU / 4 GB |
| Disco | 20 GB |
| Software | Python 3.13, PostgreSQL 16+, Git, NSSM, Caddy para Windows |
| Rede | IP público fixo, portas **80** e **443** liberadas para a internet |

Instale:
- **Python 3.13** (https://www.python.org/downloads/) — marque "Add python.exe to PATH" e
  "Install for all users".
- **PostgreSQL** (https://www.postgresql.org/download/windows/) — instala como serviço
  (`postgresql-x64-16`, por exemplo). Deixe ouvindo só em `localhost` (padrão).
- **Git** (https://git-scm.com/download/win).
- **NSSM** (https://nssm.cc/download) — copie `nssm.exe` (pasta `win64`) para `C:\Windows\System32`.
- **Caddy** (https://caddyserver.com/download, Windows amd64) — salve como `C:\caddy\caddy.exe`.

Firewall do Windows (só 80 e 443 abertas; nada de 5432 ou 8000):

```powershell
New-NetFirewallRule -DisplayName "Caddy HTTP"  -Direction Inbound -Protocol TCP -LocalPort 80  -Action Allow
New-NetFirewallRule -DisplayName "Caddy HTTPS" -Direction Inbound -Protocol TCP -LocalPort 443 -Action Allow
```

## 2. DNS na Hostgator

No cPanel da Hostgator: **Domínios → Zone Editor (Editor de Zona)** → em cada domínio,
**+ Adicionar registro**. Crie um registro **A** apontando para o IP público do servidor:

| Domínio (zona) | Tipo | Nome | Valor | TTL |
|---|---|---|---|---|
| caddi.com.br | A | `propostas` | IP do servidor | 14400 |
| caddi.com.br | A | `painel` | IP do servidor | 14400 |
| kolp.com.br | A | `propostas` | IP do servidor | 14400 |
| fasesistemas.com.br | A | `propostas` | IP do servidor | 14400 |

Se o servidor tiver um nome fixo em vez de IP, use registros **CNAME** com esse nome.

Confirme a propagação (pode levar de minutos a algumas horas):

```powershell
Resolve-DnsName propostas.caddi.com.br
Resolve-DnsName propostas.kolp.com.br
Resolve-DnsName propostas.fasesistemas.com.br
Resolve-DnsName painel.caddi.com.br
```

Os quatro devem responder com o IP do servidor **antes** do passo 6, para que os
certificados HTTPS saiam na primeira tentativa.

## 3. Banco de dados

Abra o **SQL Shell (psql)** como `postgres` e crie o usuário e o banco (senha forte,
só letras e números, porque vai dentro da URL de conexão):

```sql
CREATE ROLE propostas LOGIN PASSWORD 'SENHA_FORTE_DO_BANCO';
CREATE DATABASE propostas OWNER propostas;
```

## 4. Baixar o sistema e configurar

```powershell
git clone -b migracao-django https://github.com/jcristine236/Sistema_proposta.git C:\propostas
cd C:\propostas
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
notepad .env
```

Gere a `SECRET_KEY` com:

```powershell
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Valores de produção no `.env`:

| Variável | O que colocar |
|---|---|
| `DATABASE_URL` | `postgres://propostas:SENHA_FORTE_DO_BANCO@localhost:5432/propostas` |
| `SECRET_KEY` | a chave gerada acima |
| `DEBUG` | `false` (obrigatório: o `servir.py` não sobe com `true`; desliga `ALLOW_ANY_HOST`/`MODO_HTTP` e exige `SECRET_KEY` com 32+ caracteres) |
| `MODO_HTTP` | `false` (HTTPS: cookies `Secure` e HSTS) |
| `ALLOW_ANY_HOST` | `false` (cada proposta só abre no domínio da empresa) |
| `PUBLIC_BASE_URL` | vazio (o link usa o domínio da empresa) |
| `PUBLIC_PROTOCOL` | `https` |
| `ADMIN_BASE_URL` | `https://painel.caddi.com.br` (usado nos links dos avisos) |
| `ATRAS_DE_PROXY` | `true` (confia no `X-Forwarded-Proto` do Caddy) |
| `CSRF_TRUSTED_ORIGINS` | `https://painel.caddi.com.br,https://propostas.caddi.com.br,https://propostas.kolp.com.br,https://propostas.fasesistemas.com.br` |
| `UPLOAD_DIR` | pasta das imagens enviadas; padrão `./uploads` (= `C:\propostas\uploads`) |
| `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` | primeiro administrador; a senha precisa de 12+ caracteres, letras e números (o `semear` recusa senha fraca com `ALLOW_ANY_HOST=false`) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURE`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | e-mail dos avisos de abertura/aceite (recomendado). Porta 587 usa STARTTLS; `SMTP_SECURE=true` para SSL direto (465) |
| `WHATSAPP_PROVIDER` e variáveis do provedor | `evolution` (`EVOLUTION_URL`, `EVOLUTION_INSTANCE`, `EVOLUTION_APIKEY`), `meta` (`META_TOKEN`, `META_PHONE_ID`, `META_TEMPLATE`, `META_TEMPLATE_LANG`) ou `webhook` (`WHATSAPP_WEBHOOK_URL`, `WHATSAPP_WEBHOOK_SECRET`) |
| `D4SIGN_*` | contrato por assinatura eletrônica — ver [D4SIGN.md](D4SIGN.md) |
| `HOST` / `PORTA` / `THREADS` | opcionais para o `servir.py`; padrão `127.0.0.1`, `8000`, `8` |

Proteja o arquivo (só administradores leem):

```powershell
icacls C:\propostas\.env /inheritance:r /grant:r "Administrators:F" "SYSTEM:F"
```

Antes de ir ao ar, siga o checklist de [SECURITY.md](../SECURITY.md).

## 5. Preparar e rodar o Django como serviço

```powershell
cd C:\propostas
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py collectstatic --noinput
.venv\Scripts\python manage.py semear
```

O `semear` cadastra as empresas, o administrador e os 18 modelos (pode rodar de novo:
atualiza sem apagar propostas).

Serviço `propostas` com NSSM (troque `postgresql-x64-16` pelo nome do serviço do seu PostgreSQL):

```powershell
mkdir C:\propostas\logs
nssm install propostas C:\propostas\.venv\Scripts\python.exe C:\propostas\servir.py
nssm set propostas AppDirectory C:\propostas
nssm set propostas AppStdout C:\propostas\logs\app.log
nssm set propostas AppStderr C:\propostas\logs\app.log
nssm set propostas AppRotateFiles 1
nssm set propostas AppRotateBytes 10485760
nssm set propostas DependOnService postgresql-x64-16
nssm start propostas
```

Confira: `Invoke-WebRequest http://127.0.0.1:8000/login -UseBasicParsing` deve responder 200.

### Trabalhador (tarefas em segundo plano)

Envios de e-mail, cadências e avisos de integrações rodam num segundo serviço, o
`trabalhador`. Antes, defina `CHAVE_COFRE` no `.env` (ver `.env.example`): ela cifra as
senhas e tokens das integrações. **Guarde uma cópia da chave**: sem ela as credenciais
salvas não abrem e precisam ser cadastradas de novo.

```powershell
nssm install propostas-trabalhador C:\propostas\.venv\Scripts\python.exe C:\propostas\manage.py trabalhador
nssm set propostas-trabalhador AppDirectory C:\propostas
nssm set propostas-trabalhador AppStdout C:\propostas\logs\trabalhador.log
nssm set propostas-trabalhador AppStderr C:\propostas\logs\trabalhador.log
nssm set propostas-trabalhador AppRotateFiles 1
nssm set propostas-trabalhador AppRotateBytes 10485760
nssm set propostas-trabalhador DependOnService postgresql-x64-16
nssm start propostas-trabalhador
```

A fila aparece em **Configurações → Sistema → Tarefas em segundo plano** (super administrador).
Se tarefas ficarem esperando mais de 5 minutos, a tela avisa: confira se o serviço está rodando.
Depois de atualizar o sistema (`git pull`), reinicie os dois serviços:
`nssm restart propostas` e `nssm restart propostas-trabalhador`.

**E-mail marketing.** Em **Configurações → Integrações → Envio de e-mail** informe o servidor
SMTP do provedor contratado (Amazon SES, Brevo, SendGrid, Mailgun...) e o remetente. Antes do
primeiro envio, cadastre no DNS do domínio do remetente os registros **SPF**, **DKIM** e
**DMARC** que o provedor indicar; sem eles os e-mails caem no spam. Os links de abertura, clique
e descadastro usam o domínio das propostas da empresa (`/e/...`), que o Caddy já deixa público.

**Cadências pela caixa do Microsoft 365.** O sistema tem um passo a passo com validação em
**Marketing → Envio de e-mail → Abrir o passo a passo do Microsoft 365** (`/admin/marketing/envio/microsoft365`):
mostra cada tela do Entra ID, gera os comandos do PowerShell com os vendedores da empresa, valida
credenciais, permissões, acesso a cada caixa, restrição do aplicativo, validade do segredo e DNS, e manda
um e-mail de teste que o próprio sistema confere na Caixa de Entrada. Só depois disso libera "Ativar
nas cadências". Resumo do que é feito lá:

1. *Registros de aplicativo → Novo registro* (ex.: "CRM - cadências"), conta única do locatário.
2. *Certificados e segredos → Novo segredo do cliente*; anote o valor (aparece uma vez) e a validade.
3. *Permissões de API → Microsoft Graph → Permissões de aplicativo*: `Mail.Send` e `Mail.ReadWrite`;
   depois **Conceder consentimento do administrador**.
4. Recomendado: limitar o aplicativo às caixas dos vendedores. No Exchange Online PowerShell, crie um
   grupo de segurança habilitado para e-mail com os vendedores e rode
   `New-ApplicationAccessPolicy -AppId <client id> -PolicyScopeGroupId <grupo> -AccessRight RestrictAccess`
   (ou use o RBAC para aplicativos do Exchange).
5. No sistema, em **Envio de e-mail → Cadências**, escolha "Da caixa de cada vendedor no Microsoft
   365", informe tenant, ID do aplicativo e segredo, e use **Testar com a minha caixa**.
6. No Microsoft Defender, ative o **DKIM** do domínio (dois CNAME `selector1`/`selector2`) e publique
   o **DMARC**. A tela **Marketing → Saúde do envio → Checar o domínio** mostra o que falta.

O e-mail de cada vendedor no sistema precisa ser o mesmo da caixa no Microsoft 365. Renove o segredo
antes de vencer (o erro aparece em Saúde do envio, na coluna "Leitura da caixa").

**Limites de envio.** Cadências pelo Microsoft 365: o limite da Microsoft é 10.000 destinatários por
dia (janela de 24 h) e 30 e-mails por minuto por caixa; o sistema nunca passa de 80% disso e, no modo
automático, corta pela metade o limite da caixa se a devolução passar de 2%. O aquecimento (20 por dia
na primeira semana, +10 por semana até o teto) é opcional: desligue para caixas antigas que já mandam
e-mails todo dia.

**Tarja "Sem e-mail para marketing".** Quando um e-mail sai da lista (descadastro, devolução,
reclamação ou verificação inválida) e a empresa do contato não tem outro e-mail que funcione, a empresa
e as pessoas dela ganham essa etiqueta laranja e uma nota na linha do tempo. Ela sai sozinha (revisão
a cada hora) quando alguém cadastra um e-mail válido. Campanhas: informe a cota diária e por segundo do plano do
provedor; o sistema usa até 80% e joga o excedente para as próximas 24 h.

**Verificação antes de enviar.** Todo e-mail passa por uma verificação básica (formato, erro de
digitação, descartável, domínio sem MX/MX nulo, endereço automático, devolução anterior). Opcional: um
serviço de verificação (ZeroBounce ou NeverBounce, chave no cofre) ou a consulta ao servidor do
destinatário pela porta 25 (só cadências; a porta 25 de saída precisa estar liberada no servidor — muitos
provedores de internet a bloqueiam; sem ela a consulta é pulada). Os hosts `api.zerobounce.net` e
`api.neverbounce.com` precisam estar liberados no firewall, se usados.

**Devoluções das campanhas.** Em **Envio de e-mail → Avisos do provedor**, gere o endereço e cadastre
no Amazon SES (tópico SNS com assinatura HTTPS, notificações Bounce e Complaint) ou na Brevo
(Webhooks transacionais). Se as respostas das campanhas vão para uma caixa que não é do Microsoft
365, informe o IMAP dela no mesmo lugar. A checagem de MX ao inscrever contatos pode ser desligada
com `VERIFICAR_DNS_EMAIL=false` (servidores sem acesso a DNS externo).

**Base do CNPJ (Busca de leads).** Baixe os `.zip` do mês no site de dados abertos do CNPJ da
Receita Federal para uma pasta (ex.: `C:\cnpj\2026-11`) e importe filtrando pelo que interessa:

```powershell
python manage.py importar_cnpj C:\cnpj\2026-11 --uf SP,MG --cnae 62,63
```

O Brasil inteiro, sem filtro, passa de 60 milhões de linhas e ocupa dezenas de GB no banco.
A importação leva de minutos a horas, conforme o filtro; rode fora do horário de uso. Para
atualizar todo mês, agende o mesmo comando no Agendador de Tarefas do Windows (com `--baixar` e o
endereço da pasta do mês, se preferir que ele baixe sozinho). O andamento aparece em
**Configurações → Sistema → Base de CNPJ**.

**Leads: Google Maps.** A busca usa a Places API (New) do Google Cloud, paga por uso (Text Search
custa algo como US$ 32 a cada 1.000 buscas, com cota grátis mensal; confira o preço atual em
Google Maps Platform). Crie um projeto, ligue o faturamento, ative a **Places API (New)**, crie uma
chave restrita a essa API e **defina uma cota diária** para não ter surpresa. Cadastre a chave em
**Leads → Google Maps** (fica no cofre; a tela nunca mostra a chave de volta). O servidor precisa
alcançar `places.googleapis.com` e, para ler os sites das empresas, a internet em geral (portas
80/443).

**Leads: formulários e extensão.** O formulário público (`/f/<token>`) e o endereço para outros
sistemas (`/api/leads/formulario/<token>`) usam o domínio das propostas (ou `PUBLIC_BASE_URL`),
que o Caddy já deixa aberto. O formulário pode ser posto num iframe em qualquer site (só esse
caminho libera `frame-ancestors`). A extensão do navegador fala com o endereço do painel: se o
painel estiver restrito ao IP do escritório, ela só funciona de lá.

**WhatsApp da empresa (Evolution API).** O CRM conversa com a
[Evolution API](https://github.com/EvolutionAPI/evolution-api), programa de código aberto que conecta
um número por QR code (como o WhatsApp Web). Não é a API oficial da Meta: use para conversas, nunca
para disparos em massa, ou o número pode ser bloqueado. Ela roda em Docker (numa máquina Linux, ou no
Windows com Docker Desktop), por exemplo:

```yaml
services:
  evolution:
    image: evoapicloud/evolution-api:latest   # confira a imagem e a versão atual no repositório oficial
    restart: always
    ports: ["8080:8080"]
    environment:
      AUTHENTICATION_API_KEY: "troque-por-uma-chave-longa"
      DATABASE_PROVIDER: postgresql
      DATABASE_CONNECTION_URI: "postgresql://evolution:senha@db:5432/evolution"
      CACHE_REDIS_ENABLED: "false"
      CACHE_LOCAL_ENABLED: "true"
    volumes: ["evolution_instances:/evolution/instances"]
  db:
    image: postgres:16
    restart: always
    environment: {POSTGRES_USER: evolution, POSTGRES_PASSWORD: senha, POSTGRES_DB: evolution}
    volumes: ["evolution_db:/var/lib/postgresql/data"]
volumes: {evolution_instances: {}, evolution_db: {}}
```

Publique-a com HTTPS (um bloco `whats.suaempresa.com.br { reverse_proxy 127.0.0.1:8080 }` no Caddy) e
ponha no `.env` do CRM `EVOLUTION_URL` e `EVOLUTION_APIKEY` (a `AUTHENTICATION_API_KEY`): esse é o
servidor da plataforma, e os clientes só veem o QR code. (Um cliente com servidor próprio pode
informá-lo em "Avançado".) **Conectar pelo QR code** cria a instância da empresa, cadastra o webhook
(`/api/conversas/whatsapp/<token secreto>`, no domínio das propostas ou `PUBLIC_BASE_URL`, que precisa
ser acessível pela Evolution) e mostra o QR code. Mídias chegam em base64 no webhook (até 16 MB cada).

**API oficial (Meta).** Variáveis `META_APP_ID`, `META_APP_SECRET`, `META_WA_CONFIG_ID` (cadastro
incorporado) e `META_WEBHOOK_VERIFY_TOKEN`; webhook do app em `/api/conversas/whatsapp-oficial`
(assinado com a chave secreta do app). Passo a passo e pré-requisitos (verificação da empresa, Tech
Provider) em `docs/lancamento.md`.

Os webhooks das integrações chegam em `https://<painel>/webhooks/<provedor>`. Se o painel
estiver restrito ao IP do escritório, use o domínio das propostas
(`https://propostas.caddi.com.br/webhooks/<provedor>`): o Caddy já libera esse caminho lá.

## 6. Caddy (HTTPS) como serviço

O `deploy/Caddyfile` usa duas variáveis: `ACME_EMAIL` (avisos dos certificados) e
`PAINEL_DOMINIO`. Se os domínios forem diferentes dos padrões, ajuste o arquivo.

```powershell
nssm install caddy C:\caddy\caddy.exe run --config C:\propostas\deploy\Caddyfile
nssm set caddy AppDirectory C:\caddy
nssm set caddy AppEnvironmentExtra ACME_EMAIL=ti@caddi.com.br PAINEL_DOMINIO=painel.caddi.com.br
nssm set caddy AppStdout C:\propostas\logs\caddy.log
nssm set caddy AppStderr C:\propostas\logs\caddy.log
nssm set caddy AppRotateFiles 1
nssm set caddy AppRotateBytes 10485760
nssm start caddy
Get-Content C:\propostas\logs\caddy.log -Tail 30 -Wait   # acompanhe a emissão dos certificados
```

Acesse `https://painel.caddi.com.br`, entre com o usuário do `.env` (o sistema pede uma senha nova) e:

1. Em **Empresa e marca**, revise paleta, logos, e-mail e WhatsApp de avisos de cada empresa
   (troque de empresa no seletor do menu lateral). Domínio e prefixo ficam em **Empresas**.
2. Em **Usuários**, crie os acessos do time com o perfil adequado.
3. Crie uma proposta de teste e abra o link numa janela anônima.

## 7. Atualizar para uma nova versão

```powershell
cd C:\propostas
git pull
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py collectstatic --noinput
nssm restart propostas
```

Rode `semear` só se a versão trouxer modelos novos (ele sobrescreve os 18 modelos de fábrica
com a versão do repositório). As propostas já enviadas não mudam: cada uma guarda uma cópia
do modelo e dos preços do momento em que foi gerada.

## 8. Backup

Guarde **o banco e a pasta de uploads** (`UPLOAD_DIR`, padrão `C:\propostas\uploads`).

Para o `pg_dump` não pedir senha, crie `C:\Windows\System32\config\systemprofile\AppData\Roaming\postgresql\pgpass.conf`
(perfil da conta SYSTEM, que roda a tarefa) com a linha
`localhost:5432:propostas:propostas:SENHA_FORTE_DO_BANCO`.

Salve como `C:\propostas\backup.ps1` (ajuste a versão do PostgreSQL no caminho):

```powershell
$dia = Get-Date -Format yyyy-MM-dd
New-Item -ItemType Directory -Force C:\backup | Out-Null
& "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" -h localhost -U propostas -Fc -f "C:\backup\propostas-$dia.dump" propostas
Compress-Archive -Path C:\propostas\uploads\* -DestinationPath "C:\backup\uploads-$dia.zip" -Force
Get-ChildItem C:\backup | Where-Object LastWriteTime -lt (Get-Date).AddDays(-30) | Remove-Item
```

Agende todo dia às 2h no Agendador de Tarefas:

```powershell
schtasks /create /tn "Backup propostas" /sc daily /st 02:00 /ru SYSTEM /tr "powershell -NoProfile -ExecutionPolicy Bypass -File C:\propostas\backup.ps1"
```

Copie `C:\backup` para fora do servidor (outro disco, nuvem). Restaurar:

```powershell
nssm stop propostas
& "C:\Program Files\PostgreSQL\16\bin\pg_restore.exe" -h localhost -U propostas -d propostas --clean C:\backup\propostas-AAAA-MM-DD.dump
Expand-Archive C:\backup\uploads-AAAA-MM-DD.zip -DestinationPath C:\propostas\uploads -Force
nssm start propostas
```

Os logos padrão ficam em `publico_raiz/empresas/<empresa>/` (versionados no repositório).

## 9. Usando outro proxy que a nuvem já tem

Sem o Caddy, configure no seu proxy:

- os quatro domínios encaminhando para `http://127.0.0.1:8000`;
- os cabeçalhos `Host`, `X-Forwarded-For` e `X-Forwarded-Proto` preservados (necessários
  para a trava por domínio, o limite por IP e o HTTPS);
- nos domínios `propostas.*`, bloquear `/admin`, `/login` e `/api/uploads`;
- certificados HTTPS para os quatro domínios.

## 10. Adicionar uma nova empresa no futuro

1. Cadastre a empresa em **Empresas** (superadministrador): nome, prefixo e domínio.
2. Crie o registro DNS `propostas.<dominio>` na Hostgator.
3. Inclua o domínio na lista de `deploy/Caddyfile` e em `CSRF_TRUSTED_ORIGINS` no `.env`.
4. `nssm restart caddy` e `nssm restart propostas`.

## 11. Vender para outros clientes (painel de staff)

O painel de staff (`/admin/staff`, Configurações → Plataforma) é só dos criadores: superadministradores e, se
`STAFF_EMAILS` estiver no `.env`, só os e-mails listados ali.

1. Em **Planos**, crie os planos (ex.: Essencial, Profissional) com limite de empresas, de usuários e módulos.
2. Em **Clientes**, cadastre quem assina, escolha o plano (e exceções, se tiver) e a situação (teste até tal dia,
   ativo ou suspenso).
3. Crie a empresa do cliente em **Empresas** e vincule-a ao cliente na tela dele.

O sistema barra o que passar do plano: usuário a mais, empresa a mais e módulo fora do plano. Cliente suspenso ou
com teste vencido perde o acesso. O administrador do cliente vê o uso em **Configurações → Plano e uso** e pede
ampliação por lá; o pedido aparece no painel de staff. Não há cobrança automática. As empresas da casa (sem
cliente) ficam sem limites.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| Link abre "Proposta não encontrada" | Proposta de outra empresa, ou o proxy não repassa o `Host` |
| Certificado não emitido | DNS ainda não propagou ou portas 80/443 bloqueadas (veja `C:\propostas\logs\caddy.log`) |
| Não chegam e-mails de aviso | `SMTP_HOST` vazio (os avisos ficam só no log: `C:\propostas\logs\app.log`) |
| Erro 403 "CSRF" ao salvar | Domínio faltando em `CSRF_TRUSTED_ORIGINS` ou `ATRAS_DE_PROXY` desligado |
| Página sem estilo | Faltou `collectstatic` depois de atualizar |
| Serviço `propostas` não sobe | Veja `C:\propostas\logs\app.log`; confira `DATABASE_URL` e se o PostgreSQL está rodando |
