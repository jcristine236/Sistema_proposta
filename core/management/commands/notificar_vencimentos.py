"""Envia o e-mail diário de vencimentos (agendado pelo notificar.bat).

    python manage.py notificar_vencimentos            envia os avisos de hoje
    python manage.py notificar_vencimentos --simular  não envia; salva a prévia em data/emails/previa.html
    python manage.py notificar_vencimentos --teste    envia um e-mail simples para validar o SMTP
    python manage.py notificar_vencimentos --data AAAA-MM-DD
"""
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core import avisos
from core.models import EnvioAviso


class Command(BaseCommand):
    help = "Envia os avisos de vencimento do dia."

    def add_arguments(self, parser):
        parser.add_argument("--simular", action="store_true")
        parser.add_argument("--teste", action="store_true")
        parser.add_argument("--data")

    def handle(self, *args, simular, teste, data, **kw):
        if teste:
            envio = avisos.enviar_teste()
        elif simular:
            itens, assunto, html = avisos.previa(date.fromisoformat(data) if data else None)
            if not itens:
                self.stdout.write("Nenhum aviso pendente.")
                return
            arq = Path(settings.BASE_DIR) / "data" / "emails" / "previa.html"
            arq.parent.mkdir(parents=True, exist_ok=True)
            arq.write_text(html, encoding="utf-8")
            self.stdout.write(f"{assunto}\n(simulação — nada enviado; prévia salva em {arq})")
            return
        else:
            envio = avisos.executar(date.fromisoformat(data) if data else None)
        if envio.status == EnvioAviso.Status.FALHA:
            raise CommandError(f"Falha no envio: {envio.erro}")
        if envio.status == EnvioAviso.Status.NADA:
            self.stdout.write("Nenhum aviso pendente hoje.")
        else:
            self.stdout.write(self.style.SUCCESS(f"Enviado para {envio.destinatarios}: {envio.assunto or 'teste'}"))
