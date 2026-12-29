"""Configuração do sistema de propostas (Django).

Tudo que muda entre máquinas vem de .env (veja .env.example).
"""

import sys
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
# Chave única de ambiente: DEBUG=true é teste local; DEBUG=false é produção e desliga
# tudo que é de teste (páginas de erro detalhadas, ALLOW_ANY_HOST, MODO_HTTP, webhook sem token).
DEBUG = env.bool("DEBUG", default=False)
if not DEBUG and (len(SECRET_KEY) < 32 or SECRET_KEY.startswith("gere-uma")):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("Com DEBUG=false, defina SECRET_KEY no .env com 32+ caracteres aleatórios.")

# O host de cada proposta é validado contra o domínio da empresa (ver publico/),
# por isso aqui todos os hosts são aceitos.
ALLOWED_HOSTS = ["*"]

ALLOW_ANY_HOST = DEBUG and env.bool("ALLOW_ANY_HOST", default=False)
MODO_HTTP = DEBUG and env.bool("MODO_HTTP", default=False)
PUBLIC_BASE_URL = env("PUBLIC_BASE_URL", default="")
PUBLIC_PROTOCOL = env("PUBLIC_PROTOCOL", default="https")
ADMIN_BASE_URL = env("ADMIN_BASE_URL", default="")
UPLOAD_DIR = (BASE_DIR / env("UPLOAD_DIR", default="./uploads")).resolve()
# Criadores da plataforma (painel de staff). Vazio = qualquer superadministrador.
STAFF_EMAILS = [e.strip().lower() for e in env("STAFF_EMAILS", default="").split(",") if e.strip()]

# Atrás do Caddy (HTTPS no proxy, waitress em http://127.0.0.1): confia no X-Forwarded-Proto
# para o Django saber que a requisição original era HTTPS (cookies seguros e checagem de CSRF).
if env.bool("ATRAS_DE_PROXY", default=not MODO_HTTP):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# D4Sign: credenciais da conta (o cofre, o modelo e o signatário ficam por empresa)
D4SIGN_AMBIENTE = env("D4SIGN_AMBIENTE", default="sandbox").lower()
D4SIGN_TOKEN_API = env("D4SIGN_TOKEN_API", default="")
D4SIGN_CRYPT_KEY = env("D4SIGN_CRYPT_KEY", default="")
D4SIGN_WEBHOOK_TOKEN = env("D4SIGN_WEBHOOK_TOKEN", default="")
# Chave(s) do cofre de credenciais das integrações (integracoes/cofre.py)
CHAVE_COFRE = env("CHAVE_COFRE", default="")
# Confere no DNS se o domínio do e-mail recebe mensagens antes de inscrever em cadência (os testes desligam)
VERIFICAR_DNS_EMAIL = env.bool("VERIFICAR_DNS_EMAIL", default="test" not in sys.argv[1:2])
D4SIGN_BASE_URL = env("D4SIGN_BASE_URL", default="")

# Avisos por e-mail (sem SMTP_HOST, o aviso só vai para o log) — src/lib/email.ts
SMTP_HOST = env("SMTP_HOST", default="")
EMAIL_HOST = SMTP_HOST
EMAIL_PORT = env.int("SMTP_PORT", default=587)
EMAIL_USE_SSL = env.bool("SMTP_SECURE", default=False)
EMAIL_USE_TLS = not EMAIL_USE_SSL and EMAIL_PORT == 587
EMAIL_HOST_USER = env("SMTP_USER", default="")
EMAIL_HOST_PASSWORD = env("SMTP_PASS", default="")
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env("SMTP_FROM", default="") or EMAIL_HOST_USER or "webmaster@localhost"

# Avisos por WhatsApp: "evolution", "meta" ou "webhook" (vazio = só log) — src/lib/whatsapp.ts
WHATSAPP_PROVIDER = env("WHATSAPP_PROVIDER", default="")
EVOLUTION_URL = env("EVOLUTION_URL", default="")
EVOLUTION_INSTANCE = env("EVOLUTION_INSTANCE", default="")
EVOLUTION_APIKEY = env("EVOLUTION_APIKEY", default="")
META_TOKEN = env("META_TOKEN", default="")
META_PHONE_ID = env("META_PHONE_ID", default="")
META_TEMPLATE = env("META_TEMPLATE", default="")
META_TEMPLATE_LANG = env("META_TEMPLATE_LANG", default="pt_BR")
WHATSAPP_WEBHOOK_URL = env("WHATSAPP_WEBHOOK_URL", default="")
WHATSAPP_WEBHOOK_SECRET = env("WHATSAPP_WEBHOOK_SECRET", default="")
# Conversas → WhatsApp da empresa. QR code: usa o servidor Evolution acima (EVOLUTION_URL/EVOLUTION_APIKEY),
# com uma instância por empresa. API oficial: app da plataforma na Meta (cadastro incorporado).
META_APP_ID = env("META_APP_ID", default="")
META_APP_SECRET = env("META_APP_SECRET", default="")
META_WA_CONFIG_ID = env("META_WA_CONFIG_ID", default="")
META_WEBHOOK_VERIFY_TOKEN = env("META_WEBHOOK_VERIFY_TOKEN", default="")
META_GRAPH_VERSION = env("META_GRAPH_VERSION", default="v23.0")
# Facebook e Instagram (Direct/Messenger) pelo mesmo app; configuração do "Login do Facebook para Empresas"
# (opcional: sem ela, o login pede as permissões pela lista de escopos)
META_SOCIAL_CONFIG_ID = env("META_SOCIAL_CONFIG_ID", default="")

# Outras redes (Conversas → Redes sociais e Marketing → Calendário de posts). Cada uma é um app da plataforma:
# o cliente só clica em "Conectar". Rede sem chave aparece como "ainda não ativada". Ver docs/lancamento.md.
LINKEDIN_CLIENT_ID = env("LINKEDIN_CLIENT_ID", default="")
LINKEDIN_CLIENT_SECRET = env("LINKEDIN_CLIENT_SECRET", default="")
LINKEDIN_VERSAO = env("LINKEDIN_VERSAO", default="202506")
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")  # YouTube e Perfil da Empresa no Google
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")
TIKTOK_CLIENT_KEY = env("TIKTOK_CLIENT_KEY", default="")
TIKTOK_CLIENT_SECRET = env("TIKTOK_CLIENT_SECRET", default="")
PINTEREST_APP_ID = env("PINTEREST_APP_ID", default="")
PINTEREST_APP_SECRET = env("PINTEREST_APP_SECRET", default="")
X_CLIENT_ID = env("X_CLIENT_ID", default="")
X_CLIENT_SECRET = env("X_CLIENT_SECRET", default="")
THREADS_APP_ID = env("THREADS_APP_ID", default="")
THREADS_APP_SECRET = env("THREADS_APP_SECRET", default="")

# Assistente de IA (Claude, da Anthropic). A chave é da plataforma: o cliente final não configura nada.
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")
IA_MODELO = env("IA_MODELO", default="claude-opus-5-6")
IA_ESFORCO = env("IA_ESFORCO", default="medium")  # low | medium | high
# Modelos dos planos de IA "intermediário" e "leve" (o "avançado" é o IA_MODELO)
IA_MODELO_INTERMEDIARIO = env("IA_MODELO_INTERMEDIARIO", default="claude-sonnet-5-6")
IA_MODELO_LEVE = env("IA_MODELO_LEVE", default="claude-haiku-5-5")
IA_COTACAO_DOLAR = env("IA_COTACAO_DOLAR", default="5.80")  # para mostrar o custo da IA em reais (com IOF/folga)
IA_AVISO_EMAIL = env("IA_AVISO_EMAIL", default="")  # quem recebe os pedidos de pacote extra (o dono da plataforma)

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "nucleo",
    "fila",
    "integracoes",
    "contatos",
    "agenda",
    "comercial",
    "marketing",
    "leads",
    "conversas",
    "assistente",
    "automacoes",
    "propostas",
    "painel",
    "publico",
]

MIDDLEWARE = [
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "nucleo.seguranca.CabecalhosMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "nucleo.auth.SessaoMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.csrf",
                "painel.context_processors.painel",
            ],
            "builtins": ["painel.templatetags.painel"],
        },
    },
]

DATABASES = {"default": env.db("DATABASE_URL")}
# Nome do banco de testes configurável (permite rodar duas suítes ao mesmo tempo)
if env("TEST_DB_NAME", default=""):
    DATABASES["default"]["TEST"] = {"NAME": env("TEST_DB_NAME")}
DATABASES["default"]["CONN_MAX_AGE"] = 60

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Serve /empresas/... (logos) direto da raiz, como o public/ do Next.
WHITENOISE_ROOT = BASE_DIR / "publico_raiz"

SESSION_COOKIE_NAME = "pp_sessao"
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not MODO_HTTP
CSRF_COOKIE_SECURE = not MODO_HTTP
CSRF_COOKIE_SAMESITE = "Lax"

# Erros e avisos no console (o NSSM grava em logspp.log); sem isso, com DEBUG=false, somem
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"django": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "nucleo.Usuario"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]

