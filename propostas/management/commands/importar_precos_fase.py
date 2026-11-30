"""Importa a tabela de preços do Ecossistema Contábil Fase de uma planilha .xlsx.

    python manage.py importar_precos_fase caminho/para/TABELA_DE_PRECO.xlsx

Regrava seed/precos/fase-ecossistema.json com os preços por faixa de CNPJ de
cada fase e as curvas de desconto. Reimporte sempre que mudar valores ou
cadastrar uma fase nova (basta uma nova aba "Planos Fase Y" na planilha).
"""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from propostas.regras.importar_precos import ler_planilha


class Command(BaseCommand):
    help = "Importa os preços do Ecossistema de uma planilha .xlsx para seed/precos/fase-ecossistema.json."

    def add_arguments(self, parser):
        parser.add_argument("planilha", help="Caminho do arquivo .xlsx")
        parser.add_argument("--saida", default=None, help="Arquivo de destino (padrão: seed/precos/fase-ecossistema.json)")

    def handle(self, *args, **opts):
        origem = Path(opts["planilha"]).expanduser()
        if not origem.is_file():
            raise CommandError(f"Planilha não encontrada: {origem}")

        base = Path(settings.BASE_DIR)
        destino = Path(opts["saida"]) if opts["saida"] else base / "seed" / "precos" / "fase-ecossistema.json"

        try:
            novo = ler_planilha(str(origem))
        except RuntimeError as e:
            raise CommandError(str(e))

        if not novo["fases"]:
            raise CommandError("Nenhuma aba 'Planos Fase X' encontrada na planilha.")

        antigo = {}
        if destino.is_file():
            antigo = json.loads(destino.read_text(encoding="utf-8")).get("fases", {})

        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(novo, ensure_ascii=False, indent=2), encoding="utf-8")

        fases = novo["fases"]
        novas = [f for f in fases if f not in antigo]
        self.stdout.write(self.style.SUCCESS(f"Importado: {len(fases)} fases ({', '.join(sorted(fases))}) -> {destino}"))
        for f, info in sorted(fases.items()):
            self.stdout.write(f"  Fase {f} ({info['nome']}): {len(info['tabela'])} faixas · dimensão {info['dimensao']}")
        if novas:
            self.stdout.write(self.style.WARNING(
                f"Fase(s) nova(s): {', '.join(novas)}. Para a página da fase aparecer, adicione o conteúdo "
                f"(textos/cor/ícone) em seed/precos/fase-ecossistema-conteudo.json."))
        self.stdout.write("Reinicie o servidor para aplicar os novos preços (o catálogo fica em cache).")
