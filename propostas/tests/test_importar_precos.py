"""Testes do import de preços do Ecossistema (propostas/regras/importar_precos.py)."""

import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from propostas.regras.importar_precos import ler_planilha


def _planilha_exemplo(caminho):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    # Fase C: dimensão "consultas" (col1 numérica)
    c = wb.create_sheet("Planos Fase C")
    c.append(["Fase C: Consultas (CNDs): planos, custos e lucro"])
    c.append(["(subtítulo)"])
    c.append([])
    c.append(["Carteira do cliente (CNPJs)", "Consultas da carteira por mês", "1. Preço do plano",
              "2. Repasse", "3. Preço total (o que o cliente paga)", "", "", "", "", "", "", "", "Parte sem desconto de pacote combinado (R$)"])
    c.append([100, 1, 248, 0, 248, "", "", "", "", "", "", "", 46.64])
    c.append([100, 2, 268, 0, 268, "", "", "", "", "", "", "", 91.51])

    # Fase I: dimensão "unica" (col1 = "não se aplica" sob rótulo SERPRO)
    i = wb.create_sheet("Planos Fase I")
    i.append(["Fase I: Integração Bancária (conciliação): planos"])
    i.append(["(subtítulo)"])
    i.append([])
    i.append(["Carteira do cliente (CNPJs)", "Contrato SERPRO", "1. Preço do plano",
              "2. Repasse", "3. Preço total (o que o cliente paga)", "", "", "", "", "", "", "", "Parte sem desconto de pacote combinado (R$)"])
    i.append([100, "não se aplica", 398, 0, 398, "", "", "", "", "", "", "", 0])

    # Fase D: dimensão "serpro" (Cliente/Interna)
    d = wb.create_sheet("Planos Fase D")
    d.append(["Fase D: Declarações (DCTFWeb): planos"])
    d.append(["(subtítulo)"])
    d.append([])
    d.append(["Carteira do cliente (CNPJs)", "Contrato SERPRO", "1. Mensalidade",
              "2. Repasse", "3. Preço total (o que o cliente paga)", "", "", "", "", "", "", "", "Parte sem desconto de pacote combinado (R$)"])
    d.append([100, "Cliente", 278, 0, 278, "", "", "", "", "", "", "", 0])
    d.append([100, "Interna", 588, 0, 588, "", "", "", "", "", "", "", 310])

    # Pacotes combinados: curva de desconto + um combo
    p = wb.create_sheet("Pacotes combinados")
    p.append(["Pacotes combinados"])
    p.append(["Módulos", "Desconto", "Fases C, I, N e X"])
    p.append([1, 0, 0])
    p.append([2, 0.05, 0.05])
    p.append([7, 0.2, 0.15])
    p.append([])
    p.append(["Dupla Fiscal", "D + G", 2, 100, 536, 10, 0.05, -26.3, 509.7])

    wb.save(caminho)


class LerPlanilha(SimpleTestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.caminho = Path(self.dir.name) / "precos.xlsx"
        _planilha_exemplo(self.caminho)

    def tearDown(self):
        self.dir.cleanup()

    def test_fases_e_dimensoes(self):
        cat = ler_planilha(str(self.caminho))
        self.assertEqual(sorted(cat["fases"]), ["C", "D", "I"])
        self.assertEqual(cat["fases"]["C"]["dimensao"], "consultas")
        self.assertEqual(cat["fases"]["I"]["dimensao"], "unica")  # "não se aplica" vira única
        self.assertEqual(cat["fases"]["D"]["dimensao"], "serpro")

    def test_nomes_limpos(self):
        cat = ler_planilha(str(self.caminho))
        self.assertEqual(cat["fases"]["C"]["nome"], "Consultas")
        self.assertEqual(cat["fases"]["I"]["nome"], "Integração Bancária")

    def test_precos_e_contratos(self):
        cat = ler_planilha(str(self.caminho))
        d = {(x["cnpj"], x.get("contrato")): x["preco"] for x in cat["fases"]["D"]["tabela"]}
        self.assertEqual(d[(100, "Cliente")], 278.0)
        self.assertEqual(d[(100, "Interna")], 588.0)
        self.assertEqual(cat["fases"]["I"]["unidade"], "CNPJs")

    def test_desconto_e_combos(self):
        cat = ler_planilha(str(self.caminho))
        self.assertEqual(cat["descontoModulos"]["geral"]["7"], 0.2)
        self.assertEqual(cat["descontoModulos"]["cinx"]["7"], 0.15)
        self.assertEqual(cat["combos"], [{"nome": "Dupla Fiscal", "fases": ["D", "G"]}])
