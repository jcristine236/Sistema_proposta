"""Envia o e-mail diário de licenças perto do vencimento / vencidas.

Agende 1x por dia (Agendador de Tarefas do Windows):
    python manage.py notificar_vencimentos

    --simular            não envia; mostra o resumo e salva o HTML em data/emails/
    --data AAAA-MM-DD    data de referência (testes)
    --teste              envia um e-mail simples para validar o SMTP
"""
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from licencas import servicos


class Command(BaseCommand):
    help = "Envia os avisos de vencimento de licenças do dia."

    def add_arguments(self, parser):
        parser.add_argument("--simular", action="store_true")
        parser.add_argument("--teste", action="store_true")
        parser.add_argument("--data")

    def handle(self, *args, simular, teste, data, **kw):
        try:
            if teste:
                servicos.enviar("[Licenças] Teste de configuração",
                                "Se você recebeu este e-mail, o SMTP do sistema de licenças está funcionando.")
                self.stdout.write(self.style.SUCCESS(
                    f"E-mail de teste enviado para {', '.join(settings.LICENCAS_NOTIFICAR_PARA)}."))
                return
            ref = date.fromisoformat(data) if data else None
            n, assunto, html = servicos.executar_avisos(ref, simular=simular)
        except Exception as e:  # noqa: BLE001
            raise CommandError(f"Falha no envio: {e}") from e
        if not n:
            self.stdout.write("Nenhum aviso pendente hoje.")
            return
        if simular:
            pasta = Path(settings.BASE_DIR) / "data" / "emails"
            pasta.mkdir(parents=True, exist_ok=True)
            arq = pasta / "simulado.html"
            arq.write_text(html, encoding="utf-8")
            self.stdout.write(f"{assunto}\n(simulação — nada enviado; e-mail salvo em {arq})")
        else:
            self.stdout.write(self.style.SUCCESS(f"Enviado: {assunto}"))
