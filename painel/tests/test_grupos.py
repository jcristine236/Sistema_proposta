"""Grupos: tela, permissões somadas na empresa ativa, sem escalar poder e sem vazar para outra empresa."""

import copy

from nucleo.models import Empresa, Equipe, Membro, Usuario
from nucleo.permissoes import PERFIS, combinar, ler_permissoes, pode
from painel.tests.test_login import SENHA, Base


class GruposTest(Base):
    def setUp(self):
        super().setUp()
        self.vend = self.vendedor()

    def gerente(self, permissoes=None):
        p = copy.deepcopy(permissoes or PERFIS["gerente"]["permissoes"])
        p["modulos"]["usuarios"] = {"ver": True, "editar": True}
        u = Usuario.objects.create_user("ger@x.com", SENHA, nome="Gê", permissoes=p)
        Membro.objects.create(usuario=u, empresa=self.caddi)
        return u

    def test_cria_grupo_com_membros_e_lider(self):
        ger = self.gerente()
        self.login()
        r = self.client.post("/admin/grupos/novo", {"nome": "Vendas SP", "cor": "#ff0000", "membros": [self.vend.id],
                                                    "lider": ger.id})
        self.assertRedirects(r, "/admin/grupos", fetch_redirect_response=False)
        g = Equipe.objects.get(nome="Vendas SP")
        self.assertEqual(g.lider, ger)
        self.assertEqual(set(g.membros.values_list("id", flat=True)), {self.vend.id, ger.id})
        self.assertEqual(g.permissoes, {})
        self.assertContains(self.client.get("/admin/grupos"), "Vendas SP")

    def test_permissoes_do_grupo_somam_so_na_empresa_do_grupo(self):
        self.assertFalse(pode(self.vend, "usuarios", "ver"))
        g = Equipe.objects.create(empresa=self.caddi, nome="RH",
                                  permissoes={"modulos": {"usuarios": {"ver": True}}, "propostasDeTodos": False})
        g.membros.add(self.vend)
        self.login(email="vend@x.com")
        self.assertEqual(self.client.get("/admin/usuarios").status_code, 200)
        # Em outra empresa o grupo não vale
        kolp = Empresa.objects.get(slug="kolp")
        Membro.objects.create(usuario=self.vend, empresa=kolp)
        self.client.cookies["pp_empresa"] = "kolp"
        self.assertNotEqual(self.client.get("/admin/usuarios").status_code, 200)

    def test_escopo_mais_amplo_vence(self):
        p = combinar(ler_permissoes({"modulos": {"negocios": {"ver": True}}, "escopo": {"negocios": "proprios"}}),
                     ler_permissoes({"modulos": {"negocios": {"editar": True}}, "escopo": {"negocios": "equipe"}}))
        self.assertEqual(p["modulos"]["negocios"], {"ver": True, "editar": True})
        self.assertEqual(p["escopo"]["negocios"], "equipe")

    def test_nao_concede_ao_grupo_o_que_nao_tem(self):
        ger = self.gerente()
        self.login(email="ger@x.com")
        self.client.post("/admin/grupos/novo", {"nome": "X", "membros": [self.vend.id], "p:usuarios:excluir": "1",
                                                "p:usuarios:ver": "1", "p:empresa:editar": "1"})
        g = Equipe.objects.get(nome="X")
        self.assertEqual(g.permissoes["modulos"].get("usuarios"), {"ver": True})
        self.assertNotIn("editar", g.permissoes["modulos"].get("empresa", {}))
        self.assertTrue(ger)

    def test_nao_edita_grupo_mais_poderoso(self):
        g = Equipe.objects.create(empresa=self.caddi, nome="Diretoria",
                                  permissoes={"modulos": {"empresa": {"ver": True, "editar": True}}})
        self.gerente()
        self.login(email="ger@x.com")
        r = self.client.post(f"/admin/grupos/{g.id}", {"nome": "Diretoria", "membros": [self.vend.id]})
        self.assertRedirects(r, "/admin/grupos", fetch_redirect_response=False)
        self.assertFalse(g.membros.exists())
        self.client.post(f"/admin/grupos/{g.id}/excluir")
        self.assertTrue(Equipe.objects.filter(id=g.id).exists())

    def test_quem_tem_poder_pelo_grupo_nao_e_gerenciavel_por_quem_tem_menos(self):
        g = Equipe.objects.create(empresa=self.caddi, nome="Admins",
                                  permissoes={"modulos": {"empresa": {"ver": True, "editar": True}}})
        g.membros.add(self.vend)
        self.gerente()
        self.login(email="ger@x.com")
        r = self.client.post("/admin/usuarios/salvar", {"id": self.vend.id, "nome": "Vend", "email": "vend@x.com",
                                                        "ativo": True, "empresas": [self.caddi.id], "senha": "NovaSenha1234"},
                             content_type="application/json")
        self.assertIn("Sem permissão", r.json().get("erro", ""))

    def test_vendedor_nao_abre_grupos(self):
        self.login(email="vend@x.com")
        self.assertNotEqual(self.client.get("/admin/grupos/novo").status_code, 200)

    def test_tela_de_novo_grupo_sem_excluir(self):
        self.login()
        r = self.client.get("/admin/grupos/novo")
        self.assertContains(r, "Novo grupo")
        self.assertNotContains(r, "/excluir")
