"""PDF da proposta (propostas/pdf.py)."""

import json
import types
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from propostas.pdf import gerar_pdf_proposta
from propostas.regras.campos import valores_padrao
from publico.tests.fabrica import criar_proposta, semear


class PdfGenericoTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        semear()

    def test_gera_pdf_de_proposta(self):
        p = criar_proposta()
        pdf = gerar_pdf_proposta(p)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1000)


class PdfEcossistemaTest(SimpleTestCase):
    def test_ramo_ecossistema(self):
        modelo = json.loads((Path(settings.BASE_DIR) / "seed/modelos/19-fase-ecossistema.json")
                            .read_text(encoding="utf-8"))["modelo"]
        dados = valores_padrao(modelo["campos"])
        empresa = types.SimpleNamespace(razao_social="Fase Sistemas", nome="FASE", tema={"primaria": "#0B1829"})
        p = types.SimpleNamespace(
            empresa=empresa, codigo="FSE-2026-1001", titulo="Ecossistema · Cliente",
            cliente_nome="Cliente Teste", dados=dados,
            snapshot={"campos": modelo["campos"], "secoes": modelo["secoes"]},
            valor_mensal=0, valor_unico=0, valida_ate=None, publicada_em=timezone.now())
        pdf = gerar_pdf_proposta(p)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1500)
