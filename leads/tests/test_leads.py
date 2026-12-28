"""Busca de leads: importação no layout da Receita, filtros, adição aos contatos e permissões."""

import tempfile
import zipfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from contatos.models import Atividade, Contato, Etiqueta, Pessoa
from leads import busca as bz
from leads.models import EmpresaRF, EstabelecimentoRF, Importacao, Municipio, SocioRF
from leads.receita import Filtro, importar
from painel.tests.test_login import Base


def estab(basico, ordem, dv, nome, situacao, inicio, cnae, sec, uf, mun, email="", ddd="19", fone="32345678", matriz="1"):
    return [basico, ordem, dv, matriz, nome, situacao, "20200101", "00", "", "", inicio, cnae, sec, "RUA", "DAS FLORES",
            "100", "SALA 2", "CENTRO", "13010000", uf, mun, ddd, fone, "", "", "", "", email, "", ""]


def zipar(pasta: Path, nome: str, linhas: list[list[str]]):
    texto = "\n".join(";".join(f'"{c}"' for c in linha) for linha in linhas) + "\n"
    with zipfile.ZipFile(pasta / nome, "w") as z:
        z.writestr(nome.replace(".zip", ".CSV"), texto.encode("latin-1"))


def montar_base(pasta: Path):
    zipar(pasta, "Cnaes.zip", [["6201501", "Desenvolvimento de programas de computador sob encomenda"],
                               ["6311900", "Tratamento de dados, provedores de serviços de aplicação"],
                               ["4711302", "Comércio varejista de mercadorias em geral - supermercados"]])
    zipar(pasta, "Municipios.zip", [["6291", "CAMPINAS"], ["7107", "SAO PAULO"], ["4123", "BELO HORIZONTE"]])
    zipar(pasta, "Qualificacoes.zip", [["49", "Sócio-Administrador"], ["22", "Sócio"]])
    zipar(pasta, "Estabelecimentos0.zip", [
        estab("11111111", "0001", "91", "SOFTCAMP", "02", "20240310", "6201501", "6311900", "SP", "6291", "Contato@SoftCamp.com.br"),
        estab("11111111", "0002", "72", "SOFTCAMP FILIAL", "02", "20240501", "6201501", "", "SP", "7107", matriz="2"),
        estab("22222222", "0001", "55", "", "02", "20100115", "4711302", "6311900", "SP", "6291"),
        estab("33333333", "0001", "10", "DADOS BH", "02", "20220101", "6311900", "", "MG", "4123", fone=""),
        estab("44444444", "0001", "20", "BAIXADA", "08", "20000101", "6201501", "", "SP", "6291"),
    ])
    zipar(pasta, "Estabelecimentos1.zip", [estab("55555555", "0001", "30", "MEI TECH", "2", "20250101", "6201501", "", "SP",
                                                 "6291", "mei@x.com")])
    zipar(pasta, "Empresas0.zip", [["11111111", "SOFTCAMP SISTEMAS LTDA", "2062", "49", "150000,00", "03", ""],
                                   ["22222222", "MERCADO BOM PRECO LTDA", "2062", "49", "50000,00", "01", ""],
                                   ["33333333", "DADOS BH SA", "2054", "10", "2000000,00", "05", ""],
                                   ["44444444", "BAIXADA LTDA", "2062", "49", "1000,00", "01", ""],
                                   ["55555555", "JOAO DA SILVA 12345678900", "2135", "50", "5000,00", "01", ""],
                                   ["99999999", "FORA DO FILTRO", "2062", "49", "1,00", "01", ""]])
    zipar(pasta, "Simples.zip", [["55555555", "S", "20250101", "", "S", "20250101", ""],
                                 ["11111111", "S", "20240101", "", "N", "", ""]])
    zipar(pasta, "Socios0.zip", [["11111111", "2", "MARIA ÁLVARES", "***123456**", "49", "20240310", "", "", "", "00", "4"],
                                 ["11111111", "1", "HOLDING XYZ LTDA", "00000000000100", "22", "20240310", "", "", "", "00", "0"],
                                 ["99999999", "2", "NAO IMPORTA", "***1**", "49", "20200101", "", "", "", "00", "4"]])


class ImportacaoTest(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name) / "2026-11"
        self.pasta.mkdir()
        montar_base(self.pasta)

    def tearDown(self):
        self.tmp.cleanup()

    def test_importa_so_ativas_e_relaciona(self):
        imp = importar(self.pasta, Filtro(), "2026-11")
        self.assertEqual(imp.estado, Importacao.Estado.CONCLUIDA)
        self.assertEqual(set(EstabelecimentoRF.objects.values_list("cnpj", flat=True)),
                         {"11111111000191", "11111111000272", "22222222000155", "33333333000110", "55555555000130"})
        e = EstabelecimentoRF.objects.select_related("empresa").get(cnpj="11111111000191")
        self.assertEqual(e.empresa.razao_social, "SOFTCAMP SISTEMAS LTDA")
        self.assertEqual(e.email, "contato@softcamp.com.br")
        self.assertEqual(e.telefone1, "1932345678")
        self.assertEqual(str(e.empresa.capital), "150000.00")
        self.assertEqual(e.inicio.isoformat(), "2024-03-10")
        self.assertTrue(EmpresaRF.objects.get(basico="55555555").mei)
        self.assertEqual(EmpresaRF.objects.get(basico="55555555").razao_social, "JOAO DA SILVA")  # sem o CPF
        self.assertFalse(EmpresaRF.objects.filter(basico__in=["44444444", "99999999"]).exists())
        self.assertEqual(Municipio.objects.get(codigo="6291").uf, "SP")
        self.assertEqual(SocioRF.objects.get(tipo="2").nome, "MARIA ÁLVARES")  # latin-1 lido certo
        self.assertEqual(SocioRF.objects.count(), 2)

    def test_filtro_uf_cnae_e_secundario(self):
        importar(self.pasta, Filtro(ufs={"SP"}, cnaes=["6311"]), "2026-11")
        self.assertEqual(EstabelecimentoRF.objects.count(), 0)
        importar(self.pasta, Filtro(ufs={"SP"}, cnaes=["6311"], secundario=True), "2026-11")
        self.assertEqual(set(EstabelecimentoRF.objects.values_list("cnpj", flat=True)), {"11111111000191", "22222222000155"})

    def test_nova_competencia_remove_o_que_saiu(self):
        importar(self.pasta, Filtro(), "2026-10")
        importar(self.pasta, Filtro(ufs={"MG"}), "2026-11")
        self.assertEqual(list(EstabelecimentoRF.objects.values_list("cnpj", flat=True)), ["33333333000110"])
        self.assertEqual(list(EmpresaRF.objects.values_list("basico", flat=True)), ["33333333"])
        self.assertEqual(SocioRF.objects.count(), 0)

    def test_reimportar_mesmo_mes_nao_duplica(self):
        importar(self.pasta, Filtro(), "2026-11")
        importar(self.pasta, Filtro(), "2026-11")
        self.assertEqual(SocioRF.objects.count(), 2)
        self.assertEqual(EstabelecimentoRF.objects.count(), 5)

    def test_comando(self):
        saida = StringIO()
        call_command("importar_cnpj", str(self.pasta), "--uf", "sp", "--cnae", "62", stdout=saida)
        self.assertIn("concluída", saida.getvalue())
        imp = Importacao.objects.get()
        self.assertEqual(imp.competencia, "2026-11")
        self.assertEqual(imp.filtros["ufs"], ["SP"])
        self.assertEqual(EstabelecimentoRF.objects.count(), 3)

    def test_pasta_sem_arquivos(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("importar_cnpj", self.tmp.name, stdout=StringIO())


class BuscaTest(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with tempfile.TemporaryDirectory() as tmp:
            montar_base(Path(tmp))
            importar(tmp, Filtro(), "2026-11")

    def setUp(self):
        super().setUp()
        self.login()

    def cnpjs(self, **filtros):
        return [e.cnpj for e in bz.consulta(bz.ler(filtros))]

    def test_filtros(self):
        self.assertEqual(len(self.cnpjs(uf="SP")), 4)
        self.assertEqual(self.cnpjs(uf="SP", cnae="62", sem_mei="1", so_matriz="1"), ["11111111000191"])
        self.assertEqual(set(self.cnpjs(cnae="6311", secundario="1")), {"33333333000110", "11111111000191", "22222222000155"})
        self.assertEqual(self.cnpjs(cnae="supermercados"), ["22222222000155"])
        self.assertEqual(set(self.cnpjs(uf="SP", cidade="campinas", com_email="1")), {"11111111000191", "55555555000130"})
        self.assertEqual(self.cnpjs(uf="MG", com_telefone="1"), [])
        self.assertEqual(self.cnpjs(uf="SP", capital_min="100.000"), ["11111111000272", "11111111000191"])
        self.assertEqual(self.cnpjs(uf="SP", porte="01", aberta_de="2025-01-01"), ["55555555000130"])
        self.assertEqual(self.cnpjs(q="bom preco"), ["22222222000155"])
        self.assertEqual(self.cnpjs(q="11.111.111/0002"), ["11111111000272"])

    def test_tela(self):
        r = self.client.get("/admin/leads")
        self.assertContains(r, "Comece pela atividade")
        r = self.client.get("/admin/leads?uf=SP&cnae=6201&so_matriz=1&sem_mei=1")
        self.assertContains(r, "<b>1</b> empresa(s)", html=False)
        self.assertContains(r, "Softcamp")
        self.assertContains(r, "11.111.111/0001-91")
        self.assertContains(r, "(19) 3234-5678")
        self.assertContains(r, "Maria Álvares (Sócio-Administrador)")
        self.assertContains(r, "Desenvolvimento de programas")

    def test_adicionar_aos_contatos(self):
        r = self.client.post("/admin/leads/adicionar", {"cnpj": ["11111111000191", "22222222000155"],
                                                        "nova_etiqueta": "Leads TI", "socios": "1", "voltar": "uf=SP"})
        self.assertIn("2+empresa", r["Location"].replace("%20", "+"))
        c = Contato.objects.get(cnpj="11.111.111/0001-91")
        self.assertEqual(c.empresa, self.caddi)
        self.assertEqual(c.organizacao, "Softcamp")
        self.assertEqual(c.razao_social, "SOFTCAMP SISTEMAS LTDA")
        self.assertEqual((c.cidade, c.uf, c.cep, c.telefone), ("Campinas", "SP", "13010-000", "(19) 3234-5678"))
        self.assertFalse(c.aceita_marketing)
        self.assertEqual(c.base_legal, "legitimo_interesse")
        self.assertEqual(list(c.etiquetas.values_list("nome", flat=True)), ["Leads TI"])
        socio = Pessoa.objects.get(organizacao=c)
        self.assertEqual((socio.nome, socio.cargo), ("Maria Álvares", "Sócio-Administrador"))  # só pessoa física
        self.assertTrue(Atividade.objects.filter(contato=c, modulo="leads").exists())
        # segunda vez não duplica e a tela marca
        self.client.post("/admin/leads/adicionar", {"cnpj": ["11111111000191"]})
        self.assertEqual(Contato.objects.filter(cnpj="11.111.111/0001-91").count(), 1)
        self.assertContains(self.client.get("/admin/leads?q=11111111000191"), "Já nos contatos")

    def test_cnpj_ja_cadastrado_sem_pontuacao(self):
        Contato.objects.create(empresa=self.caddi, organizacao="X", cnpj="11111111000191")
        self.client.post("/admin/leads/adicionar", {"cnpj": ["11111111000191"]})
        self.assertEqual(Contato.objects.filter(empresa=self.caddi).count(), 1)

    def test_etiqueta_de_outra_empresa_ignorada(self):
        from nucleo.models import Empresa

        et = Etiqueta.objects.create(empresa=Empresa.objects.get(slug="kolp"), nome="K")
        self.client.post("/admin/leads/adicionar", {"cnpj": ["33333333000110"], "etiqueta": et.id})
        self.assertFalse(Contato.objects.get(cnpj="33.333.333/0001-10").etiquetas.exists())

    def test_permissoes(self):
        self.client.logout()
        self.vendedor()
        self.login(email="vend@x.com")
        self.assertEqual(self.client.get("/admin/leads?uf=SP").status_code, 200)
        r = self.client.get("/admin/sistema/cnpj")
        self.assertRedirects(r, "/admin/sem-permissao", fetch_redirect_response=False)
        self.caddi.modulos = ["propostas", "comercial"]
        self.caddi.save()
        self.assertNotEqual(self.client.get("/admin/leads").status_code, 200)

    def test_tela_base_super_admin(self):
        r = self.client.get("/admin/sistema/cnpj")
        self.assertContains(r, "importar_cnpj")
        self.assertContains(r, "<b>5</b> estabelecimento(s)", html=False)
