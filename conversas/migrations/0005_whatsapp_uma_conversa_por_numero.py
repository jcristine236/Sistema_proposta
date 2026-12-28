# Conversas de WhatsApp passam a ter uma chave por número (com e sem o 9) e a caixa "whatsapp".
from django.db import migrations


def chave(numero):
    d = "".join(ch for ch in (numero or "") if ch.isdigit())
    if d.startswith("55") and len(d) in (12, 13):
        return f"55{d[2:4]}{d[-8:]}"
    return d


def aplicar(apps, schema_editor):
    Conversa = apps.get_model("conversas", "Conversa")
    for c in Conversa.objects.filter(canal="whatsapp", caixa="whatsapp-web"):
        numero = c.chave
        k = chave(numero)
        if Conversa.objects.filter(empresa_id=c.empresa_id, canal="whatsapp", caixa="whatsapp", chave=k).exists():
            continue
        c.caixa, c.chave, c.email = "whatsapp", k, numero
        c.save(update_fields=["caixa", "chave", "email"])


class Migration(migrations.Migration):
    dependencies = [("conversas", "0004_whatsapp_evolution")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
