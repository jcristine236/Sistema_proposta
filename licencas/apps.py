from django.apps import AppConfig


class LicencasConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "licencas"
    verbose_name = "Vencimentos"

    def ready(self):
        from core import registro
        from core.registro import AbaCliente, BlocoInicio, FonteAviso, ItemMenu

        from . import integracao as i

        registro.item_menu("clientes", ItemMenu(
            "Vencimentos", "licencas:lista", "bi-calendar-check", perm="licencas.view_licenca", ordem=20,
            contador=i.contador_menu,
            ativo_em=("licencas:lista", "licencas:detalhe", "licencas:novo", "licencas:editar")))
        registro.bloco_inicio(BlocoInicio("vencimentos", 10, "licencas/inicio.html", i.bloco_inicio,
                                          perm="licencas.view_licenca"))
        registro.aba_cliente(AbaCliente("vencimentos", "Vencimentos", "bi-calendar-check", 10, "licencas/aba_cliente.html",
                                        i.aba_contexto, i.aba_contador, i.resumo, perm="licencas.view_licenca"))
        registro.busca("licencas.view_licenca")(i.buscar)
        registro.indicador_cliente(i.indicadores)
        registro.fonte_aviso(FonteAviso("vencimentos", i.avisos_pendentes, i.avisos_registrar))
