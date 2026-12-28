"""Carrega o playbook comercial de partida (seed/playbook.py) nas empresas.

Só acrescenta itens que ainda não existem (pelo tipo e título); nunca altera os já editados.

    python manage.py semear_playbook            # todas as empresas com material de partida
    python manage.py semear_playbook caddi      # só uma
"""

from django.core.management.base import BaseCommand, CommandError

from assistente import servicos
from nucleo.models import Empresa
from seed.playbook import PLAYBOOK


class Command(BaseCommand):
    help = "Acrescenta o playbook comercial de partida às empresas (sem alterar o que já existe)."

    def add_arguments(self, parser):
        parser.add_argument("empresas", nargs="*", help="Slugs das empresas (padrão: todas com material de partida)")

    def handle(self, *args, **opts):
        slugs = opts["empresas"] or list(PLAYBOOK)
        for slug in slugs:
            empresa = Empresa.objects.filter(slug=slug).first()
            if empresa is None:
                raise CommandError(f"Empresa '{slug}' não encontrada.")
            n = servicos.carregar_partida(empresa)
            self.stdout.write(f"{slug}: {n} material(is) incluído(s)")
