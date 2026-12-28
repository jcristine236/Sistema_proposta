@echo off
rem Usado pela tarefa agendada "Portal CADDI - Servidor". Nao precisa rodar manualmente.
cd /d "%~dp0"
if not exist data mkdir data
.venv\Scripts\python servir.py >> data\servidor.log 2>&1
