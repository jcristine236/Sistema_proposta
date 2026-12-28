"""Backup do banco e dos anexos, com rotação e cópia opcional para outro local.

    python manage.py backup

Gera data/backup/portal-AAAAMMDD-HHMM.zip (banco SQLite + pasta de anexos), apaga os backups com mais
de BACKUP_DIAS dias (padrão 30) e, se BACKUP_DESTINO estiver no .env, copia o arquivo para lá
(ex.: uma pasta do OneDrive ou um compartilhamento de rede).
"""
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Faz backup do banco e dos anexos."

    def handle(self, *args, **kw):
        db = settings.DATABASES["default"]
        if "sqlite3" not in db["ENGINE"]:
            raise CommandError("Backup automático só para SQLite. No PostgreSQL use pg_dump.")
        base = Path(settings.BASE_DIR)
        pasta = base / "data" / "backup"
        pasta.mkdir(parents=True, exist_ok=True)
        nome = f"portal-{datetime.now():%Y%m%d-%H%M}.zip"
        destino = pasta / nome
        with tempfile.TemporaryDirectory() as tmp:
            copia = Path(tmp) / "licencas.sqlite3"
            src = sqlite3.connect(db["NAME"])
            dst = sqlite3.connect(copia)
            src.backup(dst)
            dst.close()
            src.close()
            with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(copia, "licencas.sqlite3")
                anexos = Path(settings.MEDIA_ROOT)
                if anexos.exists():
                    for f in anexos.rglob("*"):
                        if f.is_file():
                            z.write(f, Path("anexos") / f.relative_to(anexos))
        self.stdout.write(self.style.SUCCESS(f"Backup criado: {destino}"))

        dias = int(os.getenv("BACKUP_DIAS", "30"))
        limite = time.time() - dias * 86400
        for antigo in pasta.glob("portal-*.zip"):
            if antigo.stat().st_mtime < limite:
                antigo.unlink()
                self.stdout.write(f"Removido backup antigo: {antigo.name}")

        externo = os.getenv("BACKUP_DESTINO", "").strip()
        if externo:
            try:
                Path(externo).mkdir(parents=True, exist_ok=True)
                shutil.copy2(destino, Path(externo) / nome)
                for antigo in Path(externo).glob("portal-*.zip"):
                    if antigo.stat().st_mtime < limite:
                        antigo.unlink()
                self.stdout.write(f"Cópia externa em: {externo}")
            except OSError as e:
                raise CommandError(f"Backup local OK, mas a cópia para {externo} falhou: {e}") from e
