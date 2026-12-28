from django.apps import AppConfig


class CadastrosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "cadastros"
    verbose_name = "Cadastros"

    def ready(self):
        from django.db.models import Q
        from django.urls import reverse

        from core import registro
        from core.registro import AbaCliente, ItemMenu, Resultado

        from . import views
        from .models import Cliente

        registro.item_menu("clientes", ItemMenu(
            "Clientes", "cadastros:clientes", "bi-building", perm="cadastros.view_cliente", ordem=10,
            ativo_em=("cadastros:clientes", "cadastros:cliente", "cadastros:cliente_novo", "cadastros:cliente_editar",
                      "cadastros:contato_novo", "cadastros:contato_editar")))
        registro.item_menu("config", ItemMenu(
            "Categorias", "cadastros:categorias", "bi-tags", perm="cadastros.view_categoria", ordem=10,
            ativo_em=("cadastros:categorias", "cadastros:categoria_nova", "cadastros:categoria_editar")))

        registro.aba_cliente(AbaCliente("resumo", "Resumo", "bi-person-vcard", 0, "cadastros/aba_resumo.html",
                                        views.contexto_resumo))
        registro.aba_cliente(AbaCliente("historico", "Histórico", "bi-journal-text", 90, "cadastros/aba_historico.html",
                                        views.contexto_historico))

        @registro.busca("cadastros.view_cliente")
        def _buscar(q):
            qs = Cliente.objects.filter(Q(nome__icontains=q) | Q(codigo__icontains=q) | Q(documento__icontains=q))[:10]
            return [Resultado("Clientes", c.nome, reverse("cadastros:cliente", args=[c.pk]),
                              " · ".join(x for x in (c.codigo and f"#{c.codigo}", c.documento, c.contato) if x),
                              "bi-building") for c in qs]
