"""Fila de tarefas: enfileirar, executar, novas tentativas, chave única, periódicas, tela."""

from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from fila import tarefas as reg
from fila import trabalhador as tb
from fila.models import Estado, Periodica, Trabalho
from nucleo.models import Empresa
from painel.tests.test_login import Base
from publico.tests.fabrica import semear

CHAMADAS = []


@reg.tarefa("teste.ok")
def _ok(trabalho, x=0):
    CHAMADAS.append(x)
    return {"dobro": x * 2}


@reg.tarefa("teste.erro", max_tentativas=2)
def _erro(trabalho):
    raise RuntimeError("caiu")


@reg.tarefa("teste.desiste")
def _desiste(trabalho):
    raise reg.Desistir("registro apagado")


@reg.tarefa("teste.modulo", modulo="comercial")
def _do_modulo(trabalho):
    CHAMADAS.append("modulo")


def sem_periodicas():
    """As periódicas reais (limpeza) não entram na contagem dos testes."""
    for nome in reg.periodicas():
        Periodica.objects.update_or_create(nome=nome, defaults={"ultima": timezone.now()})


class FilaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        semear()

    def setUp(self):
        CHAMADAS.clear()
        sem_periodicas()

    def test_executa_e_guarda_resultado(self):
        t = reg.enfileirar("teste.ok", x=21)
        self.assertEqual(tb.ciclo(), 1)
        t.refresh_from_db()
        self.assertEqual((t.estado, t.resultado, t.tentativas), (Estado.FEITO, {"dobro": 42}, 1))
        self.assertEqual(CHAMADAS, [21])

    def test_agendado_para_depois_espera(self):
        reg.enfileirar("teste.ok", executar_em=timezone.now() + timedelta(hours=1))
        self.assertEqual(tb.ciclo(), 0)

    def test_falha_tenta_de_novo_com_espera_e_desiste_no_limite(self):
        t = reg.enfileirar("teste.erro")
        tb.ciclo()
        t.refresh_from_db()
        self.assertEqual(t.estado, Estado.PENDENTE)
        self.assertIn("caiu", t.erro)
        self.assertGreater(t.executar_em, timezone.now())
        Trabalho.objects.filter(pk=t.pk).update(executar_em=timezone.now())
        tb.ciclo()
        t.refresh_from_db()
        self.assertEqual(t.estado, Estado.FALHOU)

    def test_desistir_nao_tenta_de_novo(self):
        t = reg.enfileirar("teste.desiste")
        tb.ciclo()
        t.refresh_from_db()
        self.assertEqual((t.estado, t.erro), (Estado.FALHOU, "registro apagado"))

    def test_chave_evita_duplicar(self):
        a = reg.enfileirar("teste.ok", chave="x:1")
        b = reg.enfileirar("teste.ok", chave="x:1")
        self.assertEqual(a.pk, b.pk)
        tb.ciclo()
        c = reg.enfileirar("teste.ok", chave="x:1")  # a primeira terminou: pode de novo
        self.assertNotEqual(a.pk, c.pk)

    def test_tarefa_desconhecida(self):
        with self.assertRaises(ValueError):
            reg.enfileirar("nao.existe")

    def test_modulo_desligado_cancela(self):
        caddi = Empresa.objects.get(slug="caddi")
        caddi.modulos = ["contatos"]
        caddi.save()
        t = reg.enfileirar("teste.modulo", empresa=caddi)
        tb.ciclo()
        t.refresh_from_db()
        self.assertEqual(t.estado, Estado.CANCELADO)
        self.assertEqual(CHAMADAS, [])

    def test_destrava_trabalho_preso(self):
        t = reg.enfileirar("teste.ok")
        Trabalho.objects.filter(pk=t.pk).update(estado=Estado.EXECUTANDO,
                                                iniciado_em=timezone.now() - timedelta(hours=1))
        tb.ciclo()
        t.refresh_from_db()
        self.assertEqual(t.estado, Estado.FEITO)

    def test_periodica_roda_no_intervalo(self):
        Periodica.objects.all().delete()
        tb.agendar_periodicas()
        self.assertTrue(Trabalho.objects.filter(nome="fila.limpar").exists())
        self.assertEqual(tb.agendar_periodicas(), 0)  # ainda não venceu
        Periodica.objects.filter(nome="fila.limpar").update(ultima=timezone.now() - timedelta(days=2))
        tb.ciclo()
        self.assertTrue(Trabalho.objects.filter(nome="fila.limpar", estado=Estado.FEITO).exists())

    def test_limpa_concluidos_antigos(self):
        t = reg.enfileirar("teste.ok")
        tb.ciclo()
        Trabalho.objects.filter(pk=t.pk).update(concluido_em=timezone.now() - timedelta(days=40))
        self.assertEqual(tb.limpar(), 1)

    def test_comando_uma_vez(self):
        reg.enfileirar("teste.ok", x=1)
        saida = StringIO()
        call_command("trabalhador", "--uma-vez", stdout=saida)
        self.assertIn("trabalho(s) executado(s)", saida.getvalue())
        self.assertEqual(CHAMADAS, [1])


class TelaFilaTest(Base):
    def test_super_admin_ve_e_reenfileira(self):
        sem_periodicas()
        self.login()
        t = reg.enfileirar("teste.desiste")
        tb.ciclo()
        self.assertContains(self.client.get("/admin/sistema/fila?estado=falhou"), "teste.desiste")
        self.client.post(f"/admin/sistema/fila/{t.id}/tentar")
        t.refresh_from_db()
        self.assertEqual((t.estado, t.tentativas), (Estado.PENDENTE, 0))

    def test_vendedor_nao_ve(self):
        self.vendedor()
        self.login(email="vend@x.com")
        self.assertRedirects(self.client.get("/admin/sistema/fila"), "/admin/sem-permissao",
                             fetch_redirect_response=False)
