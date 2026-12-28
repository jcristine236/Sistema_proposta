"""Atualiza o Portal CADDI a partir do ZIP baixado do GitHub, sem perder dados.

    .venv\\Scripts\\python scripts\\atualizar.py [caminho\\do\\arquivo.zip] [--sim]

Sem caminho, usa o ZIP "Sistema_proposta*.zip" mais recente da pasta Downloads.

O que faz, nesta ordem:
  1. mostra a versão atual e a do ZIP e pede confirmação;
  2. para o serviço (se instalado com instalar_servico.bat);
  3. faz backup do banco e dos anexos (data/backup);
  4. substitui os arquivos do sistema pelos do ZIP — NUNCA mexe em .env, data/ e .venv/;
  5. instala dependências, aplica migrações e atualiza os arquivos de interface;
  6. inicia o serviço de novo.
"""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PRESERVAR = {".env", "data", ".venv", "staticfiles", ".git"}
TAREFA = "Portal CADDI - Servidor"
PY = sys.executable


def versao_de(pasta: Path) -> str:
    f = pasta / "core" / "versao.py"
    if not f.exists():
        return "1.x"
    m = re.search(r'VERSAO\s*=\s*"([^"]+)"', f.read_text(encoding="utf-8"))
    return m.group(1) if m else "?"


def achar_zip(arg: str | None) -> Path:
    if arg:
        p = Path(arg).expanduser()
        if not p.exists():
            sys.exit(f"Arquivo não encontrado: {p}")
        return p
    downloads = Path.home() / "Downloads"
    zips = sorted(downloads.glob("Sistema_proposta*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not zips:
        sys.exit(f"Nenhum ZIP 'Sistema_proposta*.zip' em {downloads}. Baixe do GitHub ou informe o caminho.")
    return zips[0]


def rodar(*args, checar=True):
    print("  >", " ".join(str(a) for a in args))
    r = subprocess.run([str(a) for a in args], cwd=RAIZ)
    if checar and r.returncode != 0:
        sys.exit(f"Falhou: {' '.join(str(a) for a in args)}")
    return r.returncode


def servico(acao: str):
    if os.name != "nt":
        return False
    r = subprocess.run(["schtasks", "/Query", "/TN", TAREFA], capture_output=True)
    if r.returncode != 0:
        return False
    subprocess.run(["schtasks", f"/{acao}", "/TN", TAREFA], capture_output=True)
    return True


def backup_previo():
    """Cópia do banco e dos anexos antes de mexer em qualquer arquivo (não depende da versão instalada)."""
    db = RAIZ / "data" / "licencas.sqlite3"
    if not db.exists():
        print("   (sem banco SQLite local — pulei; se usa PostgreSQL faça pg_dump antes)")
        return
    pasta = RAIZ / "data" / "backup"
    pasta.mkdir(parents=True, exist_ok=True)
    nome = pasta / f"antes-da-atualizacao-{datetime.now():%Y%m%d-%H%M%S}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / "licencas.sqlite3"
        src, dst = sqlite3.connect(db), sqlite3.connect(copia)
        src.backup(dst)
        dst.close()
        src.close()
        with zipfile.ZipFile(nome, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copia, "licencas.sqlite3")
            anexos = RAIZ / "data" / "anexos"
            if anexos.exists():
                for f in anexos.rglob("*"):
                    if f.is_file():
                        z.write(f, Path("anexos") / f.relative_to(anexos))
    print(f"   Backup salvo em {nome}")


def espelhar(origem: Path, destino: Path):
    """Deixa `destino` igual a `origem` (apaga o que não existe mais), ignorando caches."""
    destino.mkdir(parents=True, exist_ok=True)
    nomes = {p.name for p in origem.iterdir()}
    for p in destino.iterdir():
        if p.name == "__pycache__":
            continue
        if p.name not in nomes:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for p in origem.iterdir():
        if p.name == "__pycache__":
            continue
        alvo = destino / p.name
        if p.is_dir():
            if alvo.exists() and not alvo.is_dir():
                alvo.unlink()
            espelhar(p, alvo)
        else:
            if alvo.is_dir():
                shutil.rmtree(alvo)
            shutil.copy2(p, alvo)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sim = "--sim" in sys.argv
    arq = achar_zip(args[0] if args else None)

    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(arq) as z:
            z.extractall(tmp)
        candidatos = [p.parent for p in Path(tmp).rglob("manage.py")]
        if not candidatos:
            sys.exit("O ZIP não parece ser do Portal CADDI (manage.py não encontrado).")
        nova = min(candidatos, key=lambda p: len(p.parts))

        print(f"\nArquivo: {arq}")
        print(f"Versão instalada: {versao_de(RAIZ)}   →   versão do ZIP: {versao_de(nova)}\n")
        if not sim and input("Continuar com a atualização? [s/N] ").strip().lower() not in ("s", "sim"):
            sys.exit("Cancelado.")

        print("\n1) Parando o serviço…")
        if not servico("End"):
            print("   (serviço não instalado — feche a janela do iniciar.bat se estiver aberta)")

        print("2) Backup do banco e dos anexos…")
        backup_previo()

        print("3) Copiando os arquivos novos (sem tocar em .env, data e .venv)…")
        for p in nova.iterdir():
            if p.name in PRESERVAR or p.name == "__pycache__":
                continue
            alvo = RAIZ / p.name
            if p.is_dir():
                espelhar(p, alvo)
            else:
                shutil.copy2(p, alvo)

    print("4) Dependências, banco e interface…")
    rodar(PY, "-m", "pip", "install", "-q", "-r", "requirements.txt")
    rodar(PY, "scripts/preparar_env.py")
    rodar(PY, "manage.py", "migrate", "--noinput")
    rodar(PY, "manage.py", "collectstatic", "--noinput", "--clear", "-v", "0")
    rodar(PY, "manage.py", "check")

    print("5) Iniciando…")
    if servico("Run"):
        print("   Serviço iniciado.")
    else:
        print("   Rode o iniciar.bat para subir o portal.")
    print(f"\nPronto! Portal atualizado para a versão {versao_de(RAIZ)}.")


if __name__ == "__main__":
    main()
