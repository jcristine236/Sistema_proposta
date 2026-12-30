from integracoes.models import ContaEmail
from nucleo.models import Empresa
from painel.tests.test_login import Base


class PrimeirosPassosTest(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def chaves(self, r):
        return [p["chave"] for p in r.context["passos"]]

    def test_lista_segue_modulos_e_permissoes(self):
        Empresa.objects.filter(pk=self.caddi.pk).update(modulos=["comercial"])
        r = self.client.get("/admin/primeiros-passos")
        ch = self.chaves(r)
        self.assertIn("empresa", ch)
        self.assertIn("funil", ch)
        self.assertNotIn("assinatura", ch)  # marketing desligado
        self.assertNotIn("whatsapp", ch)
        # vendedor não configura empresa nem funil, mas liga o próprio e-mail
        self.vendedor()
        self.client.post("/admin/sair")
        self.login(email="vend@x.com")
        ch = self.chaves(self.client.get("/admin/primeiros-passos"))
        self.assertNotIn("empresa", ch)
        self.assertNotIn("funil", ch)
        self.assertIn("caixa", ch)

    def test_automatico_marcar_pular_e_desfazer(self):
        r = self.client.get("/admin/primeiros-passos")
        sit = {p["chave"]: p["situacao"] for p in r.context["passos"]}
        self.assertEqual(sit["caixa"], "pendente")
        ContaEmail.objects.create(empresa=self.caddi, usuario=self.admin, email="a@x.com", login="a@x.com",
                                  smtp_host="smtp.x.com")
        sit = {p["chave"]: p["situacao"] for p in self.client.get("/admin/primeiros-passos").context["passos"]}
        self.assertEqual(sit["caixa"], "feito")
        # passo sem checagem automática: "Já fiz"
        self.client.post("/admin/primeiros-passos/marcar", {"chave": "funil", "acao": "feito"})
        self.client.post("/admin/primeiros-passos/marcar", {"chave": "whatsapp", "acao": "pular"})
        self.caddi.refresh_from_db()
        self.assertEqual(self.caddi.primeiros_passos["marcados"], {"funil": "feito", "whatsapp": "pulado"})
        self.client.post("/admin/primeiros-passos/marcar", {"chave": "funil", "acao": "desfazer"})
        self.caddi.refresh_from_db()
        self.assertNotIn("funil", self.caddi.primeiros_passos["marcados"])
        # passo pessoal fica com o id do usuário
        self.client.post("/admin/primeiros-passos/marcar", {"chave": "calendario", "acao": "pular"})
        self.caddi.refresh_from_db()
        self.assertIn(f"calendario:{self.admin.id}", self.caddi.primeiros_passos["marcados"])
        # passo que não existe ou não é do usuário
        self.assertEqual(self.client.post("/admin/primeiros-passos/marcar", {"chave": "xyz", "acao": "feito"})
                         .status_code, 404)

    def test_cartao_no_inicio_e_esconder(self):
        self.assertContains(self.client.get("/admin"), "Primeiros passos")
        r = self.client.post("/admin/primeiros-passos/ocultar", {"voltar": "https://mal.com"})
        self.assertEqual(r["Location"], "/admin")
        self.assertNotContains(self.client.get("/admin"), "pp-cartao")
        self.assertContains(self.client.get("/admin/primeiros-passos"), "Mostrar no Início")
        self.client.post("/admin/primeiros-passos/ocultar", {"mostrar": "1"})
        self.assertContains(self.client.get("/admin"), "pp-cartao")

    def test_some_quando_tudo_pronto(self):
        r = self.client.get("/admin/primeiros-passos")
        marcados = {(f"{p['chave']}:{self.admin.id}" if p["pessoal"] else p["chave"]): "pulado"
                    for p in r.context["passos"]}
        Empresa.objects.filter(pk=self.caddi.pk).update(primeiros_passos={"marcados": marcados})
        self.assertNotContains(self.client.get("/admin"), "pp-cartao")
