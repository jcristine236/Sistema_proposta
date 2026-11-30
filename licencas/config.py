import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _lista(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


SMTP_HOST = os.getenv("SMTP_HOST", "smtp.office365.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USUARIO = os.getenv("SMTP_USUARIO", "")
SMTP_SENHA = os.getenv("SMTP_SENHA", "")
SMTP_REMETENTE = os.getenv("SMTP_REMETENTE", SMTP_USUARIO)
NOTIFICAR_PARA = _lista(os.getenv("NOTIFICAR_PARA", ""))

MARCOS_DIAS = sorted({int(x) for x in _lista(os.getenv("MARCOS_DIAS", "30,15,7,3,0"))}, reverse=True)

APP_URL = os.getenv("APP_URL", "http://localhost:5000").rstrip("/")
APP_SENHA = os.getenv("APP_SENHA", "")
SECRET_KEY = os.getenv("SECRET_KEY", "dev-inseguro")
DB_PATH = ROOT / os.getenv("DB_PATH", "data/licencas.db")
FUSO = ZoneInfo(os.getenv("FUSO", "America/Sao_Paulo"))


def hoje() -> date:
    return datetime.now(FUSO).date()


def agora() -> str:
    return datetime.now(FUSO).strftime("%Y-%m-%d %H:%M:%S")
