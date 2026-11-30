# Gestão de Licenças — CADDI

Sistema de gestão de vencimento e números de série de licenças dos clientes.

## Etapa 1 — Base de consulta (importada do ClickUp)

- `data/licencas.json` / `data/licencas.csv` — base inicial extraída do ClickUp
  (Espaço **Área do Cliente**, tarefas com status `licenças` + lista *Quadro de Licenças* da CADDI).
  A lista modelo "Cliente Padrão" foi ignorada.
- `scripts/importar_clickup.py` — regera a base a partir do export.
- `scripts/consultar.py` — consulta de vencimentos.

```bash
python3 scripts/consultar.py --dias 60
python3 scripts/consultar.py --cliente monteiro
python3 scripts/consultar.py --sem-data
```

Faixas: **VENCIDA** (< 0 dias), **CRÍTICO** (≤ 30), **ATENÇÃO** (≤ 60), **OK**, **SEM DATA**.

Campos `numero_serie` e `quantidade` já existem na base, ainda sem dados (próxima etapa).

## Próximas etapas
- Notificação por e-mail perto do vencimento
- Cadastro e edição de licenças / números de série
