import re

from django.test import Client

from nucleo.models import LogAuditoria, Usuario
from painel.tests.test_login import SENHA, Base


def rotulos_menu(html: str) -> list[str]:
    """Itens dos departamentos (sem Favoritos), na ordem em que aparecem."""
    return re.findall(r'data-item><svg[^>]*>.*?</svg>([^<]+)</a>', html, re.S)


def departamentos(html: str) -> list[str]:
    return re.findall(r'data-depto="[a-z]+"[^>]*><svg[^>]*>.*?</svg><span>([^<]+)</span>', html, re.S)


class CascaTest(Base):
    def test_menu_vendedor(self):
        self.vendedor()
        self.login(email="vend@x.com")
        menu = rotulos_menu(self.client.get("/admin").content.decode())
        self.assertEqual(
            menu, ["Leads", "Trazer leads", "Base do CNPJ", "Google Maps", "LinkedIn e páginas", "Importar planilha",
                   "Formulários e integrações", "Painel de leads", "Relatórios", "Contatos", "Novo contato",
                   "Nova oportunidade", "Produtos e serviços", "Meu dia", "Funil de vendas", "Negócios",
                   "Contatos duplicados", "Playbook comercial", "Painel do comercial", "Relatórios",
                   "Gráficos do funil", "Caixa de entrada", "Comentários", "Canais (WhatsApp, Instagram...)",
                   "Sugestões da IA", "Escrever e-mail", "Sincronizar meu e-mail", "Painel de conversas", "Relatórios",
                   "Modelos de proposta", "Produtos e serviços", "Criar proposta", "Consultar propostas",
                   "Painel de propostas", "Relatórios", "Modelos de e-mail", "Cadências", "Minha assinatura de e-mail",
                   "Landing pages", "Leads quentes", "Calendário editorial", "Central de redes sociais",
                   "Nova campanha", "Campanhas de e-mail", "Descadastros", "Retorno das campanhas",
                   "Painel de marketing", "Relatórios", "Minha agenda e e-mail", "Primeiros passos", "Minha conta"]
        )

    def test_menu_admin_e_grupos(self):
        self.login()
        html = self.client.get("/admin").content.decode()
        self.assertIn("Empresas", rotulos_menu(html))
        self.assertEqual(departamentos(html), ["Favoritos", "Leads", "Comercial", "Conversas", "Propostas", "Marketing", "Automações",
                                                "Configurações"])
        self.assertEqual(re.findall(r'<summary>([^<]+)<span', html)[:3], ["Cadastro", "Ações", "Relatórios"])

    def test_menu_com_troca_de_senha_so_mostra_conta(self):
        Usuario.objects.filter(pk=self.admin.pk).update(trocar_senha=True)
        self.login()
        html = self.client.get("/admin/conta?trocar=1").content.decode()
        # Igual ao Next: "Empresas" depende só de superAdmin (Lateral.tsx), por isso continua
        self.assertEqual(rotulos_menu(html), ["Empresas", "Painel de staff", "Tarefas em segundo plano", "Base de CNPJ", "Planos da IA",
                                              "Minha conta"])
        Usuario.objects.filter(pk=self.admin.pk).update(super_admin=False)
        self.login()
        self.assertEqual(rotulos_menu(self.client.get("/admin/conta").content.decode()), ["Minha conta"])
        self.assertContains(self.client.get("/admin/conta"), "Por segurança, defina uma senha nova antes de continuar.")

    def test_item_ativo(self):
        self.login()
        from publico.tests.fabrica import criar_proposta
        p = criar_proposta()
        html = self.client.get(f"/admin/propostas/{p.pk}").content.decode()
        self.assertIn('href="/admin/propostas" class="item on" data-item', html)
        self.assertIn('class="depto on" data-depto="propostas"', html)
        html = self.client.get("/admin/propostas/nova").content.decode()
        self.assertIn('href="/admin/propostas" class="item" data-item', html)
        self.assertIn('href="/admin/propostas/nova" class="item on" data-item', html)

    def test_tema_no_app(self):
        self.login()
        self.client.post("/admin/empresa-ativa", {"slug": "kolp"})
        html = self.client.get("/admin").content.decode()
        self.assertIn('<div class="app" style="--primary:#5C026E;', html)
        self.assertIn('src="/empresas/kolp/logo-claro.png"', html)
        self.assertIn("· KOLP</p>", html)

    def test_conta_troca_senha(self):
        Usuario.objects.filter(pk=self.admin.pk).update(trocar_senha=True)
        outro = Client()
        self.login()
        self.login(outro)
        dados = {"nome": "Admin", "whatsapp": "", "senhaAtual": "errada", "novaSenha": "nova-senha-456", "confirmar": "nova-senha-456"}
        self.assertContains(self.client.post("/admin/conta", dados), "Senha atual incorreta.")
        dados["senhaAtual"] = SENHA
        dados["confirmar"] = "outra-coisa-1"
        self.assertContains(self.client.post("/admin/conta", dados), "A confirmação não confere com a nova senha.")
        dados.update(novaSenha=SENHA, confirmar=SENHA)
        self.assertContains(self.client.post("/admin/conta", dados), "A nova senha precisa ser diferente da atual.")
        dados.update(novaSenha="nova-senha-456", confirmar="nova-senha-456")
        r = self.client.post("/admin/conta", dados)
        self.assertContains(r, "Dados e senha atualizados.")
        # Igual ao Next: a tela volta sem a troca obrigatória
        self.assertNotContains(r, "Por segurança, defina uma senha nova")
        self.assertContains(r, "Trocar senha")
        u = Usuario.objects.get(pk=self.admin.pk)
        self.assertFalse(u.trocar_senha)
        self.assertTrue(u.check_password("nova-senha-456"))
        self.assertEqual(self.client.get("/admin").status_code, 200)  # esta sessão continua
        self.assertRedirects(outro.get("/admin"), "/login", fetch_redirect_response=False)  # a outra caiu
        self.assertTrue(LogAuditoria.objects.filter(acao="TROCAR_SENHA").exists())

    def test_conta_so_dados(self):
        self.login()
        r = self.client.post("/admin/conta", {"nome": "Novo Nome", "whatsapp": "(11) 99999-8888"})
        self.assertContains(r, "Dados atualizados.")
        self.assertEqual(Usuario.objects.get(pk=self.admin.pk).whatsapp, "11999998888")

    def test_sem_permissao_pagina(self):
        self.login()
        self.assertContains(self.client.get("/admin/sem-permissao"), "Acesso não permitido")


class MenuAtivoTest(Base):
    def test_conta_nao_acende_em_contatos(self):
        from painel.context_processors import montar_menu

        from painel.context_processors import itens_visiveis

        ativos = [i["rotulo"] for i in itens_visiveis(self.admin, "/admin/contatos/empresas/x", self.caddi) if i["on"]]
        self.assertEqual(ativos, ["Contatos"])
        # o mais específico vence: duplicados não acende "Contatos" junto
        ativos = [i["rotulo"] for i in itens_visiveis(self.admin, "/admin/contatos/duplicados", self.caddi) if i["on"]]
        self.assertEqual(ativos, ["Contatos duplicados"])
        menu = montar_menu(self.admin, "/admin/contatos/duplicados", self.caddi)
        self.assertEqual([d["chave"] for d in menu["departamentos"] if d["on"]], ["comercial"])


class FavoritosTest(Base):
    def test_padrao_marcar_e_desmarcar(self):
        from painel.context_processors import montar_menu

        self.login()
        fav = lambda: [i["href"] for i in montar_menu(Usuario.objects.get(pk=self.admin.pk), "", self.caddi)["favoritos"]]
        self.assertEqual(fav(), ["/admin/meu-dia", "/admin/comercial", "/admin/propostas/nova", "/admin/propostas"])
        r = self.client.post("/admin/favoritos", {"href": "/admin/catalogo"})
        self.assertEqual(r.json(), {"ok": True, "marcado": True})
        self.client.post("/admin/favoritos", {"href": "/admin/meu-dia"})
        self.assertEqual(fav(), ["/admin/comercial", "/admin/propostas/nova", "/admin/propostas", "/admin/catalogo"])
        # só itens do menu do próprio usuário
        self.assertEqual(self.client.post("/admin/favoritos", {"href": "https://exemplo.com"}).status_code, 404)

    def test_vendedor_nao_fixa_o_que_nao_ve(self):
        self.vendedor()
        self.login(email="vend@x.com")
        self.assertEqual(self.client.post("/admin/favoritos", {"href": "/admin/usuarios"}).status_code, 404)


class PainelDoSetorTest(Base):
    def test_clicar_no_setor_abre_o_painel(self):
        self.login()
        html = self.client.get("/admin").content.decode()
        self.assertIn('href="/admin/comercial/painel" class="depto', html)
        self.assertIn('href="/admin/conversas/painel" class="depto', html)
        self.assertIn('data-depto="config" aria-expanded', html)  # Configurações continua só com o menu
        r = self.client.get("/admin/conversas/painel")
        self.assertContains(r, "Painel · Conversas")
        self.assertContains(r, "Tempo médio de resposta")
        self.assertContains(r, 'class="atalhos-setor"')
        self.assertContains(r, 'href="/admin/conversas/novo"')
