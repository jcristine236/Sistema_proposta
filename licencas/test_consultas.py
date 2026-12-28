"""Consulta automática de vencimentos. A rede é simulada com respostas no formato oficial do RDAP."""
import io
import json
import urllib.error
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from cadastros.models import Categoria, Cliente
from core.models import Auditoria

from . import consultas
from .models import Licenca, Renovacao

RDAP_BR = {  # formato do https://rdap.registro.br/domain/<dominio>
    "objectClassName": "domain", "ldhName": "empresa.com.br", "status": ["active"],
    "entities": [{"roles": ["registrant"], "vcardArray": ["vcard", [["version", {}, "text", "4.0"],
                                                                     ["fn", {}, "text", "Empresa Contabil Ltda"]]]}],
    "nameservers": [{"ldhName": "NS1.HOSTGATOR.COM.BR"}, {"ldhName": "ns2.hostgator.com.br"}],
    "events": [{"eventAction": "registration", "eventDate": "2015-03-10T12:00:00Z"},
               {"eventAction": "expiration", "eventDate": "2027-03-10T00:00:00Z"},
               {"eventAction": "last changed", "eventDate": "2026-03-01T00:00:00Z"}],
}
IANA = {"services": [[["com", "net"], ["https://rdap.verisign.com/com/v1/"]], [["org"], ["https://rdap.publicinterestregistry.org/rdap/"]]]}
RDAP_COM = {"ldhName": "GOOGLE.COM", "status": ["client delete prohibited"],
            "entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["fn", {}, "text", "MarkMonitor Inc."]]]}],
            "events": [{"eventAction": "expiration", "eventDate": "2028-09-14T04:00:00Z"}]}


class Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def rede(mapa):
    """Simula urlopen: devolve o JSON da primeira chave contida na URL; levanta HTTPError 404 se nenhuma."""
    def urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        for trecho, corpo in mapa.items():
            if trecho in url:
                if isinstance(corpo, Exception):
                    raise corpo
                return Resposta(json.dumps(corpo).encode())
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    return mock.patch("licencas.consultas.urllib.request.urlopen", side_effect=urlopen)


class ConsultaDominioTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_dominio_br_no_registro_br(self):
        with rede({"rdap.registro.br/domain/empresa.com.br": RDAP_BR}) as m:
            r = consultas.consultar_dominio("https://www.Empresa.com.br/contato")
        self.assertIn("rdap.registro.br", m.call_args[0][0].full_url)
        self.assertEqual(r.vencimento, date(2027, 3, 10))
        self.assertEqual(r.detalhes["titular"], "Empresa Contabil Ltda")
        self.assertEqual(r.detalhes["dns"], ["ns1.hostgator.com.br", "ns2.hostgator.com.br"])
        self.assertEqual(r.fonte, "Registro.br")

    def test_dominio_com_pela_lista_da_iana(self):
        with rede({"data.iana.org": IANA, "rdap.verisign.com/com/v1/domain/google.com": RDAP_COM}):
            r = consultas.consultar_dominio("google.com")
        self.assertEqual((r.vencimento, r.detalhes["registrador"]), (date(2028, 9, 14), "MarkMonitor Inc."))

    def test_erros_amigaveis(self):
        with rede({}):
            with self.assertRaisesMessage(consultas.ErroConsulta, "não encontrado"):
                consultas.consultar_dominio("naoexiste.com.br")
        with rede({"registro.br": urllib.error.URLError("timed out")}):
            with self.assertRaisesMessage(consultas.ErroConsulta, "Não foi possível acessar"):
                consultas.consultar_dominio("empresa.com.br")
        bloqueio = urllib.error.HTTPError("u", 403, "Forbidden", {"Nicbr-Permission-Denied": "1"}, None)
        with rede({"registro.br": bloqueio}):
            with self.assertRaisesMessage(consultas.ErroConsulta, "Registro.br recusou"):
                consultas.consultar_dominio("empresa.com.br")
        with self.assertRaises(consultas.ErroConsulta):
            consultas.normalizar_dominio("sem ponto")


class ConsultaSSLTest(TestCase):
    def test_validade_do_certificado(self):
        sock = mock.MagicMock()
        tls = mock.MagicMock()
        tls.__enter__.return_value.getpeercert.return_value = {
            "notAfter": "Mar 10 12:00:00 2027 GMT",
            "issuer": ((("organizationName", "Let's Encrypt"),),), "subject": ((("commonName", "www.empresa.com.br"),),)}
        with mock.patch("licencas.consultas.socket.create_connection", return_value=sock), \
             mock.patch("ssl.SSLContext.wrap_socket", return_value=tls):
            r = consultas.consultar_ssl("https://www.empresa.com.br/")
        self.assertEqual((r.vencimento, r.detalhes["emissor"]), (date(2027, 3, 10), "Let's Encrypt"))


class AplicarTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_superuser("jessica", password="segredo123")
        self.client.force_login(self.user)
        self.cli = Cliente.objects.create(nome="Contadez")
        self.cat = Categoria.objects.get(nome="Domínio")
        self.lic = Licenca.objects.create(cliente=self.cli, tipo=self.cat, produto="Registro.br", vencimento=date(2026, 3, 10),
                                          consulta_tipo="dominio", consulta_alvo="empresa.com.br")

    def test_renovacao_detectada_da_baixa_sozinha(self):
        with rede({"registro.br": RDAP_BR}):
            consultas.aplicar(self.lic)
        self.lic.refresh_from_db()
        self.assertEqual(self.lic.vencimento, date(2027, 3, 10))
        ren = self.lic.renovacoes.get()
        self.assertEqual((ren.tipo, ren.vencimento_anterior), (Renovacao.Tipo.RENOVACAO, date(2026, 3, 10)))
        self.assertTrue(Auditoria.objects.filter(acao="renovou (automático)", cliente=self.cli).exists())

    def test_data_menor_nao_muda_e_sinaliza(self):
        self.lic.vencimento = date(2028, 1, 1)
        self.lic.save()
        with rede({"registro.br": RDAP_BR}):
            consultas.aplicar(self.lic)
        self.lic.refresh_from_db()
        self.assertEqual(self.lic.vencimento, date(2028, 1, 1))
        self.assertTrue(self.lic.consulta_diverge)
        self.client.post(reverse("licencas:usar_data_consulta", args=[self.lic.pk]))
        self.lic.refresh_from_db()
        self.assertEqual(self.lic.vencimento, date(2027, 3, 10))
        self.assertEqual(self.lic.renovacoes.get().tipo, Renovacao.Tipo.CORRECAO)

    def test_erro_fica_registrado(self):
        with rede({}):
            self.assertIsNone(consultas.aplicar(self.lic))
        self.lic.refresh_from_db()
        self.assertFalse(self.lic.consulta_ok)
        self.assertIn("não encontrado", self.lic.consulta_detalhe["erro"])
        r = self.client.get(reverse("licencas:lista"), {"consulta": "problema", "situacao": "todas"})
        self.assertEqual([l.pk for l in r.context["pagina"]], [self.lic.pk])

    def test_botao_buscar_do_cadastro(self):
        with rede({"registro.br": RDAP_BR}):
            r = self.client.get(reverse("licencas:consulta_previa"), {"tipo": "dominio", "alvo": "empresa.com.br"})
        d = r.json()
        self.assertEqual((d["ok"], d["vencimento"], d["vencimento_br"]), (True, "2027-03-10", "10/03/2027"))
        with rede({}):
            self.assertFalse(self.client.get(reverse("licencas:consulta_previa"), {"tipo": "dominio", "alvo": "x.com.br"}).json()["ok"])

    def test_cadastro_novo_ja_consulta(self):
        with rede({"registro.br": RDAP_BR}):
            self.client.post(reverse("licencas:novo"), {
                "cliente": self.cli.pk, "tipo": self.cat.pk, "produto": "Domínio empresa.com.br", "consulta_tipo": "dominio",
                "consulta_alvo": "empresa.com.br", "avisar": "on", "ativo": "on"})
        nova = Licenca.objects.get(produto="Domínio empresa.com.br")
        self.assertEqual(nova.vencimento, date(2027, 3, 10))
        self.assertFalse(nova.renovacoes.exists())        # cadastro novo: data inicial, não “renovação”

    def test_tela_e_comando_diario(self):
        with rede({"registro.br": RDAP_BR}):
            self.assertEqual(self.client.post(reverse("licencas:consultar", args=[self.lic.pk])).status_code, 302)
        self.assertContains(self.client.get(self.lic.get_absolute_url()), "Consulta automática")
        outro = Licenca.objects.create(cliente=self.cli, tipo=self.cat, produto="x", vencimento=date(2026, 1, 1),
                                       consulta_tipo="dominio", consulta_alvo="outro.com.br")
        saida = io.StringIO()
        with rede({"empresa.com.br": RDAP_BR, "outro.com.br": dict(RDAP_BR, events=[{"eventAction": "expiration", "eventDate": "2026-12-01T00:00:00Z"}])}):
            call_command("consultar_vencimentos", intervalo=0, stdout=saida)
        outro.refresh_from_db()
        self.assertEqual(outro.vencimento, date(2026, 12, 1))
        self.assertIn("RENOVADO", saida.getvalue())

    def test_formulario_exige_endereco(self):
        r = self.client.post(reverse("licencas:editar", args=[self.lic.pk]), {
            "cliente": self.cli.pk, "tipo": self.cat.pk, "produto": "Registro.br", "consulta_tipo": "dominio",
            "consulta_alvo": "", "avisar": "on", "ativo": "on", "vencimento": "2026-03-10"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("consulta_alvo", r.context["form"].errors)


class MigracaoDominiosTest(TestCase):
    def test_extrai_dominio_das_observacoes(self):
        import importlib
        mod = importlib.import_module("licencas.migrations.0005_configurar_consultas_existentes")
        self.assertEqual(mod.extrair("", "Domínio CONTADEZCONTABILIDADE.COM.BR"), "contadezcontabilidade.com.br")
        self.assertEqual(mod.extrair("", "O Domínio está no Painel da Uol\nvanessaabbud.com"), "vanessaabbud.com")
        self.assertEqual(mod.extrair("", "Controle no registro.br"), "")
