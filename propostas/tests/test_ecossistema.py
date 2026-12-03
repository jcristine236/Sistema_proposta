"""Testes do motor de preço do Ecossistema (propostas/regras/ecossistema.py).

Os valores esperados saem da própria planilha oficial (aba "Pacotes combinados"),
para garantir que os centavos batem com a calculadora da Fase.
"""

from django.test import SimpleTestCase

from propostas.regras.ecossistema import (
    calcular_ecossistema,
    carregar_catalogo,
    preco_da_fase,
)


def _mod(fase, cnpj=100, **kw):
    return {"fase": fase, "ligado": True, "cnpj": cnpj, **kw}


def _sel(modulos, modo="automatico", **desc):
    return {"modulos": modulos, "desconto": {"modo": modo, **desc}}


class ComboDaPlanilha(SimpleTestCase):
    """Reproduz, ao centavo, os combos da aba 'Pacotes combinados' (contrato Cliente)."""

    def _total(self, modulos):
        return calcular_ecossistema(_sel(modulos))

    def test_dupla_fiscal_DG(self):
        r = self._total([_mod("D", contrato="Cliente"), _mod("G", contrato="Cliente")])
        self.assertEqual(r["soma"], 536.0)
        self.assertEqual(r["descontoTotal"], 26.30)
        self.assertEqual(r["totalMensal"], 509.70)

    def test_dupla_simples_CS(self):
        r = self._total([_mod("C", consultas=1), _mod("S", contrato="Cliente")])
        self.assertEqual(r["soma"], 516.0)
        self.assertEqual(r["descontoTotal"], 23.47)
        self.assertEqual(r["totalMensal"], 492.53)

    def test_trio_obrigacoes_CDG(self):
        r = self._total([_mod("C", consultas=1), _mod("D", contrato="Cliente"), _mod("G", contrato="Cliente")])
        self.assertEqual(r["soma"], 784.0)
        self.assertEqual(r["descontoTotal"], 72.74)
        self.assertEqual(r["totalMensal"], 711.26)

    def test_completo_100(self):
        mods = [_mod("C", consultas=1), _mod("D", contrato="Cliente"), _mod("G", contrato="Cliente"),
                _mod("I"), _mod("N"), _mod("S", contrato="Cliente"), _mod("X")]
        r = self._total(mods)
        self.assertEqual(r["nModulos"], 7)
        self.assertEqual(r["soma"], 2296.0)
        self.assertEqual(r["descontoTotal"], 375.60)
        self.assertEqual(r["totalMensal"], 1920.40)

    def test_completo_200(self):
        mods = [_mod("C", 200, consultas=1), _mod("D", 200, contrato="Cliente"), _mod("G", 200, contrato="Cliente"),
                _mod("I", 200), _mod("N", 200), _mod("S", 200, contrato="Cliente"), _mod("X", 200)]
        r = self._total(mods)
        self.assertEqual(r["soma"], 2916.0)
        self.assertEqual(r["totalMensal"], 2445.29)


class Faixas(SimpleTestCase):
    def test_arredonda_para_cima(self):
        # 120 CNPJs cai na faixa de 150 (a que cobre a carteira)
        l = preco_da_fase(carregar_catalogo(), "I", 120)
        self.assertEqual(l["cnpj"], 150)

    def test_abaixo_do_minimo_cobra_minimo(self):
        l = preco_da_fase(carregar_catalogo(), "I", 10)
        self.assertEqual(l["cnpj"], 100)

    def test_serpro_padrao_interna(self):
        # sem contrato informado, usa Interna (o padrão combinado)
        l = preco_da_fase(carregar_catalogo(), "D", 100)
        self.assertEqual(l["contrato"], "Interna")
        self.assertEqual(l["preco"], 588.0)


class Descontos(SimpleTestCase):
    def test_modo_total_percentual(self):
        mods = [_mod("D", contrato="Cliente"), _mod("G", contrato="Cliente")]
        r = calcular_ecossistema(_sel(mods, modo="total", valor=10, unidade="pct"))
        # 10% sobre a parte descontável (536 - 10 = 526) = 52.60
        self.assertEqual(r["descontoTotal"], 52.60)
        self.assertEqual(r["totalMensal"], 483.40)

    def test_modo_total_reais(self):
        mods = [_mod("D", contrato="Cliente"), _mod("G", contrato="Cliente")]
        r = calcular_ecossistema(_sel(mods, modo="total", valor=100, unidade="rs"))
        self.assertEqual(r["descontoTotal"], 100.0)
        self.assertEqual(r["totalMensal"], 436.0)

    def test_modo_modulo(self):
        mods = [dict(_mod("D", contrato="Cliente"), desconto=10),
                dict(_mod("G", contrato="Cliente"), desconto=0)]
        r = calcular_ecossistema(_sel(mods, modo="modulo"))
        # só a Fase D (descontável 278) leva 10% = 27.80
        self.assertEqual(r["descontoTotal"], 27.80)

    def test_modulo_novo_com_preco_manual(self):
        # fase que ainda não está no catálogo: preço manual, entra na soma e no desconto
        mods = [_mod("D", contrato="Cliente"),
                {"fase": "Z", "ligado": True, "cnpj": 100, "precoManual": 300, "protegidoManual": 0}]
        r = calcular_ecossistema(_sel(mods))
        self.assertEqual(r["soma"], 578.0)  # 278 + 300
        self.assertEqual(r["nModulos"], 2)


class Adicionais(SimpleTestCase):
    """Caixa Postal (Fase C): R$2/CNPJ, fixo, sem desconto e fora da contagem de módulos."""

    def test_caixa_postal_so_fase_c(self):
        mods = [_mod("C", consultas=1, adicionais=["caixaPostal"])]
        r = calcular_ecossistema(_sel(mods))
        self.assertEqual(r["nModulos"], 1)              # o adicional não é um módulo
        self.assertEqual(r["soma"], 448.0)              # 248 (C) + 200 (2 × 100 CNPJs)
        self.assertEqual(r["descontoTotal"], 0.0)       # 1 módulo não tem desconto
        self.assertEqual(r["totalMensal"], 448.0)
        add = [l for l in r["linhas"] if l.get("adicional")]
        self.assertEqual(len(add), 1)
        self.assertEqual(add[0]["preco"], 200.0)
        self.assertEqual(add[0]["desconto"], 0.0)       # nunca entra no desconto

    def test_caixa_postal_nao_entra_no_desconto_do_pacote(self):
        # C+S (2 módulos → 5%) + Caixa Postal: o desconto é o mesmo que sem o adicional
        base = calcular_ecossistema(_sel([_mod("C", consultas=1), _mod("S", contrato="Cliente")]))
        com = calcular_ecossistema(_sel([_mod("C", consultas=1, adicionais=["caixaPostal"]), _mod("S", contrato="Cliente")]))
        self.assertEqual(base["descontoTotal"], com["descontoTotal"])   # desconto idêntico
        self.assertEqual(com["totalMensal"], base["totalMensal"] + 200.0)  # só soma o adicional cheio

    def test_sem_adicional_nada_muda(self):
        r = calcular_ecossistema(_sel([_mod("C", consultas=1)]))
        self.assertFalse([l for l in r["linhas"] if l.get("adicional")])

    def test_adicional_fica_logo_abaixo_da_fase(self):
        mods = [_mod("C", consultas=1, adicionais=["caixaPostal"]), _mod("D", contrato="Cliente")]
        r = calcular_ecossistema(_sel(mods))
        ordem = [(l["fase"], l.get("adicional", False)) for l in r["linhas"]]
        self.assertEqual(ordem, [("C", False), ("C", True), ("D", False)])


_TEMA = {"primaria": "#0b1829", "primaria2": "#185fa5", "destaque": "#378add", "destaqueSuave": "#e6f1fb",
         "destaqueTexto": "#534ab7", "neutra": "#9fb3cc", "tinta": "#eef5fc",
         "logo": "/empresas/fase/logo.svg", "logoClaro": "/empresas/fase/logo-claro.svg"}


class Render(SimpleTestCase):
    """As seções do ecossistema renderizam as páginas de fase e o investimento."""

    def _ctx(self, sel=None):
        from propostas.regras.campos import ecossistema_padrao
        return {"ecossistema": sel or ecossistema_padrao(), "empresa": {"nome": "FASE"}}

    def _bloco(self, s, sel=None):
        from propostas.render.secoes import renderizar_bloco
        return renderizar_bloco(s, self._ctx(sel), _TEMA)

    def test_paginas_das_fases(self):
        html = self._bloco({"tipo": "fasesEcossistema", "id": "fases-x", "campo": "ecossistema"})
        self.assertIn("Fase C", html)
        self.assertIn("Todas as certidões da carteira", html)
        self.assertIn("Fase X", html)  # as 7 fases renderizam

    def test_investimento(self):
        html = self._bloco({"tipo": "investimentoEcossistema", "id": "inv-x", "campo": "ecossistema",
                            "titulo": "Resumo da contratação", "rotuloTotal": "Valor mensal total",
                            "implantacaoTitulo": "Implantação"})
        self.assertIn("Resumo da contratação", html)
        self.assertIn("Valor mensal total", html)

    def test_capa_variante_fase(self):
        from propostas.render.secoes import renderizar_bloco
        ctx = {"empresa": {"nome": "FASE"}, "cliente": "Tecnorte Contabilidade",
               "emissao": "03/12/2026", "validade": "18/12/2026", "expirada": False}
        tema = dict(_TEMA, marca="/empresas/fase/marca.svg")
        html = renderizar_bloco({"tipo": "capa", "id": "capa", "variante": "fase", "capitulo": "Início",
                                 "titulo": "Ecossistema\nContábil Fase"}, ctx, tema)
        self.assertIn("hero fase", html)
        self.assertIn("Proposta comercial", html)
        self.assertIn("Preparada para", html)
        self.assertIn("Tecnorte Contabilidade", html)
        self.assertIn("hero-marca", html)
        self.assertIn("Emissão", html)

    def test_fase_desligada_some_da_pagina(self):
        from propostas.regras.campos import ecossistema_padrao
        sel = ecossistema_padrao()
        for m in sel["modulos"]:
            if m["fase"] == "C":
                m["ligado"] = False
        html = self._bloco({"tipo": "fasesEcossistema", "id": "fases-x", "campo": "ecossistema"}, sel)
        self.assertNotIn("Todas as certidões da carteira", html)  # a página da Fase C sumiu
        self.assertIn("Fase D", html)

    def test_condicoes_comerciais_padrao(self):
        """O campo lista de condições vem pré-preenchido com os campos obrigatórios
        padrão; os vencimentos saem como emissão + 3 dias (editáveis depois)."""
        from datetime import date

        from propostas.regras.campos import _lista_padrao
        padrao = [
            {"titulo": "Forma de Pagamento", "descricao": "Boleto Bancário"},
            {"titulo": "Dia de Vencimento", "descricao": "5"},
            {"titulo": "Primeiro Vencimento", "dias": 3},
            {"titulo": "Data de Ativação Prevista", "dias": 3},
        ]
        linhas = _lista_padrao(padrao, date(2026, 12, 3))
        self.assertEqual(linhas[0], {"titulo": "Forma de Pagamento", "descricao": "Boleto Bancário"})
        self.assertEqual(linhas[1], {"titulo": "Dia de Vencimento", "descricao": "5"})
        self.assertEqual(linhas[2]["descricao"], "06/12/2026")  # 03/12 + 3 dias
        self.assertEqual(linhas[3]["descricao"], "06/12/2026")
        # sem padrão, continua uma linha vazia (como os outros modelos)
        self.assertEqual(_lista_padrao(None, date(2026, 12, 3)), [{"titulo": "", "descricao": ""}])

    def test_modelo_ecossistema_traz_condicoes_padrao(self):
        """O modelo 19 traz as 10 condições comerciais padrão no campo observacoes."""
        import json
        from pathlib import Path

        from django.conf import settings

        from propostas.regras.campos import valores_padrao
        caminho = Path(settings.BASE_DIR) / "seed" / "modelos" / "19-fase-ecossistema.json"
        modelo = json.loads(caminho.read_text(encoding="utf-8"))["modelo"]
        dados = valores_padrao(modelo["campos"])
        obs = dados["observacoes"]
        self.assertEqual(len(obs), 10)
        titulos = [o["titulo"] for o in obs]
        self.assertIn("Forma de Pagamento", titulos)
        self.assertIn("Cancelamento", titulos)
        self.assertTrue(all(o["descricao"] for o in obs))  # todas preenchidas
        # o "max" precisa sobrar espaço, senão o botão "+ Adicionar campo" some
        campo = next(c for c in modelo["campos"] if c["id"] == "observacoes")
        self.assertGreater(campo.get("max", 8), len(obs))
