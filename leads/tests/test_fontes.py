"""Departamento Leads: e-mail de contador, filtros por perfil, segmentos, fontes (planilha, formulário,
Google Maps, extensão do navegador), leitura do site, ações em lote e painel."""

import io
import json
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet
from django.test import Client, override_settings
from django.utils import timezone

from contatos import filtros as fl
from contatos.models import Atividade, Contato, Etiqueta, Pessoa, Segmento
from leads import captura as cp
from leads import contador, google
from leads import site as st
from leads.models import EmpresaRF, EstabelecimentoRF, FormularioCaptura, ImportacaoPlanilha, TokenCaptura
from leads.receita import Filtro, importar
from leads.tests.test_leads import montar_base
from painel.tests.test_login import Base

CHAVE = Fernet.generate_key().decode()


def rf(cnpj, email, basico=None, cnae="6201501"):
    basico = basico or cnpj[:8]
    EmpresaRF.objects.get_or_create(basico=basico, defaults={"razao_social": f"EMPRESA {basico}", "natureza": "2062",
                                                             "capital": Decimal("10000"), "porte": "01",
                                                             "competencia": "2026-11"})
    return EstabelecimentoRF.objects.create(cnpj=cnpj, empresa_id=basico, situacao="02", cnae=cnae, uf="SP",
                                            municipio="6291", email=email, competencia="2026-11",
                                            inicio=date(2020, 1, 1))


class ContadorTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_mesmo_email_em_varias_empresas_e_do_contador(self):
        for i in range(3):
            rf(f"1000000{i}000100", "fiscal@escritorioalfa.com.br")
        rf("20000000000100", "joao@padariaboa.com.br")
        rf("30000000000100", "contato@padariaboa.com.br")
        contador.recalcular()
        e = EstabelecimentoRF.objects.get(cnpj="10000000000100")
        self.assertEqual(e.email_qtd, 3)
        self.assertEqual(contador.tipo(e), "contador")
        self.assertEqual(contador.tipo(EstabelecimentoRF.objects.get(cnpj="20000000000100")), "proprio")
        self.assertEqual(contador.tipo(EstabelecimentoRF.objects.get(cnpj="30000000000100")), "setor")
        # Palavras de contabilidade, mesmo num e-mail só
        self.assertEqual(contador.tipo(rf("40000000000100", "maria@contabilidadexyz.com.br")), "contador")

    def test_filtro_e_adicionar_sem_email_do_contador(self):
        from leads import busca as bz

        for i in range(3):
            rf(f"1000000{i}000100", "fiscal@escritorioalfa.com.br")
        rf("20000000000100", "joao@padariaboa.com.br")
        rf("30000000000100", "contato@padariaboa.com.br")
        contador.recalcular()
        sem = [e.cnpj for e in bz.consulta(bz.ler({"uf": "SP", "email": "sem_contador"}))]
        self.assertEqual(set(sem), {"20000000000100", "30000000000100"})
        proprio = [e.cnpj for e in bz.consulta(bz.ler({"uf": "SP", "email": "proprio"}))]
        self.assertEqual(proprio, ["20000000000100"])
        # A tela marca o e-mail do contador
        self.assertContains(self.client.get("/admin/leads?uf=SP"), ">contador</b>")
        # Ao adicionar com "não trazer e-mail de contador", o e-mail fica de fora e vira nota
        self.client.post("/admin/leads/adicionar", {"cnpj": ["10000000000100", "20000000000100"], "sem_contador": "1"})
        c = Contato.objects.get(cnpj="10.000.000/0001-00")
        self.assertIsNone(c.email)
        self.assertIn("contador", Atividade.objects.get(contato=c, modulo="leads").texto)
        self.assertEqual(Contato.objects.get(cnpj="20.000.000/0001-00").email, "joao@padariaboa.com.br")
        # E já vem com o perfil da empresa e como lead novo
        self.assertEqual((c.cnae, c.natureza, c.porte, c.situacao_lead), ("6201501", "2062", "me", "novo"))
        self.assertEqual(c.capital_social, Decimal("10000"))

    def test_importacao_recalcula(self):
        with tempfile.TemporaryDirectory() as tmp:
            montar_base(Path(tmp))
            importar(tmp, Filtro(), "2026-11")
        self.assertEqual(EstabelecimentoRF.objects.get(cnpj="11111111000191").email_qtd, 1)


class FiltrosTest(Base):
    def setUp(self):
        super().setUp()
        self.login()
        hoje = timezone.localdate()
        mk = lambda **k: Contato.objects.create(empresa=self.caddi, **k)  # noqa: E731
        self.soft = mk(organizacao="Soft", cnae="6201501", segmento="Desenvolvimento de software", porte="me",
                       natureza="2062", capital_social=Decimal("50000"), funcionarios="11-50", uf="SP", cidade="Campinas",
                       abertura=hoje - timedelta(days=365 * 6), situacao_lead="novo", email="a@soft.com.br")
        self.sa = mk(organizacao="Grande SA", cnae="4711302", segmento="Supermercados", porte="demais", natureza="2054",
                     capital_social=Decimal("5000000"), funcionarios="501-1000", uf="RJ",
                     abertura=hoje - timedelta(days=365), situacao_lead=None)
        self.mei = mk(organizacao="Joao MEI", cnae="6201501", porte="mei", natureza="2135", uf="SP",
                      situacao_lead="descartado")
        self.ana = Pessoa.objects.create(empresa=self.caddi, nome="Ana", cargo="Diretora comercial", organizacao=self.soft,
                                         email="ana@soft.com.br")
        Contato.objects.filter(id=self.sa.id).update(criado_em=timezone.now() - timedelta(days=40))

    def ids(self, **f):
        return set(fl.empresas(self.caddi, fl.ler(f)).values_list("organizacao", flat=True))

    def test_filtros(self):
        self.assertEqual(self.ids(nicho="62"), {"Soft", "Joao MEI"})
        self.assertEqual(self.ids(nicho="supermerc, 6201"), {"Soft", "Grande SA", "Joao MEI"})
        self.assertEqual(self.ids(porte=["me", "mei"]), {"Soft", "Joao MEI"})
        self.assertEqual(self.ids(natureza=["limitada"]), {"Soft"})
        self.assertEqual(self.ids(natureza=["sa_fechada", "individual"]), {"Grande SA", "Joao MEI"})
        self.assertEqual(self.ids(capital_min="100.000"), {"Grande SA"})
        self.assertEqual(self.ids(capital_max="100000"), {"Soft"})
        self.assertEqual(self.ids(funcionarios=["11-50"]), {"Soft"})
        self.assertEqual(self.ids(anos_min="5"), {"Soft"})
        self.assertEqual(self.ids(anos_max="2"), {"Grande SA"})
        self.assertEqual(self.ids(uf=["SP"], com_email="1"), {"Soft"})
        self.assertEqual(self.ids(situacao_lead=["nenhuma"]), {"Grande SA"})
        hoje = timezone.localdate().isoformat()
        self.assertEqual(self.ids(criado_de=hoje), {"Soft", "Joao MEI"})
        self.assertEqual(self.ids(criado_ate=(timezone.localdate() - timedelta(days=30)).isoformat()), {"Grande SA"})
        pessoas = fl.pessoas(self.caddi, fl.ler({"porte": ["me"], "cargo": "diretor"}))
        self.assertEqual(list(pessoas), [self.ana])

    def test_lista_de_contatos_filtra(self):
        r = self.client.get("/admin/contatos?porte=me&porte=demais&uf=SP")
        self.assertContains(r, "Soft")
        self.assertNotContains(r, "Grande SA")
        self.assertContains(r, "1 resultado(s)")

    def test_segmento_salvo_cadencia_e_campanha(self):
        from marketing import envio
        from marketing.models import Cadencia, Inscricao, ModeloEmail, Passo
        from marketing.tests.test_marketing import BLOCOS

        r = self.client.post("/admin/contatos/segmentos", {"nome": "TI de SP", "filtros": "nicho=62&uf=SP&porte=me",
                                                           "voltar": "/admin/contatos?aba=empresas"})
        seg = Segmento.objects.get(empresa=self.caddi, nome="TI de SP")
        self.assertEqual(seg.filtros, {"nicho": "62", "uf": ["SP"], "porte": ["me"]})
        self.assertIn(f"segmento={seg.id}", r["Location"])
        self.assertContains(self.client.get(r["Location"]), "Soft")
        self.assertNotContains(self.client.get(r["Location"]), "Joao MEI")
        # Inscrição em cadência pelo segmento: entra a pessoa da empresa
        modelo = ModeloEmail.objects.create(empresa=self.caddi, nome="M", assunto="Oi", blocos=BLOCOS)
        cad = Cadencia.objects.create(empresa=self.caddi, nome="C")
        Passo.objects.create(cadencia=cad, ordem=0, tipo="email", modelo=modelo)
        self.client.post(f"/admin/marketing/cadencias/{cad.id}/inscrever", {"segmento": seg.id})
        self.assertEqual(list(Inscricao.objects.filter(cadencia=cad).values_list("pessoa_id", flat=True)), [self.ana.id])
        # Campanha: só quem aceita marketing, dentro do segmento
        self.assertEqual(envio.destinatarios(self.caddi, {"quem": "todos", "lista": seg.id}), [])
        Pessoa.objects.filter(id=self.ana.id).update(aceita_marketing=True)
        self.assertEqual([d["email"] for d in envio.destinatarios(self.caddi, {"quem": "todos", "lista": seg.id})],
                         ["ana@soft.com.br"])
        # Segmento de outra empresa não vale
        self.assertEqual(envio.destinatarios(self.caddi, {"quem": "todos", "lista": "naoexiste"}), [])
        # Excluir
        self.client.post("/admin/contatos/segmentos", {"excluir": seg.id, "voltar": "/admin/contatos"})
        self.assertFalse(Segmento.objects.exists())

    def test_voltar_nao_sai_do_sistema(self):
        r = self.client.post("/admin/contatos/segmentos", {"nome": "X", "filtros": "uf=SP", "voltar": "https://mal.com/x"})
        self.assertTrue(r["Location"].startswith("/admin/contatos"))

    def test_perfil_salva_campos_novos(self):
        r = self.client.post(f"/admin/contatos/empresas/{self.sa.id}", {
            "organizacao": "Grande SA", "porte": "epp", "funcionarios": "51-200", "capital_social": "1.500,50",
            "abertura": "2001-02-03", "natureza": "2062", "cnae": "47.11-3/02", "situacao_lead": "qualificado",
            "linkedin": "https://www.linkedin.com/company/grande"})
        self.assertEqual(r.status_code, 200)
        self.sa.refresh_from_db()
        self.assertEqual((self.sa.porte, self.sa.funcionarios, self.sa.capital_social, self.sa.cnae, self.sa.situacao_lead),
                         ("epp", "51-200", Decimal("1500.50"), "4711302", "qualificado"))
        self.assertIsNotNone(self.sa.situacao_em)
        r = self.client.post(f"/admin/contatos/empresas/{self.sa.id}", {"organizacao": "Grande SA", "capital_social": "abc"})
        self.assertContains(r, "Capital social inválido")


class CapturaTest(Base):
    def test_cria_e_nao_duplica(self):
        d = cp.Dados(origem="Teste", organizacao="Acme", site="https://www.acme.com.br/", nome="Bia", email="BIA@acme.com.br",
                     cargo="CEO", linkedin="https://www.linkedin.com/in/bia-x/?trk=1", funcionarios="11-50 funcionários")
        r = cp.registrar(self.caddi, d)
        self.assertTrue(r.novo_contato and r.nova_pessoa)
        self.assertEqual(r.contato.funcionarios, "11-50")
        self.assertEqual(r.contato.situacao_lead, "novo")
        self.assertEqual(r.pessoa.linkedin, "https://www.linkedin.com/in/bia-x")
        self.assertEqual(r.pessoa.email, "bia@acme.com.br")
        self.assertEqual(r.contato.responsavel, "Bia")
        # Mesmo site / mesmo LinkedIn da pessoa: completa, não duplica
        r2 = cp.registrar(self.caddi, cp.Dados(origem="Outra", organizacao="ACME Ltda", site="acme.com.br",
                                               linkedin="linkedin.com/in/bia-x", celular="11999990000"))
        self.assertFalse(r2.novo)
        self.assertEqual(r2.contato, r.contato)
        self.assertEqual(Pessoa.objects.get(id=r.pessoa.id).celular, "11999990000")
        self.assertEqual(Contato.objects.filter(empresa=self.caddi, organizacao__icontains="acme").count(), 1)

    def test_sem_empresa_e_cnpj_da_base(self):
        r = cp.registrar(self.caddi, cp.Dados(origem="Form", nome="Carlos", email="carlos@gmail.com"))
        self.assertEqual(r.contato.organizacao, "Carlos")
        rf("12345678000195", "fiscal@contab.com.br")
        r = cp.registrar(self.caddi, cp.Dados(origem="Planilha", cnpj="12.345.678/0001-95"))
        self.assertEqual((r.contato.cnae, r.contato.porte, r.contato.natureza), ("6201501", "me", "2062"))
        self.assertIsNone(r.contato.email)  # e-mail de contador da Receita não entra
        r = cp.registrar(self.caddi, cp.Dados(origem="X", organizacao="Y", cnpj="11.111.111/1111-11", email="nao-email"))
        self.assertIn("CNPJ inválido ignorado.", r.avisos)

    def test_faixas(self):
        self.assertEqual(cp.faixa_funcionarios("1.001-5.000 funcionários"), "1001-5000")
        self.assertEqual(cp.faixa_funcionarios("10.001+ employees"), "5001+")
        self.assertEqual(cp.faixa_funcionarios("2 a 10"), "2-10")
        self.assertEqual(cp.faixa_funcionarios(""), "")


class PlanilhaTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_csv_com_mapeamento(self):
        csv = ("Empresa;CNPJ;Contato;E-mail;Cargo;Site;Cidade\n"
               "Padaria Boa;;Joao;joao@padaria.com.br;Dono;padaria.com.br;Campinas\n"
               "Padaria Boa;;Maria;maria@padaria.com.br;Gerente;;Campinas\n"
               ";;;;;;\n").encode("cp1252")
        arq = io.BytesIO(csv)
        arq.name = "evento.csv"
        r = self.client.post("/admin/leads/importar", {"arquivo": arq})
        imp = ImportacaoPlanilha.objects.get()
        self.assertRedirects(r, f"/admin/leads/importar/{imp.id}", fetch_redirect_response=False)
        self.assertEqual(imp.mapa, {"0": "organizacao", "1": "cnpj", "2": "nome", "3": "email", "4": "cargo", "5": "site",
                                    "6": "cidade"})
        tela = self.client.get(f"/admin/leads/importar/{imp.id}")
        self.assertContains(tela, "joao@padaria.com.br")
        with mock.patch("fila.tarefas.enfileirar") as enf:
            r = self.client.post(f"/admin/leads/importar/{imp.id}", {
                **{f"col{i}": v for i, v in imp.mapa.items()}, "nova_etiqueta": "Evento X", "ler_site": "1"})
        self.assertIn("/admin/leads/lista", r["Location"])
        self.assertEqual(Contato.objects.filter(empresa=self.caddi, organizacao="Padaria Boa").count(), 1)
        c = Contato.objects.get(organizacao="Padaria Boa")
        self.assertEqual(set(c.pessoas.values_list("nome", flat=True)), {"Joao", "Maria"})
        self.assertEqual(c.origem, "Planilha: evento.csv")
        self.assertEqual(list(c.etiquetas.values_list("nome", flat=True)), ["Evento X"])
        enf.assert_called_once()  # tem site e não tem e-mail da empresa
        imp.refresh_from_db()
        self.assertEqual(imp.linhas, [])
        self.assertEqual(imp.contagens["empresas_novas"], 1)

    def test_xlsx_e_exige_coluna_chave(self):
        from openpyxl import Workbook

        wb = Workbook()
        wb.active.append(["Qualquer", "Outra"])
        wb.active.append(["x", "y"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "lista.xlsx"
        self.client.post("/admin/leads/importar", {"arquivo": buf})
        imp = ImportacaoPlanilha.objects.get()
        r = self.client.post(f"/admin/leads/importar/{imp.id}", {"col0": "", "col1": "nota"})
        self.assertContains(r, "Indique pelo menos")

    def test_arquivo_invalido(self):
        arq = io.BytesIO(b"x")
        arq.name = "foto.png"
        self.assertContains(self.client.post("/admin/leads/importar", {"arquivo": arq}), "Formato não aceito")


class FormularioTest(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.client.post("/admin/leads/formularios", {"nome": "Site"})
        self.fm = FormularioCaptura.objects.get()

    def test_config_e_envio_publico(self):
        et = Etiqueta.objects.create(empresa=self.caddi, nome="Site")
        self.client.post(f"/admin/leads/formularios/{self.fm.id}", {
            "nome": "Site", "titulo": "Fale com a gente", "campo_nome": "1", "campo_email": "1", "campo_empresa": "1",
            "obrig_nome": "1", "obrig_email": "1", "etiqueta": et.id, "pedir_consentimento": "1", "ativo": "1"})
        self.fm.refresh_from_db()
        self.assertEqual(self.fm.campos, ["nome", "email", "empresa"])
        anon = Client(enforce_csrf_checks=True)
        r = anon.get(f"/f/{self.fm.token}")
        self.assertContains(r, "Fale com a gente")
        self.assertIn("frame-ancestors *", r["Content-Security-Policy"])
        self.assertNotIn("X-Frame-Options", r)
        r = anon.post(f"/f/{self.fm.token}", {"nome": "Bia"})
        self.assertContains(r, "Preencha o campo e-mail", status_code=400)
        self.assertContains(r, 'value="Bia"', status_code=400)  # mantém o que foi digitado
        r = anon.post(f"/f/{self.fm.token}", {"nome": "Bia", "email": "bia@acme.com.br", "empresa": "Acme",
                                              "consentimento": "1"})
        self.assertContains(r, "Obrigado")
        p = Pessoa.objects.get(email="bia@acme.com.br")
        self.assertTrue(p.aceita_marketing)
        self.assertEqual(p.base_legal, "consentimento")
        self.assertEqual(p.organizacao.origem, "Formulário: Site")
        self.assertEqual(p.organizacao.situacao_lead, "novo")
        self.assertTrue(p.etiquetas.filter(id=et.id).exists())
        self.fm.refresh_from_db()
        self.assertEqual(self.fm.recebidos, 1)
        # Isca: robô preenche o campo escondido e nada é gravado
        anon.post(f"/f/{self.fm.token}", {"nome": "Robo", "email": "r@x.com", "site_url": "http://spam"})
        self.assertFalse(Pessoa.objects.filter(nome="Robo").exists())
        # Páginas internas continuam sem iframe
        self.assertEqual(self.client.get("/admin/leads/lista")["X-Frame-Options"], "DENY")

    def test_api_de_outros_sistemas(self):
        c = Client()
        r = c.options(f"/api/leads/formulario/{self.fm.token}")
        self.assertEqual(r["Access-Control-Allow-Origin"], "*")
        r = c.post(f"/api/leads/formulario/{self.fm.token}", json.dumps(
            {"full_name": "Leo", "email": "leo@firma.com.br", "company": "Firma", "phone": "11988887777"}),
            content_type="application/json")
        self.assertEqual(r.json(), {"ok": True})
        p = Pessoa.objects.get(email="leo@firma.com.br")
        self.assertEqual((p.nome, p.celular, p.organizacao.organizacao, p.aceita_marketing), ("Leo", "11988887777", "Firma",
                                                                                             False))
        self.assertEqual(c.post(f"/api/leads/formulario/{self.fm.token}", {"nome": "x", "email": "ruim"}).status_code, 400)
        self.assertEqual(c.post("/api/leads/formulario/naoexiste", {}).status_code, 404)
        self.fm.ativo = False
        self.fm.save()
        self.assertEqual(c.get(f"/f/{self.fm.token}").status_code, 404)

    def test_permissao_de_configurar(self):
        self.client.logout()
        self.vendedor()
        self.login(email="vend@x.com")
        self.assertEqual(self.client.get("/admin/leads/formularios").status_code, 200)
        self.assertNotEqual(self.client.get(f"/admin/leads/formularios/{self.fm.id}").status_code, 200)


class ExtensaoTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def token(self):
        r = self.client.post("/admin/leads/extensao")
        t = r.context["novo"]
        self.assertTrue(t.startswith("crm_"))
        self.assertNotIn(t, self.client.get("/admin/leads/extensao").content.decode())  # aparece só uma vez
        return t

    def test_captura_do_linkedin(self):
        t = self.token()
        api = Client()
        self.assertEqual(api.get("/api/leads/eu", HTTP_AUTHORIZATION="Bearer errado").status_code, 401)
        r = api.get("/api/leads/eu", HTTP_AUTHORIZATION=f"Bearer {t}", HTTP_ORIGIN="chrome-extension://abc")
        self.assertEqual(r.json()["empresa"], self.caddi.nome)
        self.assertEqual(r["Access-Control-Allow-Origin"], "chrome-extension://abc")
        corpo = {"nome": "Paula Souza", "cargo": "Head de Compras", "organizacao": "Mega Ind", "cidade": "Joinville",
                 "linkedin": "https://www.linkedin.com/in/paula-souza", "url": "https://www.linkedin.com/in/paula-souza/",
                 "funcionarios": "201-500 funcionários"}
        r = api.post("/api/leads/captura", json.dumps(corpo), content_type="application/json",
                     HTTP_AUTHORIZATION=f"Bearer {t}")
        self.assertTrue(r.json()["novo"])
        p = Pessoa.objects.get(linkedin="https://www.linkedin.com/in/paula-souza")
        self.assertEqual(p.organizacao.origem, "LinkedIn (extensão)")
        self.assertEqual(p.organizacao.funcionarios, "201-500")
        self.assertEqual(p.dono, self.admin)
        r = api.post("/api/leads/captura", json.dumps(corpo), content_type="application/json",
                     HTTP_AUTHORIZATION=f"Bearer {t}")
        self.assertFalse(r.json()["novo"])
        self.assertEqual(TokenCaptura.objects.get().capturas, 2)
        # Página de busca do LinkedIn não é perfil: recusa em vez de gravar lixo
        busca = {"organizacao": "LinkedIn", "url": "https://www.linkedin.com/search/results/people/?keywords=compras"}
        r = api.post("/api/leads/captura", json.dumps(busca), content_type="application/json",
                     HTTP_AUTHORIZATION=f"Bearer {t}")
        self.assertEqual(r.status_code, 400)
        self.assertIn("não é um perfil", r.json()["erro"])
        self.assertFalse(Contato.objects.filter(organizacao="LinkedIn").exists())
        # Sem a chave, nada; chave revogada, nada
        self.assertEqual(api.post("/api/leads/captura", "{}", content_type="application/json").status_code, 401)
        self.client.post("/admin/leads/extensao", {"revogar": TokenCaptura.objects.get().id})
        self.assertEqual(api.post("/api/leads/captura", json.dumps(corpo), content_type="application/json",
                                  HTTP_AUTHORIZATION=f"Bearer {t}").status_code, 401)

    def test_baixar_extensao(self):
        import zipfile

        r = self.client.get("/admin/leads/extensao/baixar")
        z = zipfile.ZipFile(io.BytesIO(r.content))
        nomes = z.namelist()
        self.assertIn("crm-captura/manifest.json", nomes)
        self.assertEqual(nomes.count("crm-captura/config.js"), 1)
        self.assertIn("http://testserver", z.read("crm-captura/config.js").decode())
        manifest = json.loads(z.read("crm-captura/manifest.json"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertNotIn("host_permissions", manifest)  # só lê a aba quando o usuário clica


@override_settings(CHAVE_COFRE=CHAVE)
class GoogleTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_chave_busca_e_adicionar(self):
        self.assertContains(self.client.get("/admin/leads/google"), "Places API (New)")
        self.client.post("/admin/leads/google", {"acao": "chave", "chave": "AIzaSEGREDO"})
        self.assertEqual(google.chave(self.caddi), "AIzaSEGREDO")
        resposta = {"places": [{"id": "p1", "displayName": {"text": "Clínica Sorriso"}, "formattedAddress": "Rua A, 1 - Campinas",
                                "addressComponents": [{"longText": "Campinas", "types": ["administrative_area_level_2"]},
                                                      {"longText": "São Paulo", "shortText": "SP",
                                                       "types": ["administrative_area_level_1"]}],
                                "nationalPhoneNumber": "(19) 3333-4444", "websiteUri": "https://sorriso.com.br",
                                "primaryTypeDisplayName": {"text": "Dentista"}, "rating": 4.8, "userRatingCount": 120}],
                    "nextPageToken": "pg2"}
        with mock.patch.object(google, "_post", return_value=resposta) as post:
            r = self.client.get("/admin/leads/google?q=dentistas em Campinas")
        self.assertEqual(post.call_args[0][1]["textQuery"], "dentistas em Campinas")
        self.assertContains(r, "Clínica Sorriso")
        self.assertContains(r, "Próximos 20")
        self.assertNotContains(r, "AIzaSEGREDO")
        lugar = r.context["lugares"][0]
        self.assertEqual((lugar["cidade"], lugar["uf"]), ("Campinas", "SP"))
        with mock.patch("fila.tarefas.enfileirar") as enf:
            self.client.post("/admin/leads/google", {"acao": "adicionar", "lugar": [lugar["json"]], "ler_site": "1"})
        c = Contato.objects.get(organizacao="Clínica Sorriso")
        self.assertEqual((c.origem, c.segmento, c.uf, c.site), ("Google Maps", "Dentista", "SP", "https://sorriso.com.br"))
        enf.assert_called_once()

    def test_erro_de_chave(self):
        self.client.post("/admin/leads/google", {"acao": "chave", "chave": "x"})
        with mock.patch.object(google, "_post", side_effect=google.ErroGoogle("O Google recusou a chave.")):
            self.assertContains(self.client.get("/admin/leads/google?q=x"), "O Google recusou a chave.")


class SiteTest(Base):
    HTML = """<html><body><a href="mailto:vendas@acme.com.br">fale</a> contato: diretoria@acme.com.br
      outro@gmail.com logo@2x.png CNPJ 11.222.333/0001-81
      <a href="https://br.linkedin.com/company/acme-sa?trk=x">LinkedIn</a></body></html>"""

    def test_extrair(self):
        x = st.extrair(self.HTML, "acme.com.br")
        self.assertEqual(x["emails"][:2], ["vendas@acme.com.br", "diretoria@acme.com.br"])
        self.assertNotIn("logo@2x.png", x["emails"])
        self.assertEqual(x["cnpjs"], ["11222333000181"])
        self.assertEqual(x["linkedin"], "https://br.linkedin.com/company/acme-sa")

    def test_nao_acessa_rede_interna(self):
        for url in ("http://127.0.0.1/", "http://localhost:8000/", "http://10.0.0.5/", "file:///etc/passwd",
                    "http://169.254.169.254/latest/"):
            with self.assertRaises(st.Bloqueado, msg=url):
                st.baixar(url)

    def test_tarefa_completa_o_lead(self):
        from leads.tarefas import ler_site

        rf("11222333000181", "")
        c = Contato.objects.create(empresa=self.caddi, organizacao="Acme", site="acme.com.br")
        achado = {"emails": ["contato@acme.com.br", "joana@acme.com.br"], "cnpjs": ["11222333000181"],
                  "linkedin": "https://br.linkedin.com/company/acme-sa", "erro": ""}
        with mock.patch.object(st, "ler_site", return_value=achado):
            ler_site(mock.Mock(empresa=self.caddi), contato_id=c.id)
        c.refresh_from_db()
        self.assertEqual(c.email, "joana@acme.com.br")  # prefere o que não é de setor
        self.assertEqual(c.cnpj, "11.222.333/0001-81")
        self.assertEqual(c.linkedin, "https://www.linkedin.com/company/acme-sa")
        self.assertEqual((c.cnae, c.porte), ("6201501", "me"))
        self.assertIn("Outros e-mails no site: contato@acme.com.br", Atividade.objects.get(contato=c).texto)


class ListaLeadsTest(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.a = Contato.objects.create(empresa=self.caddi, organizacao="Lead A", situacao_lead="novo", site="a.com.br",
                                        origem="Google Maps")
        self.b = Contato.objects.create(empresa=self.caddi, organizacao="Lead B", situacao_lead="novo")
        self.cliente = Contato.objects.create(empresa=self.caddi, organizacao="Cliente antigo")
        Pessoa.objects.create(empresa=self.caddi, nome="Pedro", organizacao=self.b, email="pedro@b.com.br")

    def test_lista_e_menu(self):
        r = self.client.get("/admin/leads/lista")
        self.assertContains(r, "Lead A")
        self.assertNotContains(r, "Cliente antigo")
        self.assertContains(r, 'href="/admin/leads/painel"')
        r = self.client.get("/admin/leads/painel")
        self.assertContains(r, "Leads novos")
        self.assertContains(r, "Google Maps")

    def test_acoes_em_lote(self):
        self.client.post("/admin/leads/acao", {"id": [self.a.id], "acao": "situacao", "situacao": "descartado",
                                               "motivo": "Sem perfil"})
        self.a.refresh_from_db()
        self.assertEqual((self.a.situacao_lead, self.a.motivo_descarte), ("descartado", "Sem perfil"))
        self.assertNotContains(self.client.get("/admin/leads/lista"), "Lead A")  # descartados saem da lista padrão
        self.assertContains(self.client.get("/admin/leads/lista?situacao_lead=descartado"), "Lead A")
        self.client.post("/admin/leads/acao", {"id": [self.b.id], "acao": "comercial"})
        from comercial.models import Negocio

        n = Negocio.objects.get(contato=self.b)
        self.assertEqual(n.pessoa.nome, "Pedro")
        self.b.refresh_from_db()
        self.assertEqual(self.b.situacao_lead, "qualificado")
        self.client.post("/admin/leads/acao", {"id": [self.b.id], "acao": "comercial"})
        self.assertEqual(Negocio.objects.filter(contato=self.b).count(), 1)  # não duplica
        self.client.post("/admin/leads/acao", {"id": [self.b.id, self.cliente.id], "acao": "etiqueta",
                                               "nova_etiqueta": "Quente"})
        self.assertTrue(self.b.etiquetas.filter(nome="Quente").exists())
        with mock.patch("fila.tarefas.enfileirar") as enf:
            self.client.post("/admin/leads/acao", {"id": [self.a.id, self.b.id], "acao": "site"})
        enf.assert_called_once()

    def test_outra_empresa_nao_mexe(self):
        from nucleo.models import Empresa

        kolp = Contato.objects.create(empresa=Empresa.objects.get(slug="kolp"), organizacao="K", situacao_lead="novo")
        self.client.post("/admin/leads/acao", {"id": [kolp.id], "acao": "situacao", "situacao": "descartado"})
        kolp.refresh_from_db()
        self.assertEqual(kolp.situacao_lead, "novo")

    def test_vendedor_ve_departamento(self):
        self.client.logout()
        self.vendedor()
        self.login(email="vend@x.com")
        self.assertEqual(self.client.get("/admin/leads/lista").status_code, 200)
        self.assertEqual(self.client.get("/admin/leads/extensao").status_code, 200)
        r = self.client.get("/admin/leads/google")
        self.assertNotContains(r, 'name="chave"')  # chave só para quem configura
