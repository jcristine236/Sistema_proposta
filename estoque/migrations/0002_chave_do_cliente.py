"""Licenças passam a pertencer a um cliente (a CADDI também é cliente).

- Dispositivo e Produto passam a apontar para cadastros.Cliente/Categoria (mesmas tabelas: só estado).
- Chave ganha 'cliente' (dono). Dados existentes: se a chave está ativa em um dispositivo, o dono passa a
  ser o cliente desse dispositivo; senão, o cliente "CADDI" (criado se não existir).
- Novo: Transferência (mudança de dono) e opção 'avisar'.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import core.datas


def definir_donos(apps, schema_editor):
    Chave = apps.get_model("estoque", "Chave")
    Ativacao = apps.get_model("estoque", "Ativacao")
    Cliente = apps.get_model("cadastros", "Cliente")
    if not Chave.objects.exists():
        return
    caddi = Cliente.objects.filter(nome__iexact="CADDI").first() or Cliente.objects.create(nome="CADDI")
    for c in Chave.objects.all():
        ativa = (Ativacao.objects.filter(chave=c, desativada_em__isnull=True).select_related("dispositivo")
                 .order_by("ativada_em").first())
        c.cliente_id = ativa.dispositivo.cliente_id if ativa else caddi.pk
        c.save(update_fields=["cliente"])


class Migration(migrations.Migration):
    dependencies = [
        ("cadastros", "0001_initial"),
        ("estoque", "0001_inicial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AlterField(
                    model_name="dispositivo", name="cliente",
                    field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="dispositivos", to="cadastros.cliente"),
                ),
                migrations.AlterField(
                    model_name="produto", name="tipo",
                    field=models.ForeignKey(help_text="Usada para ícone, cor e agrupamento", on_delete=django.db.models.deletion.PROTECT,
                                            related_name="produtos", to="cadastros.categoria", verbose_name="categoria"),
                ),
                migrations.AlterField(
                    model_name="ativacao", name="ativada_em",
                    field=models.DateField(default=core.datas.hoje, verbose_name="ativada em"),
                ),
            ],
            database_operations=[],
        ),
        migrations.AddField(
            model_name="chave", name="cliente",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="chaves", to="cadastros.cliente"),
        ),
        migrations.RunPython(definir_donos, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="chave", name="cliente",
            field=models.ForeignKey(help_text="Quem é dono da licença. Licenças compradas para estoque ficam no cliente CADDI.",
                                    on_delete=django.db.models.deletion.PROTECT, related_name="chaves", to="cadastros.cliente",
                                    verbose_name="cliente (dono)"),
        ),
        migrations.AddField(
            model_name="chave", name="avisar",
            field=models.BooleanField(default=True, help_text="Só vale para assinaturas. Desmarque se renova sozinha.",
                                      verbose_name="enviar avisos de vencimento"),
        ),
        migrations.AlterModelOptions(
            name="chave",
            options={"ordering": ["produto__nome", "-data_compra", "id"], "verbose_name": "licença", "verbose_name_plural": "licenças"},
        ),
        migrations.CreateModel(
            name="Transferencia",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("data", models.DateField(default=core.datas.hoje)),
                ("observacao", models.CharField(blank=True, max_length=255, verbose_name="observação")),
                ("registrado_em", models.DateTimeField(auto_now_add=True)),
                ("chave", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="transferencias", to="estoque.chave")),
                ("de", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="cadastros.cliente", verbose_name="de")),
                ("para", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="cadastros.cliente", verbose_name="para")),
                ("registrado_por", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-data", "-id"], "verbose_name": "transferência"},
        ),
    ]
