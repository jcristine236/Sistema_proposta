# Gestão de Licenças — CADDI

Controle de vencimento e número de série das licenças dos clientes (Office/M365, e-mail,
antivírus, domínios, hospedagem, backup), com avisos internos por e-mail.

A base inicial (144 licenças, 31 clientes) foi importada do ClickUp em 30/11/2026
(`data/licencas.json`). A partir de agora **o sistema é a fonte oficial** — o ClickUp não é mais usado.

## Instalação

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # preencha SMTP, destinatários e senha do sistema
.venv/bin/python -m licencas.db init
```

## Uso

| O quê | Comando |
|---|---|
| Abrir o sistema web (http://localhost:5000) | `.venv/bin/python -m licencas.web` |
| Testar o SMTP | `.venv/bin/python -m licencas.notificar --teste` |
| Ver o e-mail de hoje sem enviar | `.venv/bin/python -m licencas.notificar --simular` |
| Enviar os avisos do dia | `.venv/bin/python -m licencas.notificar` |

No sistema web: consulta com filtros (situação, cliente, categoria, busca por nº de série),
cadastro/edição, **dar baixa na renovação** (com histórico), desativar licença e exportar CSV.

## Regras de aviso

- 1 e-mail consolidado por dia, só para os destinatários internos (`NOTIFICAR_PARA`).
- Avisos a **30, 15, 7, 3 dias** antes e **no dia** do vencimento.
- Depois de vencida, **avisa todo dia** até alguém dar baixa na renovação.
- Ao dar baixa, informa-se o novo vencimento e o ciclo recomeça 30 dias antes dele.
- Licenças **sem data** ou **desativadas** não geram aviso.
- Se o agendamento falhar alguns dias, no próximo envio vai só o aviso mais recente de cada licença.

Situações na tela: **VENCIDA**, **CRÍTICO** (≤ 7 dias), **ATENÇÃO** (8–30 dias), **OK**, **SEM DATA**, **INATIVA**.

## Agendamento diário

Linux (cron, todo dia às 07:30):
```
30 7 * * * cd /caminho/Sistema_proposta && .venv/bin/python -m licencas.notificar >> data/notificar.log 2>&1
```

Windows (Agendador de Tarefas): programa `C:\caminho\Sistema_proposta\.venv\Scripts\python.exe`,
argumentos `-m licencas.notificar`, iniciar em `C:\caminho\Sistema_proposta`, diário às 07:30.

## Microsoft 365 (SMTP)

`smtp.office365.com`, porta `587`, STARTTLS. A caixa usada precisa ter **SMTP autenticado**
habilitado (Admin do M365 → Usuários → usuário → E-mail → Gerenciar aplicativos de e-mail →
"SMTP autenticado"). Se o locatário usa *Padrões de segurança*/MFA, o SMTP AUTH pode estar
bloqueado — nesse caso use uma conta de serviço liberada ou outro provedor SMTP.

## Estrutura

```
licencas/
  config.py     configurações (.env)
  db.py         banco SQLite + importação inicial
  regras.py     situação e marcos de aviso
  notificar.py  e-mail diário
  web.py        sistema web (Flask)
  templates/    telas
data/licencas.json   base importada do ClickUp (semente)
```
