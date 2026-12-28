@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Atualiza o portal a partir do ZIP mais recente da pasta Downloads (ou: atualizar.bat caminho\do\arquivo.zip)
rem Faz backup antes e nunca mexe em .env, data\ e .venv\.
.venv\Scripts\python scripts\atualizar.py %*
pause
