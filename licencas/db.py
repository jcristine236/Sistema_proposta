"""Banco SQLite do sistema de licenças.

    python -m licencas.db init      # cria o banco e importa a base inicial (data/licencas.json)
"""
import json
import sqlite3
import sys

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS licencas (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente               TEXT NOT NULL,
    produto               TEXT NOT NULL,
    categoria             TEXT NOT NULL DEFAULT 'Outros',
    fornecedor            TEXT,
    numero_serie          TEXT,
    quantidade            INTEGER,
    periodicidade         TEXT,             -- Mensal, Anual, Bienal...
    renovacao_automatica  INTEGER NOT NULL DEFAULT 0,
    vencimento            TEXT,             -- AAAA-MM-DD
    observacoes           TEXT,
    ativo                 INTEGER NOT NULL DEFAULT 1,
    origem_clickup_id     TEXT,
    criado_em             TEXT NOT NULL,
    atualizado_em         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_licencas_venc ON licencas(vencimento);

CREATE TABLE IF NOT EXISTS renovacoes (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    licenca_id           INTEGER NOT NULL REFERENCES licencas(id) ON DELETE CASCADE,
    vencimento_anterior  TEXT,
    vencimento_novo      TEXT NOT NULL,
    observacao           TEXT,
    registrado_em        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notificacoes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    licenca_id  INTEGER NOT NULL REFERENCES licencas(id) ON DELETE CASCADE,
    vencimento  TEXT NOT NULL,   -- vencimento ao qual o aviso se refere
    marco       TEXT NOT NULL,   -- '30','15','7','3','0' ou 'vencida:AAAA-MM-DD'
    enviado_em  TEXT NOT NULL,
    UNIQUE (licenca_id, vencimento, marco)
);
"""

CATEGORIAS = ["Office / M365", "E-mail", "Antivírus", "Domínio", "Hospedagem", "Backup", "Outros"]
PERIODICIDADES = ["Mensal", "Anual", "Bienal", "Trienal", "Outra"]


def conectar() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def criar(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)


def importar_base_inicial(con: sqlite3.Connection) -> int:
    """Importa data/licencas.json (export do ClickUp) se o banco estiver vazio."""
    if con.execute("SELECT COUNT(*) FROM licencas").fetchone()[0]:
        return 0
    arq = config.ROOT / "data" / "licencas.json"
    regs = json.loads(arq.read_text(encoding="utf-8"))
    ts = config.agora()
    for r in regs:
        obs = r.get("observacoes") or ""
        o = obs.lower()
        periodicidade = "Mensal" if "mensal" in o else ("Anual" if "anual" in o else None)
        auto = int("automática" in o or "automatica" in o or "cartão" in o)
        con.execute(
            """INSERT INTO licencas (cliente, produto, categoria, numero_serie, quantidade,
                   periodicidade, renovacao_automatica, vencimento, observacoes, ativo,
                   origem_clickup_id, criado_em, atualizado_em)
               VALUES (?,?,?,?,?,?,?,?,?,1,?,?,?)""",
            (r["cliente"], r["produto"], r["categoria"], r.get("numero_serie"),
             r.get("quantidade"), periodicidade, auto, r.get("vencimento"), obs or None,
             r.get("id"), ts, ts),
        )
    con.commit()
    return len(regs)


def init() -> None:
    with conectar() as con:
        criar(con)
        n = importar_base_inicial(con)
    print(f"Banco pronto em {config.DB_PATH}" + (f" — {n} licenças importadas" if n else ""))


if __name__ == "__main__":
    if sys.argv[1:] == ["init"]:
        init()
    else:
        print(__doc__)
