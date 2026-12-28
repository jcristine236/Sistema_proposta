from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from cadastros.models import Categoria, Cliente, Contato
from core.datas import hoje
from estoque.models import Chave, Produto
from licencas.models import Licenca


class PainelClienteTest(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("jessica", password="segredo123"))
        self.caddi = Cliente.objects.create(nome="CADDI")
        self.cat = Categoria.objects.get(nome="Microsoft 365 / Office")
        Licenca.objects.create(cliente=self.caddi, tipo=self.cat, produto="Microsoft 365 Business",
                               vencimento=hoje() - timedelta(days=2))
        p = Produto.objects.create(nome="Office 2021", tipo=self.cat)
        Chave.objects.create(cliente=self.caddi, produto=p, chave="AAA-111")

    def test_caddi_e_um_cliente_com_todas_as_abas(self):
        url = self.caddi.get_absolute_url()
        for aba, texto in [("resumo", "Dados do cliente"), ("vencimentos", "Microsoft 365 Business"),
                           ("licencas", "AAA-111"), ("dispositivos", "Novo dispositivo"), ("historico", "Histórico do cliente")]:
            r = self.client.get(url, {"aba": aba})
            self.assertContains(r, texto, msg_prefix=aba)
        r = self.client.get(url)
        self.assertContains(r, "Vencidos")                          # cartão do resumo vindo do módulo Vencimentos
        self.assertContains(r, "licenças sem uso")                  # e do módulo Licenças

    def test_lista_com_indicadores_e_ordem(self):
        outro = Cliente.objects.create(nome="AAA Sem nada")
        r = self.client.get(reverse("cadastros:clientes"), {"ordem": "pendencias"})
        nomes = [c.nome for c in r.context["clientes"]]
        self.assertEqual(nomes[0], "CADDI")
        self.assertIn(outro.nome, nomes)
        self.assertEqual(r.context["clientes"][0].ind["vencidas"], 1)

    def test_contatos(self):
        self.client.post(reverse("cadastros:contato_novo", args=[self.caddi.pk]),
                         {"nome": "Jéssica", "email": "j@caddi.com.br", "principal": "on"})
        ct = Contato.objects.get()
        self.assertContains(self.client.get(self.caddi.get_absolute_url()), "j@caddi.com.br")
        self.client.post(reverse("cadastros:contato_excluir", args=[ct.pk]))
        self.assertFalse(Contato.objects.exists())

    def test_nao_exclui_cliente_com_dados(self):
        self.client.post(reverse("cadastros:cliente_excluir", args=[self.caddi.pk]))
        self.assertTrue(Cliente.objects.filter(pk=self.caddi.pk).exists())
        vazio = Cliente.objects.create(nome="Vazio")
        self.client.post(reverse("cadastros:cliente_excluir", args=[vazio.pk]))
        self.assertFalse(Cliente.objects.filter(pk=vazio.pk).exists())

    def test_categoria_em_uso_nao_exclui(self):
        self.client.post(reverse("cadastros:categoria_excluir", args=[self.cat.pk]))
        self.assertTrue(Categoria.objects.filter(pk=self.cat.pk).exists())
        r = self.client.get(reverse("cadastros:categorias"))
        self.assertContains(r, "vencimentos")
