from django.apps import AppConfig


class EstoqueConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "estoque"
    verbose_name = "Licenças e dispositivos"

    def ready(self):
        from core import registro
        from core.registro import AbaCliente, BlocoInicio, FonteAviso, ItemMenu

        from . import integracao as i

        registro.item_menu("clientes", ItemMenu(
            "Licenças", "estoque:chaves", "bi-key", perm="estoque.view_chave", ordem=30,
            ativo_em=("estoque:chaves", "estoque:chave", "estoque:chave_editar", "estoque:chave_ativar", "estoque:compra",
                      "estoque:desativar", "estoque:trocar")))
        registro.item_menu("clientes", ItemMenu(
            "Dispositivos", "estoque:dispositivos", "bi-pc-display", perm="estoque.view_dispositivo", ordem=40,
            ativo_em=("estoque:dispositivos", "estoque:dispositivo", "estoque:dispositivo_novo", "estoque:dispositivo_editar")))
        registro.item_menu("config", ItemMenu(
            "Produtos", "estoque:produtos", "bi-box-seam", perm="estoque.view_produto", ordem=20,
            ativo_em=("estoque:produtos", "estoque:produto_novo", "estoque:produto_editar")))

        registro.bloco_inicio(BlocoInicio("licencas", 20, "estoque/inicio.html", i.bloco_inicio, perm="estoque.view_chave"))
        registro.aba_cliente(AbaCliente("licencas", "Licenças", "bi-key", 20, "estoque/aba_licencas.html",
                                        i.aba_licencas, i.aba_licencas_contador, i.resumo, perm="estoque.view_chave"))
        registro.aba_cliente(AbaCliente("dispositivos", "Dispositivos", "bi-pc-display", 30, "estoque/aba_dispositivos.html",
                                        i.aba_dispositivos, i.aba_dispositivos_contador, perm="estoque.view_dispositivo"))
        registro.busca("estoque.view_chave")(i.buscar_chaves)
        registro.busca("estoque.view_dispositivo")(i.buscar_dispositivos)
        registro.indicador_cliente(i.indicadores)
        registro.fonte_aviso(FonteAviso("licencas", i.avisos_pendentes, i.avisos_registrar))
