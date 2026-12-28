from django import forms

from core.forms import PortalForm

from .models import Categoria, Cliente, Contato


class ClienteForm(PortalForm, forms.ModelForm):
    grupos = [("Identificação", ["nome", "codigo", "documento", "ativo"]),
              ("Contato principal", ["contato", "email", "telefone"]),
              ("Observações", ["observacoes"])]

    class Meta:
        model = Cliente
        fields = ["nome", "codigo", "documento", "ativo", "contato", "email", "telefone", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3})}


class ContatoForm(PortalForm, forms.ModelForm):
    class Meta:
        model = Contato
        fields = ["nome", "cargo", "email", "telefone", "principal", "observacoes"]


class CategoriaForm(PortalForm, forms.ModelForm):
    grupos = [("Categoria", ["nome", "descricao", "periodicidade_padrao", "ativo"]),
              ("Aparência", ["icone", "cor", "ordem"])]

    class Meta:
        model = Categoria
        fields = ["nome", "descricao", "periodicidade_padrao", "ativo", "icone", "cor", "ordem"]
        widgets = {"cor": forms.TextInput(attrs={"type": "color", "class": "form-control form-control-color"})}
