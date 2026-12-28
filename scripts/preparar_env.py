"""Cria o arquivo .env na primeira instalação (ou corrige uma chave secreta padrão).

- SECRET_KEY aleatória
- ALLOWED_HOSTS com localhost, o nome do computador e os IPs da máquina
- APP_URL com o nome do computador (usado nos links dos e-mails)
"""
import secrets
import socket
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ENV = RAIZ / ".env"
EXEMPLO = RAIZ / ".env.example"


def hosts():
    nome = socket.gethostname()
    lista = ["localhost", "127.0.0.1", nome, nome.lower()]
    try:
        lista += [ip for ip in socket.gethostbyname_ex(nome)[2] if not ip.startswith("127.")]
    except OSError:
        pass
    vistos = []
    for h in lista:
        if h and h not in vistos:
            vistos.append(h)
    return nome, vistos


def main():
    if not ENV.exists():
        nome, lista = hosts()
        texto = EXEMPLO.read_text(encoding="utf-8")
        texto = texto.replace("SECRET_KEY=troque-por-um-texto-aleatorio", f"SECRET_KEY={secrets.token_urlsafe(40)}")
        texto = texto.replace("ALLOWED_HOSTS=localhost,127.0.0.1", "ALLOWED_HOSTS=" + ",".join(lista))
        texto = texto.replace("APP_URL=http://localhost:8000", f"APP_URL=http://{nome}:8000")
        ENV.write_text(texto, encoding="utf-8")
        print(f"Arquivo .env criado (acesso liberado para: {', '.join(lista)}). Edite-o para configurar o e-mail.")
        return
    texto = ENV.read_text(encoding="utf-8")
    if "SECRET_KEY=troque-por-um-texto-aleatorio" in texto or "SECRET_KEY=\n" in texto:
        texto = texto.replace("SECRET_KEY=troque-por-um-texto-aleatorio", f"SECRET_KEY={secrets.token_urlsafe(40)}")
        ENV.write_text(texto, encoding="utf-8")
        print("SECRET_KEY gerada no .env.")


if __name__ == "__main__":
    main()
