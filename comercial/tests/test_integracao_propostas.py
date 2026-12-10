"""Comercial ↔ Propostas: proposta gerada do negócio, eventos da proposta movendo o negócio."""

import json
from unittest import mock

from django.test import override_settings

from agenda.models import Tarefa
from comercial import servicos as sv
from comercial.models import Negocio, Status
from contatos.models import Atividade, Contato
from nucleo.models import Empresa
from painel.tests.test_login import Base
from propostas.models import Evento, Modelo, Proposta


def jpost(client, url, corpo):
    return client.post(url, json.dumps(corpo), content_type="application/json")


@override_settings(ALLOW_ANY_HOST=True)
class IntegracaoTest(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.funil = sv.criar_funil(self.caddi, "Vendas", "Vendas e Negociações")
        self.etapas = {e.nome: e for e in self.funil.etapas.all()}
        self.acme = Contato.objects.create(empresa=self.caddi, organizacao="Acme Ltda")
        self.n = Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=self.etapas["Qualificação"],
                                        titulo="Servidor Acme", contato=self.acme, responsavel=self.admin)
        self.m = Modelo.objects.get(empresa=self.caddi, tipo_solucao="servidor-nuvem")

    def dados(self, contato_id=None):
        cliente = {"nome": "Acme Ltda", **({"contatoId": contato_id} if contato_id else {})}
        return {"cliente": cliente, "plano": {"codigo": "avancado"}, "dispositivos": 8, "validade": "2099-12-31",
                "implantacao": 960}

    def gerar(self, url_criar=None, contato_id=None):
        url = url_criar or f"/admin/propostas/nova/{self.m.pk}/criar?negocio={self.n.id}"
        j = jpost(self.client, url, {"dados": self.dados(contato_id or self.acme.id)}).json()
        return Proposta.objects.get(pk=j["id"])

    def decidir(self, p, **corpo):
        with mock.patch("publico.apis.avisar"):
            return jpost(self.client, f"/api/propostas/{p.slug}/decisao", corpo)

    def test_gerar_proposta_abre_formulario_com_cliente(self):
        r = self.client.get(f"/admin/comercial/negocios/{self.n.id}/proposta", follow=True)
        # Vários modelos: a escolha do modelo mantém o negócio no link
        link = f"/admin/propostas/nova/{self.m.pk}?negocio={self.n.id}"
        self.assertContains(r, link)
        r = self.client.get(link)
        self.assertContains(r, "Ligada ao negócio")
        cfg = r.context["config"]
        self.assertIn(f"?negocio={self.n.id}", cfg["urlSalvar"])
        self.assertEqual(cfg["dados"]["cliente"], {"nome": "Acme Ltda", "contatoId": self.acme.id})

    def test_proposta_enviada_move_negocio_e_copia_valor(self):
        p = self.gerar()
        self.assertEqual(p.negocio_id, self.n.id)
        self.n.refresh_from_db()
        self.assertEqual(self.n.proposta_id, p.id)
        self.assertEqual(self.n.etapa.nome, "Proposta enviada")
        self.assertEqual(self.n.valor_mensal, p.valor_mensal)
        # Linha do tempo do negócio e do contato
        self.assertTrue(Atividade.objects.filter(registro_id=self.n.id, titulo=f"Proposta {p.codigo} enviada",
                                                 contato=self.acme).exists())
        # Na página do negócio aparece a proposta
        self.assertContains(self.client.get(f"/admin/comercial/negocios/{self.n.id}"), p.codigo)

    def test_so_avanca(self):
        sv.mover(self.n, self.etapas["Negociação"])
        self.gerar()
        self.n.refresh_from_db()
        self.assertEqual(self.n.etapa.nome, "Negociação")

    def test_liga_ao_unico_negocio_aberto_do_cliente(self):
        p = self.gerar(url_criar=f"/admin/propostas/nova/{self.m.pk}/criar")
        self.assertEqual(p.negocio_id, self.n.id)
        # Com dois negócios abertos não adivinha
        Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=self.etapas["Novo lead"], titulo="Outro",
                               contato=self.acme, responsavel=self.admin)
        p2 = self.gerar(url_criar=f"/admin/propostas/nova/{self.m.pk}/criar")
        self.assertIsNone(p2.negocio_id)

    def test_negocio_de_outra_empresa_ignorado(self):
        kolp = Empresa.objects.get(slug="kolp")
        outro = sv.criar_funil(kolp, "K", "Vendas e Negociações")
        nk = Negocio.objects.create(empresa=kolp, funil=outro, etapa=outro.etapas.first(), titulo="K",
                                    responsavel=self.admin)
        p = self.gerar(url_criar=f"/admin/propostas/nova/{self.m.pk}/criar?negocio={nk.id}")
        self.assertEqual(p.negocio_id, self.n.id)  # caiu no único negócio aberto da Acme na CADDI
        nk.refresh_from_db()
        self.assertIsNone(nk.proposta_id)

    def test_abertura_cria_tarefa_de_ligar(self):
        p = self.gerar()
        Evento.objects.create(proposta=p, tipo="ABERTA")
        t = Tarefa.objects.get(registro_id=self.n.id)
        self.assertIn("abriu a proposta", t.titulo)
        self.assertEqual(t.responsavel, self.admin)
        Evento.objects.create(proposta=p, tipo="ABERTA")  # não duplica
        self.assertEqual(Tarefa.objects.filter(registro_id=self.n.id).count(), 1)

    def test_aceite_marca_ganho(self):
        p = self.gerar()
        r = self.decidir(p, acao="aceitar", nome="João", email="joao@acme.com")
        self.assertEqual(r.status_code, 200)
        self.n.refresh_from_db()
        self.assertEqual((self.n.status, self.n.etapa.nome), (Status.GANHO, "Ganho"))
        self.assertTrue(Atividade.objects.filter(registro_id=self.n.id, titulo__startswith=f"Proposta {p.codigo} aceita").exists())

    def test_recusa_vira_tarefa_e_nao_perde(self):
        p = self.gerar()
        self.decidir(p, acao="recusar", nome="Ana", motivo="Preço acima do esperado")
        self.n.refresh_from_db()
        self.assertEqual(self.n.status, Status.ABERTO)
        t = Tarefa.objects.get(registro_id=self.n.id)
        self.assertIn("Preço acima do esperado", t.titulo)

    def test_comentario_vira_tarefa(self):
        p = self.gerar()
        self.decidir(p, acao="comentar", nome="Ana", email="a@b.com", texto="Tem desconto?")
        self.assertTrue(Tarefa.objects.filter(registro_id=self.n.id, titulo__contains="comentário").exists())
        self.assertTrue(Atividade.objects.filter(registro_id=self.n.id, texto="Tem desconto?").exists())

    def test_sem_comercial_proposta_segue_normal(self):
        self.caddi.modulos = ["propostas"]
        self.caddi.save()
        p = self.gerar()
        self.assertIsNone(p.negocio_id)
        Evento.objects.create(proposta=p, tipo="ABERTA")
        self.assertFalse(Tarefa.objects.exists())
        # mas o contato continua com a linha do tempo
        self.assertTrue(Atividade.objects.filter(contato=self.acme, titulo__startswith="Cliente abriu").exists())
