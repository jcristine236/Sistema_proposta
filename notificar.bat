@echo off
rem Todo dia (agendado pelo instalar_servico.bat): 1) atualiza as consultas automaticas (dominios, SSL)
rem e registra renovacoes detectadas; 2) envia o e-mail de vencimentos.
cd /d "%~dp0"
if not exist data mkdir data
.venv\Scripts\python manage.py consultar_vencimentos >> data\notificar.log 2>&1
.venv\Scripts\python manage.py notificar_vencimentos >> data\notificar.log 2>&1
