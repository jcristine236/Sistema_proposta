"""Cofre de credenciais: guarda tokens e senhas de serviços externos criptografados por empresa.

A chave vem de CHAVE_COFRE no .env (uma ou mais, separadas por vírgula; a primeira cifra, todas
decifram, o que permite trocar a chave sem perder nada). Gere com:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Sem CHAVE_COFRE, só em DEBUG, a chave é derivada do SECRET_KEY (para testes locais).
"""

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class CofreIlegivel(Exception):
    """A credencial existe, mas não abre com as chaves atuais (CHAVE_COFRE trocada)."""


def _chaves() -> MultiFernet:
    brutas = [c.strip() for c in (getattr(settings, "CHAVE_COFRE", "") or "").split(",") if c.strip()]
    if not brutas:
        if not settings.DEBUG:
            raise ImproperlyConfigured("Defina CHAVE_COFRE no .env para guardar credenciais de integrações.")
        brutas = [base64.urlsafe_b64encode(hashlib.sha256(f"cofre:{settings.SECRET_KEY}".encode()).digest()).decode()]
    try:
        return MultiFernet([Fernet(c.encode()) for c in brutas])
    except ValueError as e:
        raise ImproperlyConfigured("CHAVE_COFRE inválida: gere com Fernet.generate_key().") from e


def cifrar(dados: dict) -> str:
    return _chaves().encrypt(json.dumps(dados, ensure_ascii=False).encode()).decode()


def decifrar(texto: str) -> dict:
    try:
        return json.loads(_chaves().decrypt(texto.encode()))
    except InvalidToken as e:
        raise CofreIlegivel("credencial não abre com a CHAVE_COFRE atual") from e


def guardar(empresa, provedor: str, dados: dict, conta: str = "", usuario=None, expira_em=None):
    from integracoes.models import Credencial

    c, _ = Credencial.objects.update_or_create(
        empresa=empresa, provedor=provedor,
        defaults={"cifrado": cifrar(dados), "conta": conta[:200], "expira_em": expira_em, "criado_por": usuario})
    return c


def ler(empresa, provedor: str) -> dict | None:
    from integracoes.models import Credencial

    c = Credencial.objects.filter(empresa=empresa, provedor=provedor).first()
    return decifrar(c.cifrado) if c else None


def apagar(empresa, provedor: str) -> bool:
    from integracoes.models import Credencial

    n, _ = Credencial.objects.filter(empresa=empresa, provedor=provedor).delete()
    return bool(n)


def recifrar() -> int:
    """Depois de pôr uma chave nova na frente de CHAVE_COFRE: recifra tudo com ela."""
    from integracoes.models import Credencial

    f, n = _chaves(), 0
    for c in Credencial.objects.all():
        c.cifrado = f.rotate(c.cifrado.encode()).decode()
        c.save(update_fields=["cifrado"])
        n += 1
    return n
