"""Planos de IA de partida (o superadministrador ajusta em Configurações → Planos da IA)."""

from decimal import Decimal

from django.db import migrations

PLANOS = [
    ("Essencial", 100, "intermediario", "0", 100, "149", 1),
    ("Profissional", 500, "padrao", "497", 100, "149", 2),
    ("Empresa", 2000, "padrao", "1997", 500, "597", 3),
]


def criar(apps, schema_editor):
    PlanoIA = apps.get_model("assistente", "PlanoIA")
    if PlanoIA.objects.exists():
        return
    for nome, cota, modelo, preco, pacote, pacote_preco, ordem in PLANOS:
        PlanoIA.objects.create(nome=nome, sugestoes_mes=cota, modelo=modelo, preco_mensal=Decimal(preco),
                               pacote_sugestoes=pacote, pacote_preco=Decimal(pacote_preco), ordem=ordem)


class Migration(migrations.Migration):
    dependencies = [("assistente", "0005_planos")]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
