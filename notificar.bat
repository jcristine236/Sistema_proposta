@echo off
rem Agende este arquivo no Agendador de Tarefas do Windows para rodar 1x por dia.
cd /d "%~dp0"
.venv\Scripts\python manage.py notificar_vencimentos >> data\notificar.log 2>&1
