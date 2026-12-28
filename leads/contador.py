"""E-mail de contador na base do CNPJ. O e-mail cadastrado na Receita muitas vezes é o do escritório de
contabilidade, que cadastra o mesmo endereço em todos os clientes. Sinais usados:
  - o mesmo e-mail em 3 ou mais empresas diferentes (CNPJ básico diferente);
  - o mesmo domínio (que não seja de provedor como gmail) em 5 ou mais empresas diferentes;
  - palavras de contabilidade no e-mail (contab, contador, escritório, assessoria...).
Os contadores das duas primeiras regras são recalculados a cada importação."""

import re

from django.db import connection
from django.db.models import Q

LIMITE_EMAIL, LIMITE_DOMINIO = 3, 5
PALAVRAS = r"(contab|contador|contadora|escritorio|escrit\.|assessoria|consultoria|tributar|fiscal|cont\.|dp@|rh@|dpto|depto)"
PUBLICOS = ("gmail.com", "hotmail.com", "outlook.com", "live.com", "yahoo.com", "yahoo.com.br", "icloud.com",
            "uol.com.br", "bol.com.br", "terra.com.br", "ig.com.br", "globo.com", "msn.com", "hotmail.com.br",
            "outlook.com.br", "globomail.com", "me.com", "protonmail.com")


def recalcular() -> None:
    """Conta, para cada e-mail e domínio, em quantas empresas diferentes ele aparece."""
    with connection.cursor() as c:
        c.execute("""
            UPDATE leads_estabelecimentorf e SET email_qtd = s.n
            FROM (SELECT lower(email) AS em, COUNT(DISTINCT basico) AS n FROM leads_estabelecimentorf
                  WHERE email <> '' GROUP BY lower(email)) s
            WHERE lower(e.email) = s.em AND e.email_qtd IS DISTINCT FROM s.n""")
        c.execute("""
            UPDATE leads_estabelecimentorf e SET dominio_qtd = s.n
            FROM (SELECT split_part(lower(email), '@', 2) AS dom, COUNT(DISTINCT basico) AS n FROM leads_estabelecimentorf
                  WHERE email <> '' AND split_part(lower(email), '@', 2) <> ALL(%s) GROUP BY 1) s
            WHERE split_part(lower(e.email), '@', 2) = s.dom AND e.dominio_qtd IS DISTINCT FROM s.n""", [list(PUBLICOS)])


def q_contador() -> Q:
    """Filtro dos estabelecimentos cujo e-mail parece ser do contador."""
    return Q(email_qtd__gte=LIMITE_EMAIL) | Q(dominio_qtd__gte=LIMITE_DOMINIO) | Q(email__iregex=PALAVRAS)


def tipo(e) -> str:
    """"" (sem e-mail) | "contador" | "setor" (contato@, financeiro@...) | "proprio"."""
    email = (getattr(e, "email", "") or "").lower()
    if not email or "@" not in email:
        return ""
    if (e.email_qtd or 0) >= LIMITE_EMAIL or (e.dominio_qtd or 0) >= LIMITE_DOMINIO or re.search(PALAVRAS, email):
        return "contador"
    from marketing.verificacao import SETOR

    local = email.split("@")[0]
    if local in SETOR or local.split(".")[0] in SETOR:
        return "setor"
    return "proprio"
