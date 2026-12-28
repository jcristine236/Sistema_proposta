# Liga Conversas nas empresas existentes e dá a permissão a quem já trabalha com contatos.
from django.db import migrations


def aplicar(apps, schema_editor):
    Empresa = apps.get_model("nucleo", "Empresa")
    Usuario = apps.get_model("nucleo", "Usuario")
    for e in Empresa.objects.all():
        modulos = list(e.modulos or [])
        if "conversas" not in modulos:
            e.modulos = modulos + ["conversas"]
            e.save(update_fields=["modulos"])
    for u in Usuario.objects.filter(super_admin=False):
        p = dict(u.permissoes or {})
        mods = dict(p.get("modulos") or {})
        if "conversas" in mods:
            continue
        admin = bool((mods.get("empresa") or {}).get("editar"))
        if admin:
            mods["conversas"] = {"ver": True, "responder": True, "gerenciar": True}
            p.setdefault("escopo", {})["conversas"] = "todos"
        elif (mods.get("negocios") or {}).get("criar") or (mods.get("cadencias") or {}).get("criar"):
            mods["conversas"] = {"ver": True, "responder": True}
        else:
            continue
        p["modulos"] = mods
        u.permissoes = p
        u.save(update_fields=["permissoes"])


class Migration(migrations.Migration):
    dependencies = [
        ("conversas", "0001_initial"),
        ("nucleo", "0005_usuario_favoritos"),
    ]

    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
