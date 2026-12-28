from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from cadastros.models import Categoria, Cliente
from core.datas import marco_atual
from core.models import Anexo, Auditoria, Configuracao, EnvioAviso
from licencas.models import Licenca

REF = date(2026, 11, 30)
EMAIL = dict(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", LICENCAS_NOTIFICAR_PARA=["interno@caddi.com.br"])


class DatasTest(TestCase):
    def test_marcos(self):
        m = [30, 15, 7, 3, 0]
        casos = {31: None, 30: "30", 20: "30", 15: "15", 10: "15", 7: "7", 5: "7", 3: "3", 1: "3", 0: "0"}
        for dias, esperado in casos.items():
            self.assertEqual(marco_atual(REF + timedelta(days=dias), REF, m), esperado, dias)
        self.assertEqual(marco_atual(REF - timedelta(days=1), REF, m), "vencida:2026-11-30")
        self.assertIsNone(marco_atual(None, REF, m))


def usuario(nome, grupo=None, superuser=False):
    if superuser:
        return User.objects.create_superuser(nome, password="segredo123")
    u = User.objects.create_user(nome, password="segredo123")
    if grupo:
        u.groups.add(Group.objects.get(name=grupo))
    return u


class PermissoesTest(TestCase):
    def setUp(self):
        self.cli = Cliente.objects.create(nome="Monteiro")

    def test_grupos_padrao_existem(self):
        self.assertEqual(set(Group.objects.values_list("name", flat=True)), {"Administradores", "Operação", "Consulta"})

    def test_consulta_so_visualiza(self):
        self.client.force_login(usuario("ana", "Consulta"))
        self.assertEqual(self.client.get(reverse("cadastros:clientes")).status_code, 200)
        self.assertEqual(self.client.get(reverse("cadastros:cliente_novo")).status_code, 403)
        self.assertEqual(self.client.get(reverse("licencas:novo")).status_code, 403)
        self.assertEqual(self.client.get(reverse("core:auditoria")).status_code, 403)
        html = self.client.get(reverse("cadastros:clientes")).content.decode()
        self.assertNotIn("Novo cliente", html)
        self.assertNotIn("Auditoria", html)          # menu esconde o que não pode

    def test_operacao_cadastra_mas_nao_exclui(self):
        self.client.force_login(usuario("beto", "Operação"))
        self.assertEqual(self.client.get(reverse("cadastros:cliente_novo")).status_code, 200)
        self.assertEqual(self.client.post(reverse("cadastros:cliente_excluir", args=[self.cli.pk])).status_code, 403)
        self.assertTrue(Cliente.objects.filter(pk=self.cli.pk).exists())

    def test_login_obrigatorio(self):
        self.assertEqual(self.client.get(reverse("core:inicio")).status_code, 302)


class LoginTest(TestCase):
    def setUp(self):
        cache.clear()
        usuario("jessica", superuser=True)

    def test_bloqueia_apos_tentativas(self):
        for _ in range(5):
            self.client.post(reverse("login"), {"username": "jessica", "password": "errada"})
        r = self.client.post(reverse("login"), {"username": "jessica", "password": "segredo123"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Muitas tentativas")
        cache.clear()
        r = self.client.post(reverse("login"), {"username": "jessica", "password": "segredo123"})
        self.assertEqual(r.status_code, 302)


class AuditoriaTest(TestCase):
    def test_edicao_registra_diferencas(self):
        u = usuario("jessica", superuser=True)
        self.client.force_login(u)
        c = Cliente.objects.create(nome="RF")
        self.client.post(reverse("cadastros:cliente_editar", args=[c.pk]), {"nome": "RF Administração", "ativo": "on"})
        reg = Auditoria.objects.get(acao="alterou")
        self.assertEqual(reg.usuario, u)
        self.assertEqual(reg.cliente, Cliente.objects.get(pk=c.pk))
        self.assertEqual(reg.alteracoes["Nome"], ["RF", "RF Administração"])
        self.assertContains(self.client.get(reverse("core:auditoria")), "RF Administração")


@override_settings(**EMAIL)
class AvisosTest(TestCase):
    def setUp(self):
        self.cli = Cliente.objects.create(nome="Monteiro")
        cat = Categoria.objects.get(nome="Antivírus")
        Licenca.objects.create(cliente=self.cli, tipo=cat, produto="ESET", vencimento=REF + timedelta(days=5))
        Licenca.objects.create(cliente=self.cli, tipo=cat, produto="Renova sozinho", vencimento=REF, avisar=False)

    def test_envio_registra_e_nao_repete(self):
        from core import avisos
        e = avisos.executar(REF)
        self.assertEqual((e.status, e.quantidade), ("ok", 1))
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("Renova sozinho", mail.outbox[0].body)       # avisar=False fica de fora
        self.assertEqual(avisos.executar(REF).status, "nada")

    def test_falha_fica_registrada_e_aparece_no_inicio(self):
        from core import avisos
        with mock.patch("core.avisos.enviar", side_effect=OSError("SMTP recusou")):
            e = avisos.executar(REF)
        self.assertEqual(e.status, EnvioAviso.Status.FALHA)
        self.assertIn("SMTP recusou", e.erro)
        self.assertEqual(avisos.executar(REF).status, "ok")            # nada foi marcado como enviado na falha
        self.client.force_login(usuario("jessica", superuser=True))
        with mock.patch("core.avisos.enviar", side_effect=OSError("SMTP recusou")):
            avisos.executar(REF + timedelta(days=3))
        self.assertContains(self.client.get(reverse("core:inicio")), "último envio de avisos por e-mail falhou")

    def test_destinatarios_da_tela(self):
        from core import avisos
        cfg = Configuracao.atual()
        cfg.destinatarios = "a@caddi.com.br; b@caddi.com.br"
        cfg.save()
        avisos.executar(REF)
        self.assertEqual(mail.outbox[0].to, ["a@caddi.com.br", "b@caddi.com.br"])

    def test_tela_de_avisos(self):
        self.client.force_login(usuario("jessica", superuser=True))
        self.assertEqual(self.client.get(reverse("core:notificacoes")).status_code, 200)
        r = self.client.post(reverse("core:notificacoes"), {"destinatarios": "x@caddi.com.br", "marcos": "15, 30, 7"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Configuracao.atual().lista_marcos(), [30, 15, 7])
        self.client.post(reverse("core:notificacoes_acao", args=["teste"]))
        self.assertEqual(mail.outbox[-1].to, ["x@caddi.com.br"])


class BuscaEAnexosTest(TestCase):
    def setUp(self):
        self.u = usuario("jessica", superuser=True)
        self.client.force_login(self.u)
        self.cli = Cliente.objects.create(nome="Monteiro Contabilidade", codigo="1824")

    def test_busca_global(self):
        Cliente.objects.create(nome="Monteiro Filial")
        r = self.client.get(reverse("core:buscar"), {"q": "monteiro"})
        self.assertContains(r, "Monteiro Filial")
        r = self.client.get(reverse("core:buscar"), {"q": "1824"})        # resultado único → vai direto
        self.assertRedirects(r, self.cli.get_absolute_url())

    def test_anexo_enviar_baixar_remover(self):
        url = reverse("core:anexo_enviar", args=[self._ct(), self.cli.pk])
        arq = SimpleUploadedFile("nota.pdf", b"%PDF-1.4 teste", content_type="application/pdf")
        self.client.post(url, {"arquivo": arq, "descricao": "NF", "next": "/"})
        a = Anexo.objects.get()
        self.assertEqual((a.nome, a.cliente), ("nota.pdf", self.cli))
        r = self.client.get(reverse("core:anexo_baixar", args=[a.pk]))
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 teste")
        self.client.post(reverse("core:anexo_excluir", args=[a.pk]), {"next": "/"})
        self.assertFalse(Anexo.objects.exists())

    def test_anexo_extensao_proibida(self):
        url = reverse("core:anexo_enviar", args=[self._ct(), self.cli.pk])
        self.client.post(url, {"arquivo": SimpleUploadedFile("virus.exe", b"MZ"), "next": "/"})
        self.assertFalse(Anexo.objects.exists())

    def _ct(self):
        from django.contrib.contenttypes.models import ContentType
        return ContentType.objects.get_for_model(Cliente).pk
