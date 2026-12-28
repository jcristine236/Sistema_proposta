# Liga a Busca de leads nas empresas existentes, para quem já cria negócios ou configura a empresa.
from django.db import migrations


def aplicar(apps, schema_editor):
    Empresa = apps.get_model("nucleo", "Empresa")
    Usuario = apps.get_model("nucleo", "Usuario")
    for e in Empresa.objects.all():
        modulos = list(e.modulos or [])
        if "leads" not in modulos:
            e.modulos = modulos + ["leads"]
            e.save(update_fields=["modulos"])
    for u in Usuario.objects.filter(super_admin=False):
        p = dict(u.permissoes or {})
        mods = dict(p.get("modulos") or {})
        if (mods.get("empresa") or {}).get("editar") or (mods.get("negocios") or {}).get("criar"):
            mods.setdefault("leads", {"ver": True, "criar": True})
            p["modulos"] = mods
            u.permissoes = p
            u.save(update_fields=["permissoes"])


class Migration(migrations.Migration):
    dependencies = [
        ("leads", "0001_initial"),
        ("nucleo", "0005_usuario_favoritos"),
    ]

    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
