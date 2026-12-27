# Liga o Marketing nas empresas existentes. Quem já configura a empresa ganha tudo do Marketing;
# quem cria negócios ganha cadências (criar/editar) e vê os modelos de e-mail.
from django.db import migrations


def aplicar(apps, schema_editor):
    Empresa = apps.get_model("nucleo", "Empresa")
    Usuario = apps.get_model("nucleo", "Usuario")
    for e in Empresa.objects.all():
        modulos = list(e.modulos or [])
        if "marketing" not in modulos:
            e.modulos = modulos + ["marketing"]
            e.save(update_fields=["modulos"])
    tudo = {"ver": True, "criar": True, "editar": True, "excluir": True}
    for u in Usuario.objects.filter(super_admin=False):
        p = dict(u.permissoes or {})
        mods = dict(p.get("modulos") or {})
        if (mods.get("empresa") or {}).get("editar"):
            mods.setdefault("emails", dict(tudo))
            mods.setdefault("cadencias", dict(tudo))
            mods.setdefault("envio_email", {"ver": True, "editar": True})
        elif (mods.get("negocios") or {}).get("criar"):
            mods.setdefault("emails", {"ver": True})
            mods.setdefault("cadencias", {"ver": True, "criar": True, "editar": True})
        else:
            continue
        p["modulos"] = mods
        escopo_negocios = (p.get("escopo") or {}).get("negocios")
        if escopo_negocios:
            p["escopo"] = {**(p.get("escopo") or {}), "cadencias": escopo_negocios}
        u.permissoes = p
        u.save(update_fields=["permissoes"])


class Migration(migrations.Migration):
    dependencies = [
        ("marketing", "0001_initial"),
        ("nucleo", "0005_usuario_favoritos"),
    ]

    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
