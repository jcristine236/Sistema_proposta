# Liga o Comercial nas empresas existentes e dá aos usuários atuais permissões equivalentes
# às que já têm em Propostas (negócios = propostas; agenda para quem cria propostas).
from django.db import migrations


def aplicar(apps, schema_editor):
    Empresa = apps.get_model("nucleo", "Empresa")
    Usuario = apps.get_model("nucleo", "Usuario")
    for e in Empresa.objects.all():
        modulos = list(e.modulos or [])
        if "comercial" not in modulos:
            e.modulos = modulos + ["comercial"]
            e.save(update_fields=["modulos"])
    for u in Usuario.objects.filter(super_admin=False):
        p = dict(u.permissoes or {})
        mods = dict(p.get("modulos") or {})
        prop = {a: v for a, v in (mods.get("propostas") or {}).items() if v}
        if not prop:
            continue
        mods.setdefault("negocios", dict(prop))
        mods.setdefault("funis", {"ver": True, **({"editar": True} if prop.get("excluir") else {})})
        mods.setdefault("agenda", {"ver": True, "criar": True, "editar": True, "excluir": True}
                        if prop.get("criar") else {"ver": True})
        p["modulos"] = mods
        if p.get("propostasDeTodos"):
            p["escopo"] = {**(p.get("escopo") or {}), "negocios": "todos", "agenda": "todos"}
        u.permissoes = p
        u.save(update_fields=["permissoes"])


class Migration(migrations.Migration):
    dependencies = [
        ("comercial", "0001_initial"),
        ("nucleo", "0004_equipes"),
    ]

    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
