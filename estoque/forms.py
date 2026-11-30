from django import forms
from django.core.exceptions import ValidationError

from licencas.forms import BootstrapMixin
from licencas.models import Cliente, hoje

from .models import Ativacao, Chave, Dispositivo, Modalidade, Produto

DATA = {"type": "date"}


def campo_data(label, required=True, inicial=True):
    return forms.DateField(label=label, required=required, initial=hoje if inicial else None,
                           widget=forms.DateInput(attrs=DATA, format="%Y-%m-%d"))


class ProdutoForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Produto
        fields = ["nome", "tipo", "fabricante", "modalidade_padrao", "estoque_minimo", "ativo", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3})}


class ChaveForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Chave
        fields = ["produto", "chave", "modalidade", "ativacoes_max", "conta", "data_compra", "vencimento",
                  "fornecedor", "nota_fiscal", "valor", "observacoes"]
        widgets = {"data_compra": forms.DateInput(attrs=DATA, format="%Y-%m-%d"),
                   "vencimento": forms.DateInput(attrs=DATA, format="%Y-%m-%d"),
                   "observacoes": forms.Textarea(attrs={"rows": 3})}

    def clean(self):
        d = super().clean()
        if d.get("modalidade") == Modalidade.PERPETUA:
            d["vencimento"] = None
        return d


class CompraForm(BootstrapMixin, forms.Form):
    """Cadastra várias chaves de uma vez (uma por linha) — todas entram como disponíveis."""
    produto = forms.ModelChoiceField(Produto.objects.filter(ativo=True), empty_label="— selecione o produto —")
    chaves = forms.CharField(label="Chaves / números de série", required=False,
                             widget=forms.Textarea(attrs={"rows": 5, "placeholder": "Uma chave por linha",
                                                          "style": "font-family:Consolas,monospace"}),
                             help_text="Cole uma chave por linha. Para assinaturas sem chave, deixe vazio e informe a quantidade.")
    quantidade = forms.IntegerField(label="Quantidade (se não houver chaves)", min_value=1, max_value=500, required=False)
    modalidade = forms.ChoiceField(choices=Modalidade.choices)
    ativacoes_max = forms.IntegerField(label="Ativações por chave", min_value=1, initial=1)
    data_compra = campo_data("Data da compra", required=False)
    vencimento = campo_data("Vencimento", required=False, inicial=False)
    fornecedor = forms.CharField(required=False, max_length=100)
    nota_fiscal = forms.CharField(label="Nota fiscal / pedido", required=False, max_length=60)
    valor = forms.DecimalField(label="Valor por chave (R$)", required=False, max_digits=10, decimal_places=2)
    conta = forms.CharField(label="Conta / e-mail vinculado", required=False, max_length=150)
    observacoes = forms.CharField(label="Observações", required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def clean(self):
        d = super().clean()
        linhas = []
        for l in (d.get("chaves") or "").splitlines():
            l = l.strip()
            if l and l not in linhas:
                linhas.append(l)
        if not linhas and not d.get("quantidade"):
            raise ValidationError("Informe as chaves (uma por linha) ou a quantidade.")
        existentes = set(Chave.objects.filter(chave__in=linhas).values_list("chave", flat=True))
        if existentes:
            raise ValidationError(f"Já cadastradas: {', '.join(sorted(existentes))}")
        if d.get("modalidade") == Modalidade.PERPETUA:
            d["vencimento"] = None
        d["lista"] = linhas or [""] * d["quantidade"]
        return d


class DispositivoForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Dispositivo
        fields = ["cliente", "nome", "tipo", "usuario", "patrimonio", "serial_equipamento", "sistema_operacional",
                  "ativo", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3})}


class AtivarForm(BootstrapMixin, forms.Form):
    """Ativar uma chave: escolhe cliente e dispositivo (existente ou novo)."""
    cliente = forms.ModelChoiceField(Cliente.objects.filter(ativo=True), empty_label="— selecione o cliente —")
    dispositivo = forms.ModelChoiceField(Dispositivo.objects.filter(ativo=True), required=False,
                                         empty_label="— cadastrar novo dispositivo —")
    novo_nome = forms.CharField(label="Nome / hostname do novo dispositivo", required=False, max_length=100)
    novo_tipo = forms.ChoiceField(label="Tipo", choices=Dispositivo.Tipo.choices, required=False)
    novo_usuario = forms.CharField(label="Usuário / responsável", required=False, max_length=100)
    data = campo_data("Data da ativação")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)

    def clean(self):
        d = super().clean()
        cli, disp = d.get("cliente"), d.get("dispositivo")
        if disp and cli and disp.cliente_id != cli.id:
            self.add_error("dispositivo", "Este dispositivo pertence a outro cliente.")
        if not disp and not d.get("novo_nome"):
            self.add_error("novo_nome", "Escolha um dispositivo ou informe o nome do novo.")
        if not disp and cli and d.get("novo_nome") and Dispositivo.objects.filter(cliente=cli, nome__iexact=d["novo_nome"]).exists():
            self.add_error("novo_nome", "Já existe um dispositivo com esse nome neste cliente — selecione-o na lista.")
        return d

    def obter_dispositivo(self):
        d = self.cleaned_data
        if d["dispositivo"]:
            return d["dispositivo"]
        return Dispositivo.objects.create(cliente=d["cliente"], nome=d["novo_nome"].strip(),
                                          tipo=d.get("novo_tipo") or "desktop", usuario=d.get("novo_usuario", ""))


def chaves_disponiveis(produto=None, excluir=None):
    qs = Chave.objects.situacao("disponivel").select_related("produto").order_by("produto__nome", "data_compra", "id")
    if produto:
        qs = qs.filter(produto=produto)
    if excluir:
        qs = qs.exclude(pk=excluir)
    return qs


class ChaveDisponivelField(forms.ModelChoiceField):
    def label_from_instance(self, c):
        extra = f" · {c.vagas} de {c.ativacoes_max} livres" if c.ativacoes_max > 1 else ""
        compra = f" · compra {c.data_compra:%d/%m/%Y}" if c.data_compra else ""
        return f"{c.produto} — {c.chave or '(sem chave) #' + str(c.pk)}{compra}{extra}"


class AtivarNoDispositivoForm(BootstrapMixin, forms.Form):
    chave = ChaveDisponivelField(Chave.objects.none(), label="Chave disponível", empty_label="— selecione uma chave do estoque —")
    data = campo_data("Data da ativação")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["chave"].queryset = chaves_disponiveis()


class DesativarForm(BootstrapMixin, forms.Form):
    DESTINOS = [("estoque", "Volta para o estoque como disponível"),
                ("inutilizar", "Inutilizar a chave (não pode mais ser usada)")]
    motivo = forms.ChoiceField(label="Motivo", choices=Ativacao.Motivo.choices)
    destino = forms.ChoiceField(label="O que fazer com a chave", choices=DESTINOS, widget=forms.RadioSelect)
    data = campo_data("Data da desativação")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)


class TrocarForm(BootstrapMixin, forms.Form):
    """Troca a chave de um dispositivo: usa uma chave do estoque ou cadastra uma nova (comprada agora)."""
    ORIGENS = [("estoque", "Usar uma chave disponível no estoque"), ("nova", "Cadastrar uma chave nova (comprei agora)")]
    origem = forms.ChoiceField(label="Nova chave", choices=ORIGENS, widget=forms.RadioSelect, initial="estoque")
    chave_estoque = ChaveDisponivelField(Chave.objects.none(), label="Chave do estoque", required=False)
    nova_chave = forms.CharField(label="Nº de série / chave nova", required=False, max_length=255)
    nova_data_compra = campo_data("Data da compra", required=False)
    nova_vencimento = campo_data("Vencimento (se não for perpétua)", required=False, inicial=False)
    nova_fornecedor = forms.CharField(label="Fornecedor", required=False, max_length=100)
    nova_nota_fiscal = forms.CharField(label="Nota fiscal / pedido", required=False, max_length=60)
    nova_valor = forms.DecimalField(label="Valor (R$)", required=False, max_digits=10, decimal_places=2)
    motivo = forms.ChoiceField(label="Motivo da troca", choices=Ativacao.Motivo.choices, initial="erro_licenca")
    destino_antiga = forms.ChoiceField(label="Chave antiga", choices=DesativarForm.DESTINOS, widget=forms.RadioSelect,
                                       initial="inutilizar")
    data = campo_data("Data da troca")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)

    def __init__(self, *a, ativacao=None, **k):
        super().__init__(*a, **k)
        self.ativacao = ativacao
        qs = chaves_disponiveis(excluir=ativacao.chave_id if ativacao else None)
        if ativacao:  # mesmo produto primeiro
            mesmo = list(qs.filter(produto=ativacao.chave.produto))
            outros = list(qs.exclude(produto=ativacao.chave.produto))
            self.fields["chave_estoque"].queryset = qs
            self.fields["chave_estoque"].choices = [("", "— selecione —")] + [
                (c.pk, self.fields["chave_estoque"].label_from_instance(c)) for c in mesmo + outros]

    def clean(self):
        d = super().clean()
        if d.get("origem") == "estoque" and not d.get("chave_estoque"):
            self.add_error("chave_estoque", "Selecione a chave do estoque.")
        if d.get("origem") == "nova":
            k = (d.get("nova_chave") or "").strip()
            if not k:
                self.add_error("nova_chave", "Informe a chave nova.")
            elif Chave.objects.filter(chave=k).exists():
                self.add_error("nova_chave", "Esta chave já está cadastrada — use a opção do estoque.")
        return d

    def obter_chave(self, user):
        d = self.cleaned_data
        if d["origem"] == "estoque":
            return d["chave_estoque"]
        antiga = self.ativacao.chave
        return Chave.objects.create(
            produto=antiga.produto, chave=d["nova_chave"].strip(), modalidade=antiga.modalidade,
            ativacoes_max=1, data_compra=d.get("nova_data_compra"),
            vencimento=None if antiga.modalidade == Modalidade.PERPETUA else d.get("nova_vencimento"), fornecedor=d.get("nova_fornecedor", ""),
            nota_fiscal=d.get("nova_nota_fiscal", ""), valor=d.get("nova_valor"), criado_por=user,
            observacoes=f"Comprada para substituir {antiga.chave_curta} em {self.ativacao.dispositivo.nome}",
        )


class InutilizarForm(BootstrapMixin, forms.Form):
    motivo = forms.CharField(label="Motivo", max_length=200, widget=forms.TextInput(attrs={"placeholder": "Ex.: chave bloqueada pela Microsoft"}))
    data = campo_data("Data")
