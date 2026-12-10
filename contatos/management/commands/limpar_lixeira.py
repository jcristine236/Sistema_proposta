from django.core.management.base import BaseCommand

from contatos.servicos import DIAS_LIXEIRA, esvaziar_lixeira


class Command(BaseCommand):
    help = f"Apaga de vez contatos que estão na lixeira há mais de {DIAS_LIXEIRA} dias (agendar 1x por dia)."

    def handle(self, *args, **opcoes):
        n = esvaziar_lixeira()
        self.stdout.write(f"{n} cadastro(s) apagado(s) da lixeira.")
