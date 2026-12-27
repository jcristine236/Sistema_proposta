from django.core.management.base import BaseCommand

from integracoes.cofre import recifrar


class Command(BaseCommand):
    help = "Recifra todas as credenciais com a primeira chave de CHAVE_COFRE (depois de trocar a chave)."

    def handle(self, *args, **opts):
        self.stdout.write(f"{recifrar()} credencial(is) recifrada(s).")
