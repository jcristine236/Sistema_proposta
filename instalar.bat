@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Instalando o Sistema de Licencas ===
if not exist .venv (
  py -m venv .venv || (echo ERRO: Python nao encontrado. Instale o Python 3.11+ em python.org & pause & exit /b 1)
)
.venv\Scripts\python -m pip install --upgrade pip -q
.venv\Scripts\pip install -r requirements.txt -q || (echo ERRO ao instalar dependencias & pause & exit /b 1)
if not exist .env (
  copy .env.example .env >nul
  .venv\Scripts\python -c "import secrets,pathlib;p=pathlib.Path('.env');p.write_text(p.read_text(encoding='utf-8').replace('troque-por-um-texto-aleatorio',secrets.token_urlsafe(40)),encoding='utf-8')"
  echo Arquivo .env criado. Edite-o depois para configurar o e-mail.
)
.venv\Scripts\python manage.py migrate --noinput
.venv\Scripts\python manage.py collectstatic --noinput -v 0
.venv\Scripts\python manage.py importar_base 2>nul && echo Base inicial importada.
echo.
echo === Pronto! ===
echo Se for a primeira instalacao, crie seu usuario:  .venv\Scripts\python manage.py createsuperuser
echo Depois rode iniciar.bat e abra http://localhost:8000
pause
