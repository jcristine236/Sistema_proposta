# Dá a permissão de posts nas redes a quem já cria campanhas de e-mail.
from django.db import migrations


def aplicar(apps, schema_editor):
    Usuario = apps.get_model("nucleo", "Usuario")
    for u in Usuario.objects.filter(super_admin=False):
        p = dict(u.permissoes or {})
        mods = dict(p.get("modulos") or {})
        if "redes" in mods:
            continue
        emails = mods.get("emails") or {}
        if emails.get("criar"):
            mods["redes"] = {k: True for k in ("ver", "criar", "editar", "excluir")}
        elif emails.get("ver"):
            mods["redes"] = {"ver": True}
        else:
            continue
        p["modulos"] = mods
        u.permissoes = p
        u.save(update_fields=["permissoes"])


class Migration(migrations.Migration):
    dependencies = [("marketing", "0007_posts_redes"), ("nucleo", "0005_usuario_favoritos")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
