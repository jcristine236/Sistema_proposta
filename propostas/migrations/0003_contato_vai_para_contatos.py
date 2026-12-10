# O model Contato passou para o app contatos (mesma tabela).
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("propostas", "0002_modelo_contrato"),
        ("contatos", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AlterField(
                    model_name="proposta",
                    name="contato",
                    field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                            related_name="propostas", to="contatos.contato"),
                ),
                migrations.DeleteModel(name="Contato"),
            ],
            database_operations=[],
        ),
    ]
