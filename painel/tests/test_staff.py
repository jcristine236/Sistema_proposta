"""Painel de staff: só criadores, limites de usuários/empresas/módulos, suspensão e pedido de ampliação."""

import copy
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from nucleo.models import ClientePlataforma, Empresa, Membro, PedidoPlano, Plano, Usuario
from nucleo.permissoes import PERFIS
from nucleo.plataforma import eh_staff, problema_usuario
from painel.tests.test_login import SENHA, Base


class StaffTest(Base):
    def setUp(self):
        super().setUp()
        self.plano = Plano.objects.create(nome="Essencial", max_empresas=1, max_usuarios=2,
                                          modulos=["comercial", "propostas"])
        self.cliente = ClientePlataforma.objects.create(nome="ACME Ltda", plano=self.plano)
        self.caddi.cliente = self.cliente
        self.caddi.save()

    def admin_cliente(self, email="dono@acme.com"):
        p = copy.deepcopy(PERFIS["administrador"]["permissoes"])
        u = Usuario.objects.create_user(email, SENHA, nome="Dono", permissoes=p)
        Membro.objects.create(usuario=u, empresa=self.caddi)
        return u

    def test_so_staff_entra(self):
        self.admin_cliente()
        self.login(email="dono@acme.com")
        for url in ("/admin/staff", "/admin/staff/planos", f"/admin/staff/clientes/{self.cliente.id}"):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        # nem por POST o cliente muda o próprio plano
        self.client.post(f"/admin/staff/clientes/{self.cliente.id}", {"nome": "ACME", "max_usuarios": "999"})
        self.cliente.refresh_from_db()
        self.assertIsNone(self.cliente.max_usuarios)
        self.client.post("/logout")
        self.login()
        self.assertEqual(self.client.get("/admin/staff").status_code, 200)

    def test_staff_emails_restringe_superadmins(self):
        with override_settings(STAFF_EMAILS=["outro@x.com"]):
            self.assertFalse(eh_staff(self.admin))
        with override_settings(STAFF_EMAILS=["admin@propostas.local"]):
            self.assertTrue(eh_staff(self.admin))

    def test_limite_de_usuarios(self):
        self.admin_cliente()
        self.vendedor()  # 2 de 2
        self.assertIn("permite 2 usuário", problema_usuario(None, [self.caddi.id], True))
        self.login(email="dono@acme.com")
        r = self.client.post("/admin/usuarios/salvar", {"nome": "Novo", "email": "novo@acme.com", "ativo": True,
                                                        "empresas": [self.caddi.id], "permissoes": {"modulos": {}}},
                             content_type="application/json")
        self.assertIn("permite 2 usuário", r.json()["erro"])
        self.assertFalse(Usuario.objects.filter(email="novo@acme.com").exists())
        # quem já ocupa a vaga continua podendo ser editado
        dono = Usuario.objects.get(email="vend@x.com")
        self.assertEqual(problema_usuario(dono.id, [self.caddi.id], True), "")

    def test_modulos_fora_do_plano(self):
        from nucleo.plataforma import ajustar_modulos

        ajustar_modulos(self.cliente)
        self.caddi.refresh_from_db()
        self.assertEqual(set(self.caddi.modulos), {"comercial", "propostas"})
        self.login()
        r = self.client.post("/admin/empresas", {"id": self.caddi.id, "nome": "CADDI", "slug": "caddi", "prefixo": "CAD",
                                                 "dominioPropostas": self.caddi.dominio_propostas, "modulos_form": "1",
                                                 "modulos": ["comercial", "marketing"]})
        self.assertContains(r, "não inclui: Marketing")

    def test_limite_de_empresas_ao_vincular(self):
        self.login()
        kolp = Empresa.objects.get(slug="kolp")
        self.client.post(f"/admin/staff/clientes/{self.cliente.id}/vincular", {"empresa": kolp.id})
        kolp.refresh_from_db()
        self.assertIsNone(kolp.cliente)  # plano de 1 empresa, já usada
        self.client.post(f"/admin/staff/clientes/{self.cliente.id}", {"nome": "ACME Ltda", "plano": self.plano.id,
                                                                       "situacao": "ativo", "max_empresas": "2"})
        self.client.post(f"/admin/staff/clientes/{self.cliente.id}/vincular", {"empresa": kolp.id})
        kolp.refresh_from_db()
        self.assertEqual(kolp.cliente, self.cliente)

    def test_suspenso_ou_teste_vencido_perde_acesso(self):
        self.admin_cliente()
        self.cliente.situacao = "teste"
        self.cliente.teste_ate = timezone.localdate() - timedelta(days=1)
        self.cliente.save()
        r = self.login(email="dono@acme.com")
        self.assertIn("sem-empresa", r.headers.get("Location", "") + self.client.get("/admin").headers.get("Location", ""))
        self.cliente.situacao = "ativo"
        self.cliente.save()
        self.assertEqual(self.client.get("/admin").status_code, 200)

    def test_cliente_ve_uso_e_pede_ampliacao(self):
        self.admin_cliente()
        self.login(email="dono@acme.com")
        r = self.client.get("/admin/plano")
        self.assertContains(r, "Essencial")
        self.client.post("/admin/plano", {"texto": "Mais 3 usuários"})
        self.assertTrue(PedidoPlano.objects.filter(cliente=self.cliente, texto="Mais 3 usuários").exists())
        self.client.post("/logout")
        self.login()
        self.assertContains(self.client.get("/admin/staff"), "Mais 3 usuários")

    def test_planos_salva_e_ajusta(self):
        self.login()
        self.client.post("/admin/staff/planos", {"id": self.plano.id, "nome": "Essencial", "max_empresas": "1",
                                                 "max_usuarios": "10", "modulos": ["propostas"], "ativo": "1"})
        self.plano.refresh_from_db()
        self.caddi.refresh_from_db()
        self.assertEqual(self.plano.max_usuarios, 10)
        self.assertEqual(self.caddi.modulos, ["propostas"])
