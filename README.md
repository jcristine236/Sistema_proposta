# Sistema de Licenças — CADDI

Gestão de vencimentos e números de série das licenças dos clientes (Microsoft 365/Office, e-mail,
antivírus, domínios, hospedagem, backup, certificados…), com avisos internos por e-mail.

Feito em **Python + Django**, pronto para rodar em **servidor Windows** (Waitress + WhiteNoise, banco SQLite,
sem depender de internet para a interface).

## O que tem

- **Dashboard:** indicadores por situação, gráfico de vencimentos dos próximos 12 meses (clique no mês para ver as
  licenças), licenças por tipo, próximos vencimentos, vencidas há mais tempo e clientes com pendências.
- **Licenças:** filtros por situação, cliente, tipo, período e busca (inclusive por nº de série); ordenação por
  vencimento mais próximo ou mais distante, cliente, produto; exportação para CSV (Excel).
- **Clientes:** lista ordenável (nome, próximo vencimento, mais pendências) e página do cliente com todas as licenças.
- **Tipos de licença:** cadastre seus tipos com ícone, cor e periodicidade padrão.
- **Dar baixa na renovação:** registra o novo vencimento (com sugestão automática), valor e observação; mantém o histórico.
- **Avisos por e-mail:** 30, 15, 7, 3 dias antes e no dia; depois de vencida, todo dia até dar baixa.
- Usuários com login (Django), tema claro/escuro, funciona no celular, área de administração em `/admin`.

## Instalação no Windows

Pré-requisito: **Python 3.11 ou mais novo** (python.org — marque *Add Python to PATH*).

1. Copie a pasta do projeto para o servidor, ex.: `C:\Sistemas\licencas` (evite pastas do OneDrive).
2. Dê dois cliques em **`instalar.bat`** (ou rode no PowerShell: `.\instalar.bat`).
   Ele cria o ambiente, instala as dependências, cria o `.env`, o banco e importa a base inicial.
3. Crie seu usuário:
   ```
   .venv\Scripts\python manage.py createsuperuser
   ```
4. Dê dois cliques em **`iniciar.bat`** e acesse **http://localhost:8000**
   (de outras máquinas da rede: `http://NOME-DO-SERVIDOR:8000`).

> Libere a porta 8000 no Firewall do Windows para acesso pela rede.

## Configurar o e-mail (Microsoft 365)

Edite o arquivo `.env` (Bloco de Notas): `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_REMETENTE`,
`NOTIFICAR_PARA` e `APP_URL` (endereço do sistema, usado nos links do e-mail). Depois teste:

```
.venv\Scripts\python manage.py notificar_vencimentos --teste
.venv\Scripts\python manage.py notificar_vencimentos --simular
```

O `--simular` não envia nada e salva o e-mail em `data\emails\simulado.html` para você ver como ficou.

A caixa precisa ter **SMTP autenticado** habilitado (Admin do Microsoft 365 → Usuários → usuário → E-mail →
Gerenciar aplicativos de e-mail → *SMTP autenticado*). Com MFA/Padrões de segurança ativos o SMTP costuma ser
bloqueado — use uma conta de serviço liberada.

## Agendamentos (Agendador de Tarefas do Windows)

| Tarefa | Programa | Quando |
|---|---|---|
| Avisos por e-mail | `C:\Sistemas\licencas\notificar.bat` | Diário, 07:30 |
| Backup do banco | `C:\Sistemas\licencas\backup.bat` | Diário, 23:00 |
| Sistema no ar | `C:\Sistemas\licencas\iniciar.bat` | "Ao iniciar o computador", executar mesmo sem usuário conectado |

O log dos avisos fica em `data\notificar.log`; os backups em `data\backup\`.

## Comandos úteis

| O quê | Comando |
|---|---|
| Rodar os testes | `.venv\Scripts\python manage.py test licencas` |
| Criar outro usuário | `.venv\Scripts\python manage.py createsuperuser` (ou em `/admin`) |
| Atualizar após nova versão | rode `instalar.bat` de novo (não apaga dados) |

## Estrutura

```
config/            configurações do Django
licencas/          app: modelos, telas, regras de aviso, comandos
  management/commands/importar_base.py          importa data/licencas.json (base vinda do ClickUp)
  management/commands/notificar_vencimentos.py  e-mail diário
static/            CSS do sistema + Bootstrap, ícones e Chart.js (locais, sem CDN)
data/              banco (licencas.sqlite3), base inicial, logs e backups
servir.py          servidor de produção (Waitress)
*.bat              instalar, iniciar, notificar, backup
```
