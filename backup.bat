@echo off
rem Copia o banco de dados para data\backup\licencas-AAAAMMDD.sqlite3 (agende 1x por dia).
cd /d "%~dp0"
if not exist data\backup mkdir data\backup
.venv\Scripts\python -c "import sqlite3,datetime;s=sqlite3.connect('data/licencas.sqlite3');d=sqlite3.connect('data/backup/licencas-'+datetime.date.today().strftime('%%Y%%m%%d')+'.sqlite3');s.backup(d);d.close();s.close()"
