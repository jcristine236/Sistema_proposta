"""Relatórios por setor: lista com resumo, relatório completo, filtros, exportação e permissões."""

import io
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from comercial import servicos as sv
from comercial.models import ItemNegocio, Negocio, Status
from contatos.models import Contato
from nucleo import relatorios as rel
from painel.tests.test_login import Base


class RelatoriosTest(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.funil = sv.criar_funil(self.caddi, "Vendas", "Vendas e Negociações")
        etapas = list(self.funil.etapas.all())
        agora = timezone.now()
        self.ganho = Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=etapas[-2], titulo="Ganho ACME",
                                            responsavel=self.admin, status=Status.GANHO, fechado_em=agora,
                                            valor_mensal=Decimal("1000"), valor_unico=Decimal("500"), origem="Indicação")
        ItemNegocio.objects.create(negocio=self.ganho, nome="Suporte", preco=Decimal("1000"))
        Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=etapas[0], titulo="Perdido", responsavel=self.admin,
                               status=Status.PERDIDO, fechado_em=agora, valor_mensal=Decimal("300"), motivo_perda="Preço")
        Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=etapas[1], titulo="Aberto", responsavel=self.admin,
                               valor_unico=Decimal("2000"))
        Contato.objects.create(empresa=self.caddi, organizacao="Lead SA", situacao_lead="novo", origem="Planilha", uf="SP",
                               cidade="Campinas")

    def test_todos_os_relatorios_abrem(self):
        for depto in rel.DEPTOS:
            r = self.client.get(f"/admin/relatorios/{depto}")
            self.assertEqual(r.status_code, 200, depto)
            self.assertNotContains(r, "Não foi possível calcular", msg_prefix=depto)
            for x in rel.REGISTRO.get(depto, []):
                for periodo in ("30", "tudo"):
                    r = self.client.get(f"/admin/relatorios/{depto}/{x.chave}?periodo={periodo}")
                    self.assertEqual(r.status_code, 200, f"{depto}/{x.chave}")

    def test_vendas_e_perdas_com_valores(self):
        r = self.client.get("/admin/relatorios/comercial/vendas")
        self.assertContains(r, "Ganho ACME")
        self.assertContains(r, "R$\u00a01.500,00")
        r = self.client.get("/admin/relatorios/comercial/perdas")
        self.assertContains(r, "Preço")
        self.assertNotContains(r, "Ganho ACME")
        r = self.client.get("/admin/relatorios/comercial/produtos")
        self.assertContains(r, "Suporte")

    def test_periodo_exclui_antigos(self):
        Negocio.objects.filter(id=self.ganho.id).update(fechado_em=timezone.now() - timedelta(days=60))
        r = self.client.get("/admin/relatorios/comercial/vendas?periodo=30")
        self.assertNotContains(r, "Ganho ACME")
        r = self.client.get("/admin/relatorios/comercial/vendas?periodo=90")
        self.assertContains(r, "Ganho ACME")

    def test_exportar_excel_e_csv(self):
        from openpyxl import load_workbook

        r = self.client.get("/admin/relatorios/comercial/vendas?formato=xlsx")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        ws = load_workbook(io.BytesIO(r.content)).active
        valores = [c for linha in ws.iter_rows(values_only=True) for c in linha]
        self.assertIn("Ganho ACME", valores)
        self.assertIn(1500.0, valores)
        r = self.client.get("/admin/relatorios/comercial/vendas?formato=csv")
        texto = r.content.decode("utf-8-sig")
        self.assertIn("Negócio;Cliente", texto)
        self.assertIn("1500,00", texto)

    def test_csv_nao_vira_formula(self):
        Negocio.objects.filter(id=self.ganho.id).update(titulo="=HYPERLINK(1)")
        texto = self.client.get("/admin/relatorios/comercial/vendas?formato=csv").content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK(1)", texto)

    def test_outra_empresa_nao_aparece(self):
        from nucleo.models import Empresa

        kolp = Empresa.objects.get(slug="kolp")
        f = sv.criar_funil(kolp, "K", "Vendas e Negociações")
        Negocio.objects.create(empresa=kolp, funil=f, etapa=f.etapas.first(), titulo="Da KOLP", responsavel=self.admin,
                               status=Status.GANHO, fechado_em=timezone.now())
        self.assertNotContains(self.client.get("/admin/relatorios/comercial/vendas"), "Da KOLP")

    def test_setor_invalido_e_relatorio_inexistente(self):
        self.assertEqual(self.client.get("/admin/relatorios/xyz").status_code, 404)
        self.assertEqual(self.client.get("/admin/relatorios/comercial/nada").status_code, 404)

    def test_vendedor_ve_so_os_dele(self):
        vend = self.vendedor()
        Negocio.objects.create(empresa=self.caddi, funil=self.funil, etapa=self.funil.etapas.first(), titulo="Do vendedor",
                               responsavel=vend, status=Status.GANHO, fechado_em=timezone.now())
        self.login(email="vend@x.com")
        r = self.client.get("/admin/relatorios/comercial/vendas")
        self.assertContains(r, "Do vendedor")
        self.assertNotContains(r, "Ganho ACME")
