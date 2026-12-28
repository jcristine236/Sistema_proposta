"""Vencimentos passam a usar cadastros.Cliente e cadastros.Categoria (mesmas tabelas: só estado),
e ganham: opção 'avisar', tipo de registro no histórico (renovação/correção) e proteção do histórico."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cadastros", "0001_initial"),
        ("estoque", "0002_chave_do_cliente"),
        ("licencas", "0002_tipos_padrao"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AlterField(
                    model_name="licenca", name="cliente",
                    field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="licencas", to="cadastros.cliente"),
                ),
                migrations.AlterField(
                    model_name="licenca", name="tipo",
                    field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="licencas", to="cadastros.categoria",
                                            verbose_name="categoria"),
                ),
                migrations.AlterField(
                    model_name="renovacao", name="licenca",
                    field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="renovacoes", to="licencas.licenca"),
                ),
                migrations.DeleteModel(name="Cliente"),
                migrations.DeleteModel(name="TipoLicenca"),
            ],
            database_operations=[],
        ),
        migrations.AlterModelOptions(
            name="licenca",
            options={"ordering": ["vencimento", "cliente__nome"], "verbose_name": "vencimento", "verbose_name_plural": "vencimentos"},
        ),
        migrations.AddField(
            model_name="licenca", name="avisar",
            field=models.BooleanField(default=True, help_text="Desmarque para itens que renovam sozinhos e não precisam de ação",
                                      verbose_name="enviar avisos por e-mail"),
        ),
        migrations.AlterField(
            model_name="licenca", name="ativo",
            field=models.BooleanField(default=True, help_text="Desmarque para parar de controlar (cancelado)"),
        ),
        migrations.AlterField(
            model_name="licenca", name="numero_serie",
            field=models.CharField(blank=True, max_length=255, verbose_name="nº de série / chave / conta"),
        ),
        migrations.AlterField(
            model_name="licenca", name="produto",
            field=models.CharField(help_text="Ex.: Office Business Standard, domínio empresa.com.br, hospedagem", max_length=150,
                                   verbose_name="item / produto"),
        ),
        migrations.AddField(
            model_name="renovacao", name="tipo",
            field=models.CharField(choices=[("renovacao", "Renovação"), ("correcao", "Correção de data")], default="renovacao", max_length=10),
        ),
        migrations.AlterField(
            model_name="renovacao", name="vencimento_novo",
            field=models.DateField(blank=True, null=True),
        ),
    ]
