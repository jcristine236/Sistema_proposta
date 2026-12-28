from django import forms

from cadastros.models import Categoria, Cliente
from core.forms import PortalForm, widget_data

from .models import Licenca


class LicencaForm(PortalForm, forms.ModelForm):
    grupos = [
        ("Identificação", ["cliente", "tipo", "produto", "fornecedor"]),
        ("Consulta automática", ["consulta_tipo", "consulta_alvo"]),
        ("Vencimento", ["vencimento", "periodicidade", "valor", "renovacao_automatica", "avisar"]),
        ("Detalhes", ["numero_serie", "quantidade", "ativo", "observacoes"]),
    ]

    class Meta:
        model = Licenca
        fields = ["cliente", "tipo", "produto", "fornecedor", "consulta_tipo", "consulta_alvo", "vencimento", "periodicidade", "valor",
                  "renovacao_automatica", "avisar", "numero_serie", "quantidade", "ativo", "observacoes"]
        widgets = {"vencimento": widget_data(), "observacoes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        inst = self.instance
        self.fields["cliente"].queryset = Cliente.objects.filter(ativo=True) | Cliente.objects.filter(pk=inst.cliente_id)
        self.fields["tipo"].queryset = Categoria.objects.filter(ativo=True) | Categoria.objects.filter(pk=inst.tipo_id)
        self.fields["cliente"].empty_label = "— selecione o cliente —"
        self.fields["tipo"].empty_label = "— selecione a categoria —"
        self.fields["consulta_alvo"].widget.attrs.update({"placeholder": "empresa.com.br", "autocomplete": "off"})
        if inst.pk:
            self.fields["vencimento"].help_text = ("Para registrar uma renovação use “Dar baixa”. Alterar aqui fica "
                                                   "registrado no histórico como correção de data.")


    def clean(self):
        d = super().clean()
        if d.get("consulta_tipo") and not (d.get("consulta_alvo") or "").strip():
            self.add_error("consulta_alvo", "Informe o domínio ou endereço para a consulta automática.")
        return d


class BaixaForm(PortalForm, forms.Form):
    vencimento_novo = forms.DateField(label="Novo vencimento", widget=widget_data())
    valor = forms.DecimalField(label="Valor pago (R$)", required=False, max_digits=10, decimal_places=2,
                               widget=forms.NumberInput(attrs={"step": "0.01"}))
    observacao = forms.CharField(label="Observação", required=False, max_length=255,
                                 widget=forms.TextInput(attrs={"placeholder": "Ex.: renovado via SND, NF 1234"}))
