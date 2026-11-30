from django.contrib import admin

from .models import Ativacao, Chave, Dispositivo, Produto


@admin.register(Produto)
class ProdutoAdmin(admin.ModelAdmin):
    list_display = ("nome", "tipo", "fabricante", "modalidade_padrao", "estoque_minimo", "ativo")
    list_filter = ("tipo", "ativo")


class AtivacaoInline(admin.TabularInline):
    model = Ativacao
    extra = 0
    fk_name = "chave"
    fields = ("dispositivo", "ativada_em", "desativada_em", "motivo", "substituida_por")
    readonly_fields = fields
    can_delete = False


@admin.register(Chave)
class ChaveAdmin(admin.ModelAdmin):
    list_display = ("produto", "chave", "modalidade", "ativacoes_max", "data_compra", "vencimento", "invalida")
    list_filter = ("produto", "modalidade", "invalida")
    search_fields = ("chave", "nota_fiscal", "produto__nome")
    inlines = [AtivacaoInline]


@admin.register(Dispositivo)
class DispositivoAdmin(admin.ModelAdmin):
    list_display = ("nome", "cliente", "tipo", "usuario", "patrimonio", "ativo")
    list_filter = ("tipo", "ativo", "cliente")
    search_fields = ("nome", "usuario", "patrimonio", "serial_equipamento")


@admin.register(Ativacao)
class AtivacaoAdmin(admin.ModelAdmin):
    list_display = ("chave", "dispositivo", "ativada_em", "desativada_em", "motivo")
    list_filter = ("motivo",)
    search_fields = ("chave__chave", "dispositivo__nome")

    def has_delete_permission(self, request, obj=None):
        return False  # histórico não pode ser apagado
