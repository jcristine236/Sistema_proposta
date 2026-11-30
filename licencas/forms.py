from django import forms

from .models import Cliente, Licenca, TipoLicenca


class BootstrapMixin:
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values():
            w = f.widget
            if isinstance(w, (forms.CheckboxInput, forms.RadioSelect)):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")


class LicencaForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Licenca
        fields = ["cliente", "tipo", "produto", "fornecedor", "numero_serie", "quantidade",
                  "periodicidade", "vencimento", "valor", "renovacao_automatica", "ativo", "observacoes"]
        widgets = {
            "vencimento": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "observacoes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["cliente"].queryset = Cliente.objects.filter(ativo=True) | Cliente.objects.filter(
            pk=getattr(self.instance, "cliente_id", None))
        self.fields["tipo"].queryset = TipoLicenca.objects.filter(ativo=True) | TipoLicenca.objects.filter(
            pk=getattr(self.instance, "tipo_id", None))


class ClienteForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nome", "codigo", "documento", "contato", "email", "telefone", "ativo", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3})}


class TipoLicencaForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = TipoLicenca
        fields = ["nome", "descricao", "icone", "cor", "periodicidade_padrao", "ordem", "ativo"]
        widgets = {"cor": forms.TextInput(attrs={"type": "color", "class": "form-control form-control-color"})}


class BaixaForm(forms.Form):
    vencimento_novo = forms.DateField(label="Novo vencimento",
                                      widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}, format="%Y-%m-%d"))
    valor = forms.DecimalField(label="Valor pago (R$)", required=False, max_digits=10, decimal_places=2,
                               widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}))
    observacao = forms.CharField(label="Observação", required=False, max_length=255,
                                 widget=forms.TextInput(attrs={"class": "form-control",
                                                               "placeholder": "Ex.: renovado via SND, NF 1234"}))
