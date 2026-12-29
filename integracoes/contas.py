"""Caixas de e-mail próprias dos usuários: servidores prontos dos provedores mais usados, teste e conexão.

Microsoft 365 e Outlook.com não aceitam mais senha em IMAP/SMTP (só login moderno): esses usam a integração
Microsoft 365 da empresa (Graph), que já envia e lê pela caixa de cada vendedor.
"""

import imaplib
import smtplib

from django.core.mail import get_connection
from django.utils import timezone

from integracoes import cofre

# chave: (nome, smtp, porta smtp, imap, porta imap, dica)
PROVEDORES = {
    "gmail": ("Gmail / Google Workspace", "smtp.gmail.com", 587, "imap.gmail.com", 993,
              "Ative a verificação em 2 etapas e crie uma senha de app em myaccount.google.com/apppasswords."),
    "icloud": ("iCloud (Apple)", "smtp.mail.me.com", 587, "imap.mail.me.com", 993,
               "Crie uma senha de app em account.apple.com → Iniciar sessão e segurança → Senhas de app."),
    "yahoo": ("Yahoo", "smtp.mail.yahoo.com", 465, "imap.mail.yahoo.com", 993,
              "Gere uma senha de app em Segurança da conta do Yahoo."),
    "zoho": ("Zoho Mail", "smtp.zoho.com", 465, "imap.zoho.com", 993, "Com 2 etapas ligadas, use uma senha de app."),
    "hostgator": ("Hostgator", "mail.{dominio}", 465, "mail.{dominio}", 993,
                  "Use o e-mail completo e a senha da caixa (criada no cPanel)."),
    "locaweb": ("Locaweb", "email-ssl.com.br", 465, "email-ssl.com.br", 993, "Use o e-mail completo e a senha da caixa."),
    "uol": ("UOL Host", "smtps.uol.com.br", 587, "imap.uol.com.br", 993, "Use o e-mail completo e a senha da caixa."),
    "kinghost": ("KingHost", "smtpi.kinghost.net", 587, "imap.kinghost.net", 993,
                 "Use o e-mail completo e a senha da caixa."),
    "hostinger": ("Hostinger", "smtp.hostinger.com", 465, "imap.hostinger.com", 993,
                  "Use o e-mail completo e a senha da caixa."),
    "titan": ("Titan (Hostinger, HostGator Titan)", "smtp.titan.email", 465, "imap.titan.email", 993,
              "Use o e-mail completo e a senha da caixa."),
    "outro": ("Outro servidor (IMAP/SMTP)", "", 587, "", 993,
              "Pegue os dados de servidor com o seu provedor (\"configurar no Outlook/celular\")."),
}

AVISO_MICROSOFT = ("Microsoft 365, Outlook.com e Hotmail não aceitam mais senha para apps de terceiros. Peça ao "
                   "administrador para ligar a integração Microsoft 365 da empresa (Marketing → Envio de e-mail): "
                   "aí a sua caixa envia e lê sem senha nenhuma aqui.")


def servidores(provedor: str, email: str) -> dict:
    nome, smtp, ps, imap, pi, dica = PROVEDORES.get(provedor, PROVEDORES["outro"])
    dominio = email.rsplit("@", 1)[-1] if "@" in email else ""
    return {"nome": nome, "smtp_host": smtp.replace("{dominio}", dominio), "smtp_porta": ps,
            "imap_host": imap.replace("{dominio}", dominio), "imap_porta": pi, "dica": dica}


def conta_do(empresa, usuario):
    from integracoes.models import ContaEmail

    if usuario is None:
        return None
    return ContaEmail.objects.filter(empresa=empresa, usuario=usuario, ativa=True).first()


def senha(conta) -> str:
    return (cofre.ler(conta.empresa, conta.chave_cofre) or {}).get("senha", "")


def conexao(conta):
    """Conexão SMTP do Django para a caixa do usuário."""
    p = conta.smtp_porta
    return get_connection("django.core.mail.backends.smtp.EmailBackend", host=conta.smtp_host, port=p,
                          username=conta.login, password=senha(conta), use_tls=p == 587, use_ssl=p == 465, timeout=20)


def dados_imap(conta) -> dict:
    return {"host": conta.imap_host, "porta": conta.imap_porta, "usuario": conta.login, "senha": senha(conta)}


def testar(conta, senha_digitada: str | None = None) -> str:
    """Entra no SMTP (e no IMAP, se houver). Devolve "" se deu certo ou o problema em português."""
    pw = senha_digitada if senha_digitada is not None else senha(conta)
    try:
        cls = smtplib.SMTP_SSL if conta.smtp_porta == 465 else smtplib.SMTP
        with cls(conta.smtp_host, conta.smtp_porta, timeout=15) as s:
            if conta.smtp_porta == 587:
                s.starttls()
            s.login(conta.login, pw)
    except smtplib.SMTPAuthenticationError:
        return "Envio (SMTP): usuário ou senha recusados. Muitos provedores pedem uma senha de app."
    except (smtplib.SMTPException, OSError) as e:
        return f"Envio (SMTP): não conectou em {conta.smtp_host}:{conta.smtp_porta} ({type(e).__name__})."
    if conta.imap_host:
        try:
            con = (imaplib.IMAP4_SSL(conta.imap_host, conta.imap_porta, timeout=15) if conta.imap_porta == 993
                   else imaplib.IMAP4(conta.imap_host, conta.imap_porta, timeout=15))
            try:
                if conta.imap_porta != 993:
                    con.starttls()
                con.login(conta.login, pw)
            finally:
                try:
                    con.logout()
                except (imaplib.IMAP4.error, OSError):
                    pass
        except imaplib.IMAP4.error:
            return "Leitura (IMAP): usuário ou senha recusados."
        except OSError as e:
            return f"Leitura (IMAP): não conectou em {conta.imap_host}:{conta.imap_porta} ({type(e).__name__})."
    return ""


def registrar_teste(conta, problema: str) -> None:
    conta.erro = problema[:300]
    if not problema:
        conta.testada_em = timezone.now()
    conta.save(update_fields=["erro", "testada_em"])
