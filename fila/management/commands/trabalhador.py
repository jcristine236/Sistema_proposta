"""Roda a fila de tarefas. Em produção, como serviço do Windows (NSSM), ao lado do servidor web:

    python manage.py trabalhador            # fica rodando
    python manage.py trabalhador --uma-vez  # uma passada e sai (testes, agendador do Windows)
"""

import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from fila.trabalhador import ciclo


class Command(BaseCommand):
    help = "Executa as tarefas em segundo plano (e-mails, cadências, agendamentos)."

    def add_arguments(self, parser):
        parser.add_argument("--uma-vez", action="store_true", help="Faz uma passada e sai.")
        parser.add_argument("--intervalo", type=float, default=2.0, help="Segundos entre passadas sem trabalho.")

    def handle(self, *args, uma_vez=False, intervalo=2.0, **opts):
        import fila.trabalhador  # noqa: F401  (registra a limpeza periódica)

        if uma_vez:
            n = ciclo()
            self.stdout.write(f"{n} trabalho(s) executado(s).")
            return
        parar = {"sim": False}

        def sinal(*_):
            parar["sim"] = True

        signal.signal(signal.SIGINT, sinal)
        signal.signal(signal.SIGTERM, sinal)
        self.stdout.write("Trabalhador iniciado. Ctrl+C para parar.")
        while not parar["sim"]:
            close_old_connections()
            try:
                n = ciclo()
            except Exception as e:  # noqa: BLE001 — banco fora do ar etc.: espera e tenta de novo
                self.stderr.write(f"Erro no ciclo: {e}")
                n = 0
                time.sleep(10)
            if not n:
                time.sleep(intervalo)
        self.stdout.write("Trabalhador parado.")
