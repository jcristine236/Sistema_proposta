# Liga o Assistente de IA nas empresas existentes e dá a permissão a quem já responde conversas.
from django.db import migrations


def aplicar(apps, schema_editor):
    Empresa = apps.get_model("nucleo", "Empresa")
    Usuario = apps.get_model("nucleo", "Usuario")
    for e in Empresa.objects.all():
        modulos = list(e.modulos or [])
        if "assistente" not in modulos:
            e.modulos = modulos + ["assistente"]
            e.save(update_fields=["modulos"])
    for u in Usuario.objects.filter(super_admin=False):
        p = dict(u.permissoes or {})
        mods = dict(p.get("modulos") or {})
        if "assistente" in mods:
            continue
        conv = mods.get("conversas") or {}
        if conv.get("gerenciar"):
            mods["assistente"] = {"ver": True, "usar": True, "configurar": True}
        elif conv.get("responder"):
            mods["assistente"] = {"ver": True, "usar": True}
        elif conv.get("ver"):
            mods["assistente"] = {"ver": True}
        else:
            continue
        p["modulos"] = mods
        u.permissoes = p
        u.save(update_fields=["permissoes"])


class Migration(migrations.Migration):
    dependencies = [
        ("assistente", "0001_initial"),
        ("conversas", "0002_liga_conversas"),
    ]

    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
