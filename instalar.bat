@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Instalando o Portal CADDI ===
if not exist .venv (
  py -m venv .venv || (echo ERRO: Python nao encontrado. Instale o Python 3.11+ em python.org & pause & exit /b 1)
)
.venv\Scripts\python -m pip install --upgrade pip -q
.venv\Scripts\pip install -r requirements.txt -q || (echo ERRO ao instalar dependencias & pause & exit /b 1)
.venv\Scripts\python scripts\preparar_env.py
.venv\Scripts\python manage.py migrate --noinput || (echo ERRO ao preparar o banco & pause & exit /b 1)
.venv\Scripts\python manage.py collectstatic --noinput --clear -v 0
.venv\Scripts\python manage.py importar_base 2>nul && echo Base inicial importada.
echo.
echo === Pronto! ===
echo Primeira instalacao? Crie seu usuario:  .venv\Scripts\python manage.py createsuperuser
echo Depois rode iniciar.bat (ou instalar_servico.bat como administrador) e abra http://localhost:8000
pause
