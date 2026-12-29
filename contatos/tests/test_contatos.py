"""Contatos: lista, cadastro, perfil, campos personalizados, etiquetas, lixeira, LGPD, duplicados e consultas."""

import json
import shutil
import tempfile
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from contatos import servicos
from contatos.models import Anexo, Atividade, CampoPersonalizado, Contato, Etiqueta, Pessoa
from nucleo.models import Empresa, LogAuditoria, Membro, Usuario
from nucleo.permissoes import PERFIS
from painel.tests.test_login import SENHA, Base
from publico.tests.fabrica import criar_proposta

CNPJ = "11.222.333/0001-81"


class Comum(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def como(self, perfil):
        self.client.logout()
        u = Usuario.objects.create_user(f"{perfil}@x.com", SENHA, nome=perfil, permissoes=PERFIS[perfil]["permissoes"])
        Membro.objects.create(usuario=u, empresa=self.caddi)
        self.login(email=f"{perfil}@x.com")
        return u


class ListaTest(Comum):
    def test_abas_e_busca(self):
        c = Contato.objects.create(empresa=self.caddi, organizacao="Grupo Mofarrej", cnpj=CNPJ, cidade="Campinas")
        Contato.objects.create(empresa=self.caddi, organizacao="Zeta Ltda")
        Pessoa.objects.create(empresa=self.caddi, nome="Ana Souza", organizacao=c, email="ana@m.com")
        r = self.client.get("/admin/contatos")
        self.assertContains(r, "<h1>Contatos</h1>", html=False)
        self.assertContains(r, "Grupo Mofarrej")
        html = self.client.get("/admin/contatos?q=campinas").content.decode()
        self.assertIn("Grupo Mofarrej", html)
        self.assertNotIn("Zeta Ltda", html)
        self.assertIn("Grupo Mofarrej", self.client.get("/admin/contatos?q=333/0001").content.decode())
        self.assertContains(self.client.get("/admin/contatos?aba=pessoas&q=ana"), "Ana Souza")
        self.assertContains(self.client.get("/admin/contatos?q=nada"), "Nenhuma empresa encontrada.")

    def test_outra_empresa_nao_aparece(self):
        Contato.objects.create(empresa=Empresa.objects.get(slug="kolp"), organizacao="Da Kolp")
        self.assertNotContains(self.client.get("/admin/contatos"), "Da Kolp")

    def test_filtro_por_etiqueta(self):
        vip = Etiqueta.objects.create(empresa=self.caddi, nome="VIP", cor="#dc2626")
        a = Contato.objects.create(empresa=self.caddi, organizacao="Alfa")
        Contato.objects.create(empresa=self.caddi, organizacao="Beta")
        a.etiquetas.add(vip)
        html = self.client.get(f"/admin/contatos?etiqueta={vip.id}").content.decode()
        self.assertIn("Alfa", html)
        self.assertNotIn("Beta", html)


class CadastroTest(Comum):
    def test_criar_empresa_vai_para_o_perfil_e_audita(self):
        r = self.client.post("/admin/contatos", {"organizacao": " ACME ", "cnpj": "11222333000181", "email": "a@b.com",
                                                 "responsavel": "Ana"})
        c = Contato.objects.get(organizacao="ACME")
        self.assertRedirects(r, f"/admin/contatos/empresas/{c.id}", fetch_redirect_response=False)
        self.assertEqual((c.cnpj, c.email, c.responsavel, c.dono, c.razao_social), (CNPJ, "a@b.com", "Ana", self.admin, None))
        self.assertTrue(LogAuditoria.objects.filter(acao="CRIAR", entidade="Contato", entidade_id=c.id).exists())

    def test_validacoes(self):
        casos = [({"organizacao": ""}, "Informe o nome da empresa."),
                 ({"organizacao": "X", "email": "ruim"}, "E-mail inválido."),
                 ({"organizacao": "X", "cnpj": "11222333000100"}, "CNPJ inválido."),
                 ({"tipo": "pessoa", "nome": ""}, "Informe o nome da pessoa.")]
        for dados, msg in casos:
            self.assertContains(self.client.post("/admin/contatos", dados), msg)
        self.assertFalse(Contato.objects.filter(organizacao="X").exists())

    def test_cnpj_repetido_avisa_e_permite_mesmo_assim(self):
        Contato.objects.create(empresa=self.caddi, organizacao="Original", cnpj=CNPJ)
        r = self.client.post("/admin/contatos", {"organizacao": "Copia", "cnpj": CNPJ})
        self.assertContains(r, "Já existe uma empresa com este CNPJ: Original.")
        self.assertFalse(Contato.objects.filter(organizacao="Copia").exists())
        self.client.post("/admin/contatos", {"organizacao": "Copia", "cnpj": CNPJ, "mesmo_assim": "1"})
        self.assertTrue(Contato.objects.filter(organizacao="Copia").exists())

    def test_pessoa_repetida_pelo_celular(self):
        Pessoa.objects.create(empresa=self.caddi, nome="Bruno", celular="+55 (11) 98888-7777")
        r = self.client.post("/admin/contatos", {"tipo": "pessoa", "nome": "Bruno 2", "celular": "11988887777"})
        self.assertContains(r, "Já existe uma pessoa com este e-mail ou celular: Bruno.")

    def test_criar_pessoa_dentro_da_empresa_volta_para_ela(self):
        c = Contato.objects.create(empresa=self.caddi, organizacao="Alfa")
        url = f"/admin/contatos/empresas/{c.id}"
        r = self.client.post("/admin/contatos", {"tipo": "pessoa", "nome": "Carla", "organizacao_id": c.id, "voltar": url})
        self.assertRedirects(r, url, fetch_redirect_response=False)
        self.assertEqual(Pessoa.objects.get(nome="Carla").organizacao, c)
        self.assertContains(self.client.get(url), "Carla")

    def test_empresa_de_outra_conta_nao_vincula(self):
        kolp = Contato.objects.create(empresa=Empresa.objects.get(slug="kolp"), organizacao="Kolp Cli")
        self.client.post("/admin/contatos", {"tipo": "pessoa", "nome": "Dani", "organizacao_id": kolp.id})
        self.assertIsNone(Pessoa.objects.get(nome="Dani").organizacao)


class PerfilTest(Comum):
    def setUp(self):
        super().setUp()
        self.c = Contato.objects.create(empresa=self.caddi, organizacao="Alfa")
        self.url = f"/admin/contatos/empresas/{self.c.id}"

    def dados(self, **extra):
        return {"organizacao": "Alfa", "cnpj": "", "cep": "01310100", "uf": "sp", "cidade": "São Paulo", **extra}

    def test_editar_com_campos_etiquetas_dono_e_lgpd(self):
        CampoPersonalizado.objects.create(empresa=self.caddi, entidade="organizacao", chave="funcionarios",
                                          rotulo="Funcionários", tipo="numero")
        CampoPersonalizado.objects.create(empresa=self.caddi, entidade="organizacao", chave="porte", rotulo="Porte",
                                          tipo="select", opcoes=["Pequeno", "Grande"])
        vip = Etiqueta.objects.create(empresa=self.caddi, nome="VIP")
        r = self.client.post(self.url, self.dados(campo_funcionarios="1.250", campo_porte="Grande", etiquetas=[vip.id],
                                                  dono=self.admin.id, aceita_marketing="1", base_legal="consentimento"))
        self.assertContains(r, "Dados salvos.")
        self.c.refresh_from_db()
        self.assertEqual(self.c.campos, {"funcionarios": 1250.0, "porte": "Grande"})
        self.assertEqual((self.c.cep, self.c.uf), ("01310-100", "SP"))
        self.assertEqual(list(self.c.etiquetas.all()), [vip])
        self.assertIsNone(self.c.dono)  # superadmin não é dono de cadastro
        self.assertTrue(self.c.aceita_marketing)
        self.assertIsNotNone(self.c.consentimento_em)
        self.assertEqual(self.c.base_legal, "consentimento")

    def test_campo_obrigatorio_e_opcao_invalida(self):
        CampoPersonalizado.objects.create(empresa=self.caddi, entidade="organizacao", chave="porte", rotulo="Porte",
                                          tipo="select", opcoes=["Pequeno"], obrigatorio=True)
        self.assertContains(self.client.post(self.url, self.dados()), "Preencha o campo Porte.")
        self.assertContains(self.client.post(self.url, self.dados(campo_porte="Gigante")), "Porte: escolha uma das opções.")

    def test_nota_na_linha_do_tempo(self):
        self.client.post(f"{self.url}/nota", {"texto": "Ligou pedindo desconto"})
        a = Atividade.objects.get(contato=self.c)
        self.assertEqual((a.titulo, a.texto, a.autor), ("Nota", "Ligou pedindo desconto", self.admin))
        self.assertContains(self.client.get(self.url), "Ligou pedindo desconto")
        self.client.post(f"/admin/contatos/notas/{a.id}/excluir")
        self.assertFalse(Atividade.objects.exists())

    def test_nota_da_pessoa_aparece_na_empresa(self):
        p = Pessoa.objects.create(empresa=self.caddi, nome="Eva", organizacao=self.c)
        self.client.post(f"/admin/contatos/pessoas/{p.id}/nota", {"texto": "Prefere WhatsApp"})
        self.assertContains(self.client.get(self.url), "Prefere WhatsApp")

    def test_perfil_de_outra_empresa_404(self):
        outro = Contato.objects.create(empresa=Empresa.objects.get(slug="kolp"), organizacao="K")
        self.assertEqual(self.client.get(f"/admin/contatos/empresas/{outro.id}").status_code, 404)
        self.assertEqual(self.client.get("/admin/contatos/xyz/1").status_code, 404)

    def test_propostas_da_empresa(self):
        p = criar_proposta()
        p.contato = self.c
        p.save()
        self.assertContains(self.client.get(self.url), p.codigo)

    def test_leitura_nao_edita(self):
        self.como("leitura")
        r = self.client.get(self.url)
        self.assertContains(r, "<fieldset", html=False)
        self.assertContains(r, " disabled>", html=False)
        self.client.post(self.url, self.dados(organizacao="Hack"))
        self.c.refresh_from_db()
        self.assertEqual(self.c.organizacao, "Alfa")


@override_settings(UPLOAD_DIR=None)
class AnexoTest(Comum):
    def setUp(self):
        super().setUp()
        self.pasta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.pasta, True)
        from pathlib import Path
        self.settings_ctx = override_settings(UPLOAD_DIR=Path(self.pasta))
        self.settings_ctx.enable()
        self.addCleanup(self.settings_ctx.disable)
        self.p = Pessoa.objects.create(empresa=self.caddi, nome="Fabi")

    def test_anexar_baixar_excluir(self):
        url = f"/admin/contatos/pessoas/{self.p.id}"
        arq = SimpleUploadedFile("contrato.pdf", b"%PDF-1.4 teste", content_type="application/pdf")
        self.assertRedirects(self.client.post(f"{url}/anexo", {"arquivo": arq}), url + "#anexos",
                             fetch_redirect_response=False)
        a = Anexo.objects.get()
        r = self.client.get(f"/admin/contatos/anexos/{a.id}")
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 teste")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual(r["Content-Type"], "application/octet-stream")
        # não fica acessível pela rota pública de imagens
        self.assertEqual(self.client.get(f"/uploads/{a.arquivo}").status_code, 404)
        self.client.post(f"/admin/contatos/anexos/{a.id}/excluir")
        self.assertFalse(Anexo.objects.exists())

    def test_anexo_de_outra_empresa(self):
        kolp = Empresa.objects.get(slug="kolp")
        a = Anexo.objects.create(empresa=kolp, arquivo="x" * 32, nome="x", mime="a", tamanho=1)
        self.assertEqual(self.client.get(f"/admin/contatos/anexos/{a.id}").status_code, 404)


class LixeiraTest(Comum):
    def test_excluir_restaurar_apagar(self):
        c = Contato.objects.create(empresa=self.caddi, organizacao="Some")
        url = f"/admin/contatos/empresas/{c.id}"
        self.client.post(f"{url}/excluir")
        c.refresh_from_db()
        self.assertIsNotNone(c.excluido_em)
        self.assertNotContains(self.client.get("/admin/contatos"), "Some</a>")
        self.assertContains(self.client.get("/admin/contatos?aba=lixeira"), "Some")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.post(f"{url}/restaurar")
        c.refresh_from_db()
        self.assertIsNone(c.excluido_em)
        self.client.post(f"{url}/apagar")  # fora da lixeira não apaga
        self.assertTrue(Contato.objects.filter(id=c.id).exists())
        self.client.post(f"{url}/excluir")
        self.client.post(f"{url}/apagar")
        self.assertFalse(Contato.objects.filter(id=c.id).exists())

    def test_vendedor_nao_exclui(self):
        c = Contato.objects.create(empresa=self.caddi, organizacao="Fica")
        self.como("vendedor")
        self.client.post(f"/admin/contatos/empresas/{c.id}/excluir")
        c.refresh_from_db()
        self.assertIsNone(c.excluido_em)

    def test_esvaziar_lixeira_apos_30_dias(self):
        velho = Contato.objects.create(empresa=self.caddi, organizacao="Velho", excluido_em=timezone.now() - timedelta(days=31))
        novo = Pessoa.objects.create(empresa=self.caddi, nome="Novo", excluido_em=timezone.now() - timedelta(days=2))
        self.assertEqual(servicos.esvaziar_lixeira(), 1)
        self.assertFalse(Contato.objects.filter(id=velho.id).exists())
        self.assertTrue(Pessoa.objects.filter(id=novo.id).exists())


class LgpdTest(Comum):
    def test_exportar_dados(self):
        c = Contato.objects.create(empresa=self.caddi, organizacao="Alfa")
        p = Pessoa.objects.create(empresa=self.caddi, nome="Gil", email="gil@a.com", organizacao=c)
        servicos.registrar_atividade(self.caddi, pessoa_id=p.id, titulo="Nota", texto="oi")
        r = self.client.get(f"/admin/contatos/pessoas/{p.id}/exportar")
        dados = json.loads(r.content)
        self.assertEqual((dados["nome"], dados["email"], dados["empresa"]), ("Gil", "gil@a.com", "Alfa"))
        self.assertEqual(dados["linhaDoTempo"][0]["texto"], "oi")
        self.assertTrue(LogAuditoria.objects.filter(acao="EXPORTAR", entidade_id=p.id).exists())


class DuplicadosTest(Comum):
    def test_encontra_e_mescla(self):
        c1 = Contato.objects.create(empresa=self.caddi, organizacao="Alfa", cnpj=CNPJ)
        c2 = Contato.objects.create(empresa=self.caddi, organizacao="Alfa SA", cnpj="11222333000181", cidade="Rio")
        a = Pessoa.objects.create(empresa=self.caddi, nome="Hugo", email="h@a.com", organizacao=c2)
        b = Pessoa.objects.create(empresa=self.caddi, nome="Hugo B", email="H@A.com", celular="11999990000")
        prop = criar_proposta()
        prop.contato = c2
        prop.save()
        servicos.registrar_atividade(self.caddi, contato_id=c2.id, titulo="Nota")
        grupos = servicos.duplicados(self.caddi)
        self.assertEqual([[x.id for x in g] for g in grupos["pessoas"]], [[a.id, b.id]])
        self.assertEqual(len(grupos["empresas"]), 1)
        self.assertContains(self.client.get("/admin/contatos/duplicados"), "Hugo B")

        self.client.post("/admin/contatos/mesclar", {"tipo": "empresas", "ids": [c1.id, c2.id], "principal": c1.id})
        self.assertFalse(Contato.objects.filter(id=c2.id).exists())
        c1.refresh_from_db()
        a.refresh_from_db()
        prop.refresh_from_db()
        self.assertEqual((c1.cidade, a.organizacao, prop.contato), ("Rio", c1, c1))
        self.assertEqual(Atividade.objects.get().contato, c1)

        self.client.post("/admin/contatos/mesclar", {"tipo": "pessoas", "ids": [a.id, b.id], "principal": a.id})
        a.refresh_from_db()
        self.assertEqual(a.celular, "11999990000")
        self.assertFalse(Pessoa.objects.filter(id=b.id).exists())


class ConfigurarTest(Comum):
    def test_criar_campo_e_etiqueta(self):
        self.client.post("/admin/contatos/configurar/campo", {"entidade": "pessoa", "tipo": "select", "rotulo": "Time do coração",
                                                              "opcoes": "Azul\nVerde\nazul"})
        c = CampoPersonalizado.objects.get()
        self.assertEqual((c.chave, c.opcoes), ("time_do_coracao", ["Azul", "Verde"]))
        r = self.client.post("/admin/contatos/configurar/campo", {"entidade": "pessoa", "tipo": "multi", "rotulo": "X"})
        self.assertContains(r, "Informe as opções da lista")
        self.client.post("/admin/contatos/configurar/etiqueta", {"nome": "Quente", "cor": "#dc2626"})
        self.client.post("/admin/contatos/configurar/etiqueta", {"nome": "Morno", "cor": "javascript:x"})
        self.assertEqual(sorted(Etiqueta.objects.values_list("nome", "cor")), [("Morno", "#2563eb"), ("Quente", "#dc2626")])
        self.assertContains(self.client.post("/admin/contatos/configurar/etiqueta", {"nome": "quente"}), "Já existe")
        self.assertContains(self.client.get("/admin/contatos/configurar"), "Time do coração")

    def test_mover_e_desativar(self):
        a = CampoPersonalizado.objects.create(empresa=self.caddi, entidade="pessoa", chave="a", rotulo="A", ordem=0)
        b = CampoPersonalizado.objects.create(empresa=self.caddi, entidade="pessoa", chave="b", rotulo="B", ordem=1)
        self.client.post(f"/admin/contatos/configurar/campo/{b.id}/mover", {"direcao": "cima"})
        self.assertEqual(list(CampoPersonalizado.objects.values_list("chave", flat=True)), ["b", "a"])
        self.client.post(f"/admin/contatos/configurar/campo/{a.id}/alternar")
        a.refresh_from_db()
        self.assertFalse(a.ativo)

    def test_vendedor_nao_configura(self):
        self.como("vendedor")
        self.assertRedirects(self.client.get("/admin/contatos/configurar"), "/admin/sem-permissao",
                             fetch_redirect_response=False)


def _resposta(corpo):
    r = mock.MagicMock()
    r.read.return_value = json.dumps(corpo).encode()
    r.__enter__.return_value = r
    return r


class ConsultaTest(Comum):
    def setUp(self):
        super().setUp()
        cache.clear()

    def test_cnpj(self):
        corpo = {"razao_social": "ACME COMERCIO LTDA", "nome_fantasia": "ACME", "cep": "01310100", "municipio": "SAO PAULO",
                 "uf": "SP", "descricao_situacao_cadastral": "ATIVA", "logradouro": "PAULISTA",
                 "descricao_tipo_de_logradouro": "AVENIDA"}
        with mock.patch("contatos.views.consulta.urllib.request.urlopen", return_value=_resposta(corpo)) as m:
            r = self.client.get("/admin/contatos/consulta/cnpj?cnpj=11.222.333/0001-81")
            self.client.get("/admin/contatos/consulta/cnpj?cnpj=11222333000181")  # cache
        self.assertEqual(m.call_count, 1)
        j = r.json()
        self.assertEqual((j["organizacao"], j["cep"], j["cidade"], j["endereco"]), ("Acme", "01310-100", "Sao Paulo", "Avenida Paulista"))

    def test_cnpj_completo_e_socios(self):
        corpo = {"razao_social": "ACME COMERCIO LTDA", "nome_fantasia": "ACME", "cep": "01310100", "municipio": "SAO PAULO",
                 "uf": "SP", "descricao_situacao_cadastral": "ATIVA", "logradouro": "PAULISTA", "numero": "1000",
                 "bairro": "BELA VISTA", "ddd_telefone_1": "1133334444", "email": "CONTATO@ACME.COM",
                 "cnae_fiscal": 6201501, "codigo_natureza_juridica": 2062, "codigo_porte": 3, "opcao_pelo_mei": False,
                 "capital_social": 50000, "data_inicio_atividade": "2015-03-02", "porte": "EMPRESA DE PEQUENO PORTE",
                 "qsa": [{"nome_socio": "MARIA SILVA", "qualificacao_socio": "Sócio-Administrador"}]}
        with mock.patch("contatos.views.consulta.urllib.request.urlopen", return_value=_resposta(corpo)):
            j = self.client.get("/admin/contatos/consulta/cnpj?cnpj=11222333000181").json()
        self.assertEqual((j["telefone"], j["email"], j["numero"], j["bairro"]), ("1133334444", "contato@acme.com", "1000",
                                                                                  "Bela Vista"))
        self.assertEqual((j["cnae"], j["natureza"], j["porte"], j["abertura"]), ("6201501", "2062", "epp", "2015-03-02"))
        self.assertEqual(j["socios"], [{"nome": "Maria Silva", "cargo": "Sócio-Administrador"}])
        # O cadastro guarda tudo e, se marcado, cria os sócios como pessoas
        self.client.post("/admin/contatos?aba=empresas", {
            "tipo": "empresa", "cnpj": "11222333000181", "organizacao": "Acme", "razaoSocial": "Acme Comercio Ltda",
            "telefone": "1133334444", "cep": "01310100", "endereco": "Avenida Paulista", "numero": "1000",
            "bairro": "Bela Vista", "cidade": "Sao Paulo", "uf": "SP", "cnae": "6201501", "natureza": "2062",
            "porte": "epp", "capital_social": "50000.00", "abertura": "2015-03-02", "com_socios": "1",
            "socios": "Maria Silva|Sócio-Administrador"})
        c = Contato.objects.get(organizacao="Acme")
        self.assertEqual((c.cep, c.numero, c.uf, c.porte, c.cnae, str(c.abertura)),
                         ("01310-100", "1000", "SP", "epp", "6201501", "2015-03-02"))
        self.assertEqual(list(c.pessoas.values_list("nome", "cargo")), [("Maria Silva", "Sócio-Administrador")])

    def test_endereco_da_pessoa(self):
        self.client.post("/admin/contatos?aba=pessoas", {"tipo": "pessoa", "nome": "João", "cep": "01310100",
                                                         "cidade": "São Paulo", "uf": "sp"})
        p = Pessoa.objects.get(nome="João")
        self.assertEqual((p.cep, p.cidade, p.uf), ("01310-100", "São Paulo", "SP"))
        r = self.client.get(f"/admin/contatos/pessoas/{p.id}")
        self.assertContains(r, "Endereço <span class=\"muted\">(opcional)</span>")
        self.assertContains(r, 'value="01310-100"')
        self.client.post("/admin/contatos?aba=pessoas", {"tipo": "pessoa", "nome": "Ana", "cep": "123"})
        self.assertFalse(Pessoa.objects.filter(nome="Ana").exists())

    def test_cnpj_invalido_e_falha(self):
        self.assertEqual(self.client.get("/admin/contatos/consulta/cnpj?cnpj=123").status_code, 400)
        import urllib.error
        with mock.patch("contatos.views.consulta.urllib.request.urlopen", side_effect=urllib.error.URLError("x")):
            with self.assertLogs("contatos.views.consulta", "WARNING"):
                r = self.client.get("/admin/contatos/consulta/cep?cep=01310-100")
        self.assertEqual(r.status_code, 502)

    def test_sem_login(self):
        self.client.logout()
        self.assertEqual(self.client.get("/admin/contatos/consulta/cep?cep=01310100").status_code, 403)
