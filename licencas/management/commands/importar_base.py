"""Importa a base inicial exportada do ClickUp (data/licencas.json).

    python manage.py importar_base
"""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from cadastros.models import Categoria, Cliente
from licencas.models import Licenca

# categoria do export -> nome do tipo de licença
MAPA_TIPOS = {
    "Office / M365": "Microsoft 365 / Office",
    "E-mail": "E-mail",
    "Antivírus": "Antivírus",
    "Domínio": "Domínio",
    "Hospedagem": "Hospedagem",
    "Backup": "Backup",
    "Outros": "Outros",
}


class Command(BaseCommand):
    help = "Importa a base inicial de vencimentos (data/licencas.json, exportada do ClickUp)."

    def add_arguments(self, parser):
        parser.add_argument("--arquivo", default=str(Path(settings.BASE_DIR) / "data" / "licencas.json"))
        parser.add_argument("--forcar", action="store_true", help="Importa mesmo se já houver licenças")

    @transaction.atomic
    def handle(self, *args, arquivo, forcar, **kw):
        if Licenca.objects.exists() and not forcar:
            raise CommandError("Já existem vencimentos no banco. Use --forcar para importar mesmo assim.")
        regs = json.loads(Path(arquivo).read_text(encoding="utf-8"))
        tipos = {t.nome: t for t in Categoria.objects.all()}
        n = 0
        for r in regs:
            cliente, _ = Cliente.objects.get_or_create(nome=r["cliente"].strip())
            nome_tipo = MAPA_TIPOS.get(r["categoria"], "Outros")
            tipo = tipos.get(nome_tipo) or Categoria.objects.get_or_create(nome=nome_tipo)[0]
            obs = r.get("observacoes") or ""
            o = obs.lower()
            periodicidade = "mensal" if "mensal" in o else ("anual" if "anual" in o else "")
            Licenca.objects.create(
                cliente=cliente, tipo=tipo, produto=r["produto"].strip(), vencimento=r.get("vencimento"),
                numero_serie=r.get("numero_serie") or "", quantidade=r.get("quantidade"),
                periodicidade=periodicidade,
                renovacao_automatica=any(x in o for x in ("automática", "automatica", "cartão")),
                observacoes=obs, origem_clickup_id=r.get("id", ""),
            )
            n += 1
        self.stdout.write(self.style.SUCCESS(
            f"{n} vencimentos importados para {Cliente.objects.count()} clientes."))
