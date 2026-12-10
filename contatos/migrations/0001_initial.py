# Move o model Contato do app propostas para contatos sem mexer na tabela.
import django.db.models.deletion
from django.db import migrations, models

import nucleo.ids


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("nucleo", "0004_equipes"),
        ("propostas", "0002_modelo_contrato"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="Contato",
                    fields=[
                        ("id", models.CharField(default=nucleo.ids.novo_id, editable=False, max_length=32, primary_key=True, serialize=False)),
                        ("organizacao", models.CharField(max_length=200)),
                        ("razao_social", models.CharField(blank=True, max_length=200, null=True)),
                        ("cnpj", models.CharField(blank=True, max_length=20, null=True)),
                        ("responsavel", models.CharField(blank=True, max_length=120, null=True)),
                        ("email", models.CharField(blank=True, max_length=160, null=True)),
                        ("celular", models.CharField(blank=True, max_length=20, null=True)),
                        ("ativo", models.BooleanField(default=True)),
                        ("criado_em", models.DateTimeField(auto_now_add=True)),
                        ("empresa", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="contatos", to="nucleo.empresa")),
                    ],
                    options={
                        "db_table": "propostas_contato",
                        "indexes": [models.Index(fields=["empresa"], name="propostas_c_empresa_88c21f_idx")],
                    },
                ),
            ],
            database_operations=[],
        ),
    ]
