"""Base de módulos: registro, módulo desligado, eventos, equipes e escopo de visibilidade."""

import json

from nucleo.auth import filtro_propostas
from nucleo.eventos import OUVINTES, escutar, publicar
from nucleo.models import Equipe, Usuario
from nucleo.modulos import REGISTRO, contrataveis, ligado
from nucleo.permissoes import MODULOS, PERFIS, escopo_de, sanitizar_permissoes
from painel.tests.test_casca import rotulos_menu
from painel.tests.test_login import SENHA, Base
from propostas.models import Proposta
from publico.tests.fabrica import criar_proposta


class RegistroTest(Base):
    def test_modulos_registrados_e_ordem_das_permissoes(self):
        self.assertIn("propostas", REGISTRO)
        self.assertFalse(REGISTRO["plataforma"].contratavel)
        self.assertIn("propostas", [m.chave for m in contrataveis()])
        chaves = list(MODULOS)
        i = chaves.index("painel")
        self.assertEqual(chaves[i:i + 4], ["painel", "propostas", "modelos", "catalogo"])
        self.assertLess(chaves.index("negocios"), i)
        self.assertTrue(MODULOS["propostas"]["escopo"])

    def test_empresa_nova_ja_tem_propostas(self):
        self.assertEqual(self.caddi.modulos, ["propostas", "comercial", "marketing", "leads", "conversas", "assistente", "automacoes"])
        self.assertTrue(ligado(self.caddi, "propostas"))
        self.assertTrue(ligado(self.caddi, "plataforma"))
        self.assertFalse(ligado(self.caddi, "nao-existe"))


class ModuloDesligadoTest(Base):
    def setUp(self):
        super().setUp()
        self.caddi.modulos = []
        self.caddi.save()
        self.vendedor()
        self.login(email="vend@x.com")

    def test_menu_esconde_o_modulo(self):
        menu = rotulos_menu(self.client.get("/admin/contatos").content.decode())
        self.assertEqual(menu, ["Contatos", "Novo contato", "Meu dia", "Contatos duplicados", "Minha agenda e e-mail",
                                "Primeiros passos", "Minha conta"])

    def test_rotas_do_modulo_bloqueadas(self):
        self.assertRedirects(self.client.get("/admin/propostas"), "/admin/sem-permissao", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/admin"), "/admin/meu-dia", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/admin/comercial"), "/admin/sem-permissao", fetch_redirect_response=False)

    def test_dados_continuam_la(self):
        criar_proposta()
        self.assertEqual(Proposta.objects.count(), 1)


class EventosTest(Base):
    def setUp(self):
        super().setUp()
        self.chamadas = []
        self.addCleanup(OUVINTES.pop, "teste.evento", None)

    def test_ouvinte_roda_so_com_modulo_ligado(self):
        @escutar("teste.evento", modulo="propostas")
        def ouvinte(empresa, valor):
            self.chamadas.append((empresa.slug, valor))

        self.assertEqual(publicar("teste.evento", self.caddi, valor=1), 1)
        self.caddi.modulos = []
        self.assertEqual(publicar("teste.evento", self.caddi, valor=2), 0)
        self.assertEqual(self.chamadas, [("caddi", 1)])

    def test_erro_do_ouvinte_nao_derruba_os_outros(self):
        @escutar("teste.evento", modulo="plataforma")
        def quebra(empresa, **d):
            Equipe.objects.create(empresa=empresa, nome="desfeita")
            raise RuntimeError("falhou")

        @escutar("teste.evento", modulo="plataforma")
        def ok(empresa, **d):
            self.chamadas.append("ok")

        with self.assertLogs("nucleo.eventos", "ERROR"):
            self.assertEqual(publicar("teste.evento", self.caddi), 1)
        self.assertEqual(self.chamadas, ["ok"])
        self.assertFalse(Equipe.objects.filter(nome="desfeita").exists())


class _Req:
    def __init__(self, usuario, empresa):
        self.usuario, self.empresa = usuario, empresa


class EscopoEquipeTest(Base):
    def setUp(self):
        super().setUp()
        self.ana = self.vendedor()
        self.bia = Usuario.objects.create_user("bia@x.com", SENHA, nome="Bia", permissoes=PERFIS["vendedor"]["permissoes"])
        self.caio = Usuario.objects.create_user("caio@x.com", SENHA, nome="Caio", permissoes=PERFIS["vendedor"]["permissoes"])
        time = Equipe.objects.create(empresa=self.caddi, nome="Time A")
        time.membros.add(self.ana, self.bia)
        for autor in (self.ana, self.bia, self.caio):
            criar_proposta(autor=autor)

    def autores(self, usuario):
        q = Proposta.objects.filter(filtro_propostas(_Req(usuario, self.caddi)))
        return sorted(q.values_list("autor__nome", flat=True))

    def test_proprios_equipe_todos(self):
        self.assertEqual(self.autores(self.ana), ["Vend"])
        self.ana.permissoes = {**self.ana.permissoes, "escopo": {"propostas": "equipe"}}
        self.assertEqual(escopo_de(self.ana, "propostas"), "equipe")
        self.assertEqual(self.autores(self.ana), ["Bia", "Vend"])
        self.ana.permissoes = {**self.ana.permissoes, "propostasDeTodos": True}
        self.assertEqual(self.autores(self.ana), ["Bia", "Caio", "Vend"])

    def test_sanitizar_escopo(self):
        p = sanitizar_permissoes({"modulos": {"propostas": {"ver": True}, "modelos": {"ver": True}},
                                  "escopo": {"propostas": "equipe", "modelos": "todos", "catalogo": "todos"}})
        self.assertEqual(p["escopo"], {"propostas": "equipe"})
        p = sanitizar_permissoes({"modulos": {"propostas": {"ver": True}}, "propostasDeTodos": True,
                                  "escopo": {"propostas": "equipe"}})
        self.assertNotIn("escopo", p)
        self.assertNotIn("escopo", sanitizar_permissoes({"escopo": {"propostas": "xyz"}}))

    def test_nao_concede_escopo_maior_que_o_seu(self):
        gerente = Usuario.objects.create_user(
            "g@caddi.com", SENHA, nome="Ger",
            permissoes={**PERFIS["vendedor"]["permissoes"], "modulos": {**PERFIS["vendedor"]["permissoes"]["modulos"],
                        "usuarios": {"ver": True, "criar": True, "editar": True}}, "escopo": {"propostas": "equipe"}})
        gerente.membros.create(empresa=self.caddi)
        self.login(email="g@caddi.com")
        corpo = {"id": self.bia.id, "nome": "Bia", "email": "bia@x.com", "ativo": True, "empresas": [self.caddi.id],
                 "permissoes": {**PERFIS["vendedor"]["permissoes"], "propostasDeTodos": True}}
        self.bia.membros.create(empresa=self.caddi)
        r = self.client.post("/admin/usuarios/salvar", json.dumps(corpo), content_type="application/json")
        self.assertTrue(r.json().get("ok"), r.json())
        self.bia.refresh_from_db()
        self.assertEqual(escopo_de(self.bia, "propostas"), "equipe")


class TelaEmpresasModulosTest(Base):
    def test_super_liga_e_desliga_modulos(self):
        self.login()
        html = self.client.get(f"/admin/empresas?editar={self.caddi.id}").content.decode()
        self.assertIn('name="modulos" value="propostas" checked', html)
        dados = {"id": self.caddi.id, "nome": self.caddi.nome, "slug": self.caddi.slug, "prefixo": self.caddi.prefixo,
                 "dominioPropostas": self.caddi.dominio_propostas, "modulos_form": "1"}
        self.client.post("/admin/empresas", dados)
        self.caddi.refresh_from_db()
        self.assertEqual(self.caddi.modulos, [])
        self.client.post("/admin/empresas", {**dados, "modulos": ["propostas", "inventado"]})
        self.caddi.refresh_from_db()
        self.assertEqual(self.caddi.modulos, ["propostas"])
