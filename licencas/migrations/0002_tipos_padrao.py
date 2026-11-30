from django.db import migrations

# Cores na ordem fixa da paleta categórica validada (identidade de cada tipo)
TIPOS = [
    ("Microsoft 365 / Office", "Office, Microsoft 365, Apps for Business", "bi-microsoft", "#257de0", "anual"),
    ("E-mail", "Exchange, contas de e-mail", "bi-envelope-at", "#f47230", "anual"),
    ("Antivírus", "ESET e outros antivírus", "bi-shield-check", "#00b894", "anual"),
    ("Domínio", "Registro.br e outros registros de domínio", "bi-globe2", "#f2a600", "anual"),
    ("Hospedagem", "Hospedagem de site (Hostgator, UOL, Terra…)", "bi-hdd-network", "#ee7fac", "anual"),
    ("Backup", "Backup de e-mail, OneDrive, nuvem", "bi-cloud-arrow-up", "#008a17", "anual"),
    ("Certificado digital", "e-CNPJ, e-CPF, SSL", "bi-patch-check", "#6a4ce2", "anual"),
    ("Outros", "Demais licenças e assinaturas", "bi-box-seam", "#ec4647", "anual"),
]


def criar(apps, schema_editor):
    Tipo = apps.get_model("licencas", "TipoLicenca")
    for i, (nome, desc, icone, cor, per) in enumerate(TIPOS):
        Tipo.objects.get_or_create(nome=nome, defaults=dict(descricao=desc, icone=icone, cor=cor,
                                                             periodicidade_padrao=per, ordem=i))


class Migration(migrations.Migration):
    dependencies = [("licencas", "0001_inicial")]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
