"""Cliente e Categoria passam do app 'licencas' para 'cadastros'.

Só o REGISTRO do Django muda: as tabelas (licencas_cliente e licencas_tipolicenca) e os dados ficam
exatamente onde estão. Por isso as operações abaixo são apenas de estado (database_operations vazio).
"""
import django.db.models.deletion
from django.db import migrations, models

PERIODICIDADES = [("mensal", "Mensal"), ("trimestral", "Trimestral"), ("semestral", "Semestral"), ("anual", "Anual"),
                  ("bienal", "Bienal (2 anos)"), ("trienal", "Trienal (3 anos)"), ("vitalicia", "Vitalícia / perpétua")]


class Migration(migrations.Migration):
    initial = True

    dependencies = [("licencas", "0002_tipos_padrao")]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="Cliente",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("nome", models.CharField(max_length=150, unique=True)),
                        ("codigo", models.CharField(blank=True, help_text="Código interno (ex.: 1813)", max_length=20, verbose_name="código")),
                        ("documento", models.CharField(blank=True, max_length=20, verbose_name="CNPJ / CPF")),
                        ("contato", models.CharField(blank=True, max_length=120, verbose_name="contato principal")),
                        ("email", models.EmailField(blank=True, max_length=254, verbose_name="e-mail")),
                        ("telefone", models.CharField(blank=True, max_length=30)),
                        ("observacoes", models.TextField(blank=True, verbose_name="observações")),
                        ("ativo", models.BooleanField(default=True)),
                        ("criado_em", models.DateTimeField(auto_now_add=True)),
                    ],
                    options={"db_table": "licencas_cliente", "ordering": ["nome"]},
                ),
                migrations.CreateModel(
                    name="Categoria",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("nome", models.CharField(max_length=80, unique=True)),
                        ("descricao", models.CharField(blank=True, max_length=200, verbose_name="descrição")),
                        ("icone", models.CharField(default="bi-box", help_text="Nome do ícone Bootstrap Icons, ex.: bi-shield-check", max_length=40, verbose_name="ícone")),
                        ("cor", models.CharField(default="#257de0", help_text="Cor em hexadecimal, ex.: #257de0", max_length=7)),
                        ("periodicidade_padrao", models.CharField(choices=PERIODICIDADES, default="anual", max_length=12, verbose_name="periodicidade padrão")),
                        ("ordem", models.PositiveSmallIntegerField(default=0)),
                        ("ativo", models.BooleanField(default=True)),
                    ],
                    options={"db_table": "licencas_tipolicenca", "ordering": ["ordem", "nome"], "verbose_name": "categoria"},
                ),
            ],
            database_operations=[],
        ),
        migrations.CreateModel(
            name="Contato",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nome", models.CharField(max_length=120)),
                ("cargo", models.CharField(blank=True, max_length=80, verbose_name="cargo / área")),
                ("email", models.EmailField(blank=True, max_length=254, verbose_name="e-mail")),
                ("telefone", models.CharField(blank=True, max_length=30)),
                ("principal", models.BooleanField(default=False, verbose_name="contato principal")),
                ("observacoes", models.CharField(blank=True, max_length=255, verbose_name="observações")),
                ("cliente", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="contatos", to="cadastros.cliente")),
            ],
            options={"ordering": ["-principal", "nome"]},
        ),
    ]
