@echo off
rem Backup do banco e dos anexos em data\backup (guarda 30 dias; BACKUP_DESTINO no .env copia para outro local).
cd /d "%~dp0"
if not exist data mkdir data
.venv\Scripts\python manage.py backup >> data\backup.log 2>&1
