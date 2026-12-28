"""Importa a base aberta do CNPJ a partir dos ZIPs baixados do site da Receita Federal.

Exemplo (Windows):
    python manage.py importar_cnpj C:\\cnpj\\2026-11 --uf SP,MG,RJ --cnae 62,63,8211
"""

import logging
import re
import shutil
import sys
import urllib.request
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from leads.receita import Filtro, importar

PADRAO_NOMES = re.compile(r'href="((?:Cnaes|Municipios|Qualificacoes|Simples|Empresas\d|Estabelecimentos\d|Socios\d)\.zip)"', re.I)


class Command(BaseCommand):
    help = "Importa os dados abertos do CNPJ (Receita Federal) para a busca de leads."

    def add_arguments(self, parser):
        parser.add_argument("pasta", help="Pasta com os arquivos .zip da Receita (um mês)")
        parser.add_argument("--uf", default="", help="UFs separadas por vírgula (ex.: SP,MG). Vazio = todas.")
        parser.add_argument("--cnae", default="", help="Códigos ou começo de códigos CNAE (ex.: 62,6190601).")
        parser.add_argument("--secundario", action="store_true", help="Também pelo CNAE secundário.")
        parser.add_argument("--todas-situacoes", action="store_true", help="Inclui baixadas, inaptas e suspensas.")
        parser.add_argument("--competencia", default="", help="Mês dos dados, AAAA-MM (padrão: o nome da pasta).")
        parser.add_argument("--baixar", default="", help="Endereço da pasta do mês no site da Receita: baixa antes.")

    def handle(self, *args, **o):
        logging.getLogger("leads").setLevel(logging.INFO)
        if not logging.getLogger("leads").handlers:
            logging.getLogger("leads").addHandler(logging.StreamHandler(sys.stdout))
        pasta = Path(o["pasta"])
        if o["baixar"]:
            self.baixar(o["baixar"], pasta)
        ufs = {u.strip().upper() for u in o["uf"].split(",") if u.strip()}
        if any(not re.fullmatch(r"[A-Z]{2}", u) for u in ufs):
            raise CommandError("UF inválida. Use siglas como SP,MG.")
        cnaes = [re.sub(r"\D", "", c) for c in o["cnae"].split(",") if re.sub(r"\D", "", c)]
        if not ufs and not cnaes:
            self.stdout.write(self.style.WARNING(
                "Sem --uf nem --cnae: a base do Brasil inteiro tem dezenas de milhões de empresas ativas e ocupa "
                "dezenas de GB. Prefira filtrar."))
        competencia = o["competencia"] or (pasta.name if re.fullmatch(r"\d{4}-\d{2}", pasta.name) else None)
        filtro = Filtro(ufs=ufs, cnaes=cnaes, secundario=o["secundario"], so_ativas=not o["todas_situacoes"])
        try:
            imp = importar(pasta, filtro, competencia)
        except FileNotFoundError as e:
            raise CommandError(str(e)) from e
        self.stdout.write(self.style.SUCCESS(f"Importação {imp.competencia} concluída: {imp.contagens}"))

    def baixar(self, url: str, pasta: Path):
        if not url.startswith("https://"):
            raise CommandError("Use o endereço https:// da pasta do mês.")
        url = url.rstrip("/") + "/"
        pasta.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 (endereço https informado pelo administrador)
            nomes = sorted(set(PADRAO_NOMES.findall(r.read().decode("utf-8", "replace"))))
        if not nomes:
            raise CommandError("Não encontrei os arquivos .zip nesse endereço. Confira a pasta do mês no site da Receita.")
        for nome in nomes:
            destino = pasta / nome
            if destino.exists():
                self.stdout.write(f"já baixado: {nome}")
                continue
            self.stdout.write(f"baixando {nome}...")
            parcial = destino.with_suffix(".parcial")
            with urllib.request.urlopen(url + nome, timeout=120) as r, open(parcial, "wb") as f:  # noqa: S310
                shutil.copyfileobj(r, f, 1024 * 1024)
            parcial.rename(destino)
