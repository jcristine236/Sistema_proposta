from django.contrib import admin

from .models import Cliente, Licenca, Notificacao, Renovacao, TipoLicenca


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("nome", "codigo", "contato", "email", "ativo")
    search_fields = ("nome", "codigo", "documento")
    list_filter = ("ativo",)


@admin.register(TipoLicenca)
class TipoAdmin(admin.ModelAdmin):
    list_display = ("nome", "icone", "cor", "periodicidade_padrao", "ordem", "ativo")
    list_editable = ("ordem", "ativo")


class RenovacaoInline(admin.TabularInline):
    model = Renovacao
    extra = 0
    readonly_fields = ("registrado_em", "registrado_por")


@admin.register(Licenca)
class LicencaAdmin(admin.ModelAdmin):
    list_display = ("cliente", "produto", "tipo", "vencimento", "numero_serie", "ativo")
    list_filter = ("tipo", "ativo", "renovacao_automatica", "periodicidade")
    search_fields = ("produto", "cliente__nome", "numero_serie", "observacoes")
    date_hierarchy = "vencimento"
    inlines = [RenovacaoInline]


@admin.register(Notificacao)
class NotificacaoAdmin(admin.ModelAdmin):
    list_display = ("licenca", "vencimento", "marco", "enviado_em")
    list_filter = ("enviado_em",)
