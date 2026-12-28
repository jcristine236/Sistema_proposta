"""Configura a consulta automática nos domínios já cadastrados que têm o endereço anotado
(nas observações, no nº de série ou no nome do item). Ex.: "Domínio smacedo.cnt.br"."""
import re

from django.db import migrations

DOMINIO = re.compile(r"\b((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,})\b", re.I)
IGNORAR = {"registro.br", "hostgator.com.br", "uol.com.br", "gmail.com", "outlook.com", "hotmail.com"}


def extrair(*textos):
    for t in textos:
        for m in DOMINIO.findall(t or ""):
            d = m.lower().strip(".")
            if d.startswith("www."):
                d = d[4:]
            if d not in IGNORAR and "@" not in d:
                return d
    return ""


def configurar(apps, schema_editor):
    Licenca = apps.get_model("licencas", "Licenca")
    qs = Licenca.objects.filter(consulta_tipo="").select_related("tipo")
    for l in qs:
        eh_dominio = (l.tipo.nome.lower().startswith("dom") or "registro.br" in l.produto.lower())
        if not eh_dominio:
            continue
        d = extrair(l.numero_serie, l.observacoes, l.produto)
        if d:
            l.consulta_tipo, l.consulta_alvo = "dominio", d
            l.save(update_fields=["consulta_tipo", "consulta_alvo"])


class Migration(migrations.Migration):
    dependencies = [("licencas", "0004_consulta_automatica"), ("cadastros", "0001_initial")]
    operations = [migrations.RunPython(configurar, migrations.RunPython.noop)]
