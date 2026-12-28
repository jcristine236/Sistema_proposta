"""Atualiza as consultas automáticas (domínios, certificados SSL) de todos os vencimentos ativos.

Roda todo dia pelo notificar.bat, ANTES do e-mail: se um domínio foi renovado, a baixa é registrada
sozinha e ele não entra mais nos avisos.

    python manage.py consultar_vencimentos
"""
import time

from django.core.management.base import BaseCommand

from licencas import consultas
from licencas.models import Licenca


class Command(BaseCommand):
    help = "Consulta domínios/certificados e registra as renovações detectadas."

    def add_arguments(self, parser):
        parser.add_argument("--intervalo", type=float, default=3.0, help="segundos entre consultas (o Registro.br limita o ritmo)")

    def handle(self, *args, intervalo, **kw):
        qs = Licenca.objects.filter(ativo=True).exclude(consulta_tipo="").exclude(consulta_alvo="").select_related("cliente")
        ok = renov = erro = 0
        for i, lic in enumerate(qs):
            if i:
                time.sleep(intervalo)
            antes = lic.vencimento
            res = consultas.aplicar(lic)
            if res is None:
                erro += 1
                self.stdout.write(f"ERRO  {lic.cliente} · {lic.consulta_alvo}: {lic.consulta_detalhe.get('erro')}")
                continue
            ok += 1
            if lic.vencimento != antes:
                renov += 1
                self.stdout.write(f"RENOVADO  {lic.cliente} · {lic.consulta_alvo}: {antes} → {lic.vencimento}")
            elif lic.consulta_diverge:
                self.stdout.write(f"DIFERENTE {lic.cliente} · {lic.consulta_alvo}: cadastrado {lic.vencimento}, encontrado {res.vencimento}")
        self.stdout.write(self.style.SUCCESS(f"{ok} consultado(s), {renov} renovação(ões) detectada(s), {erro} erro(s)."))
