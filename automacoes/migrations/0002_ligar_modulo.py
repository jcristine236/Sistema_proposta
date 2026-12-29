from django.db import migrations


def ligar(apps, schema_editor):
    Empresa = apps.get_model("nucleo", "Empresa")
    for e in Empresa.objects.all():
        modulos = list(e.modulos or [])
        if "automacoes" not in modulos:
            e.modulos = modulos + ["automacoes"]
            e.save(update_fields=["modulos"])


class Migration(migrations.Migration):
    dependencies = [("automacoes", "0001_initial"), ("nucleo", "0006_grupos")]
    operations = [migrations.RunPython(ligar, migrations.RunPython.noop)]
