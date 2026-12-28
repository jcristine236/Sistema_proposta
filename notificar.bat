@echo off
rem Envia o e-mail diario de vencimentos (agendado pelo instalar_servico.bat).
cd /d "%~dp0"
if not exist data mkdir data
.venv\Scripts\python manage.py notificar_vencimentos >> data\notificar.log 2>&1
