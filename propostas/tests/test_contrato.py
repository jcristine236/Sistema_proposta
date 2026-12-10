from django.test import TestCase

from propostas.regras import contrato as c

MODELO = {
    "template": "tpl-abc",
    "campos": [
        {"id": "razaoSocial", "rotulo": "Razão social", "tipo": "texto", "obrigatorio": True},
        {"id": "cnpj", "rotulo": "CNPJ", "tipo": "cnpj", "obrigatorio": True},
        {"id": "obs", "rotulo": "Observações", "tipo": "textoLongo", "obrigatorio": False},
        {"id": "ruim", "tipo": "inexistente"},  # tipo inválido vira "texto"; sem rótulo usa o id
    ],
}


class ContratoRegrasTest(TestCase):
    def setUp(self):
        self.campos = c.campos_do_modelo(MODELO)

    def test_campos_do_modelo_normaliza(self):
        self.assertEqual([x["id"] for x in self.campos], ["razaoSocial", "cnpj", "obs", "ruim"])
        ruim = self.campos[-1]
        self.assertEqual((ruim["tipo"], ruim["rotulo"]), ("texto", "ruim"))
        # Campos sem id são descartados
        self.assertEqual(c.campos_do_modelo({"campos": [{"rotulo": "x"}, "nao-dict"]}), [])

    def test_tem_contrato(self):
        self.assertTrue(c.tem_contrato(MODELO))
        self.assertFalse(c.tem_contrato({"campos": MODELO["campos"]}))
        self.assertFalse(c.tem_contrato(None))

    def test_validar_obrigatorios_e_tipos(self):
        erros = c.validar(self.campos, {"cnpj": "123"})
        self.assertIn('Preencha "Razão social".', erros)
        self.assertIn('"CNPJ": CNPJ inválido.', erros)
        # Opcional vazio não gera erro
        self.assertNotIn('Preencha "Observações".', " ".join(erros))

    def test_validar_ok(self):
        self.assertEqual(c.validar(self.campos, {
            "razaoSocial": "ACME Ltda", "cnpj": "11.222.333/0001-81", "ruim": "qualquer"}), [])

    def test_validar_tamanho(self):
        erros = c.validar(self.campos, {"razaoSocial": "x" * 201, "cnpj": "11.222.333/0001-81", "ruim": "y"})
        self.assertIn('"Razão social" é muito longo.', erros)

    def test_limpar_formata(self):
        out = c.limpar(self.campos, {"razaoSocial": "  ACME  ", "cnpj": "11222333000181", "obs": ""})
        self.assertEqual(out["razaoSocial"], "ACME")
        self.assertEqual(out["cnpj"], "11.222.333/0001-81")
        self.assertNotIn("obs", out)  # vazio não entra

    def test_email_do_cliente(self):
        campos = c.campos_do_modelo({"campos": [
            {"id": "contato", "tipo": "email", "rotulo": "E-mail"}]})
        self.assertEqual(c.email_do_cliente(campos, {"contato": "A@B.COM"}), "a@b.com")
        self.assertEqual(c.email_do_cliente(campos, {}), "")
