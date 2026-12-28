@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Sobe o portal nesta janela (deixe aberta). Para rodar sem janela, use instalar_servico.bat.
.venv\Scripts\python servir.py
pause
