"""Servidor de produção do Portal CADDI (Waitress) — funciona no Windows.

    python servir.py            # usa HOST/PORTA do .env (padrão 0.0.0.0:8000)
"""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from django.core.wsgi import get_wsgi_application  # noqa: E402
from waitress import serve  # noqa: E402

application = get_wsgi_application()

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    porta = int(os.getenv("PORTA", "8000"))
    print(f"Portal CADDI no ar em http://{'localhost' if host == '0.0.0.0' else host}:{porta}  (Ctrl+C para parar)")
    serve(application, host=host, port=porta, threads=8)
