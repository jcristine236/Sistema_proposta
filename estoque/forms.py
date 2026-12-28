from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Case, IntegerField, Value, When

from cadastros.models import Cliente
from core.datas import hoje
from core.forms import PortalForm, widget_data
from core.models import Configuracao

from .models import Ativacao, Chave, Dispositivo, Modalidade, Produto


def campo_data(label, required=True, inicial=True):
    return forms.DateField(label=label, required=required, initial=hoje if inicial else None, widget=widget_data())


def clientes_ativos():
    return Cliente.objects.filter(ativo=True)


class ProdutoForm(PortalForm, forms.ModelForm):
    grupos = [("Produto", ["nome", "tipo", "fabricante", "modalidade_padrao"]),
              ("Estoque", ["estoque_minimo", "ativo"]), ("Observações", ["observacoes"])]

    class Meta:
        model = Produto
        fields = ["nome", "tipo", "fabricante", "modalidade_padrao", "estoque_minimo", "ativo", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3})}


class ChaveForm(PortalForm, forms.ModelForm):
    """Edição de uma licença. O dono muda só por “Transferir” (fica registrado)."""
    grupos = [("Licença", ["produto", "chave", "modalidade", "ativacoes_max", "conta"]),
              ("Compra e vencimento", ["data_compra", "vencimento", "avisar", "fornecedor", "nota_fiscal", "valor"]),
              ("Observações", ["observacoes"])]

    class Meta:
        model = Chave
        fields = ["produto", "chave", "modalidade", "ativacoes_max", "conta", "data_compra", "vencimento", "avisar",
                  "fornecedor", "nota_fiscal", "valor", "observacoes"]
        widgets = {"data_compra": widget_data(), "vencimento": widget_data(),
                   "observacoes": forms.Textarea(attrs={"rows": 3}), "chave": forms.TextInput(attrs={"class": "form-control mono"})}

    def clean(self):
        d = super().clean()
        if d.get("modalidade") == Modalidade.PERPETUA:
            d["vencimento"] = None
        if self.instance.pk and d.get("ativacoes_max"):
            em_uso = self.instance.ativacoes.filter(desativada_em__isnull=True).count()
            if d["ativacoes_max"] < em_uso:
                self.add_error("ativacoes_max", f"Esta licença está ativa em {em_uso} dispositivo(s). "
                                                f"Desative antes de reduzir o limite.")
        return d


class CompraForm(PortalForm, forms.Form):
    """Cadastra várias licenças de uma vez (uma chave por linha) — todas entram como disponíveis."""
    cliente = forms.ModelChoiceField(clientes_ativos(), label="Cliente (dono)",
                                     help_text="Compras para estoque ficam no cliente que representa a CADDI.")
    produto = forms.ModelChoiceField(Produto.objects.filter(ativo=True), empty_label="— selecione o produto —")
    chaves = forms.CharField(label="Chaves / números de série", required=False,
                             widget=forms.Textarea(attrs={"rows": 5, "placeholder": "Uma chave por linha", "class": "form-control mono"}),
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

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["cliente"].queryset = clientes_ativos()
        self.fields["produto"].queryset = Produto.objects.filter(ativo=True)
        if not self.initial.get("cliente"):
            self.initial["cliente"] = Configuracao.atual().empresa()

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


class DispositivoForm(PortalForm, forms.ModelForm):
    grupos = [("Dispositivo", ["cliente", "nome", "tipo", "usuario", "ativo"]),
              ("Identificação do equipamento", ["patrimonio", "serial_equipamento", "sistema_operacional"]),
              ("Observações", ["observacoes"])]

    class Meta:
        model = Dispositivo
        fields = ["cliente", "nome", "tipo", "usuario", "ativo", "patrimonio", "serial_equipamento",
                  "sistema_operacional", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["cliente"].queryset = clientes_ativos() | Cliente.objects.filter(pk=self.instance.cliente_id)

    def clean_cliente(self):
        novo = self.cleaned_data["cliente"]
        inst = self.instance
        if inst.pk and inst.cliente_id != novo.pk and inst.ativacoes.filter(desativada_em__isnull=True).exists():
            raise ValidationError("Este dispositivo tem licenças ativas. Desative-as antes de mudar o cliente, "
                                  "para que o histórico continue correto.")
        return novo


class AtivarForm(PortalForm, forms.Form):
    """Ativar uma licença: escolhe cliente e dispositivo (existente ou novo)."""
    cliente = forms.ModelChoiceField(Cliente.objects.none(), empty_label="— selecione o cliente —")
    dispositivo = forms.ModelChoiceField(Dispositivo.objects.filter(ativo=True), required=False,
                                         empty_label="— cadastrar novo dispositivo —")
    novo_nome = forms.CharField(label="Nome / hostname do novo dispositivo", required=False, max_length=100)
    novo_tipo = forms.ChoiceField(label="Tipo", choices=Dispositivo.Tipo.choices, required=False)
    novo_usuario = forms.CharField(label="Usuário / responsável", required=False, max_length=100)
    data = campo_data("Data da ativação")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["cliente"].queryset = clientes_ativos()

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


def chaves_disponiveis(cliente=None, excluir=None, produto=None):
    """Licenças disponíveis para um cliente: as dele primeiro, depois as do estoque da CADDI."""
    qs = Chave.objects.situacao("disponivel").select_related("produto", "cliente")
    if cliente is not None:
        empresa = Configuracao.atual().empresa()
        donos = [cliente.pk] + ([empresa.pk] if empresa else [])
        qs = qs.filter(cliente_id__in=donos).annotate(
            prioridade=Case(When(cliente_id=cliente.pk, then=Value(0)), default=Value(1), output_field=IntegerField()))
        qs = qs.order_by("prioridade", "produto__nome", "data_compra", "id")
    else:
        qs = qs.order_by("produto__nome", "data_compra", "id")
    if produto:
        qs = qs.filter(produto=produto)
    if excluir:
        qs = qs.exclude(pk=excluir)
    return qs


class ChaveDisponivelField(forms.ModelChoiceField):
    cliente_alvo = None

    def label_from_instance(self, c):
        extra = f" · {c.vagas} de {c.ativacoes_max} livres" if c.ativacoes_max > 1 else ""
        compra = f" · compra {c.data_compra:%d/%m/%Y}" if c.data_compra else ""
        dono = ""
        if self.cliente_alvo is not None and c.cliente_id != self.cliente_alvo.pk:
            dono = f" · estoque {c.cliente} (será transferida)"
        return f"{c.produto} — {c.chave or '(sem chave) #' + str(c.pk)}{compra}{extra}{dono}"


class AtivarNoDispositivoForm(PortalForm, forms.Form):
    chave = ChaveDisponivelField(Chave.objects.none(), label="Licença disponível", empty_label="— selecione uma licença —")
    data = campo_data("Data da ativação")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)

    def __init__(self, *a, dispositivo=None, **k):
        super().__init__(*a, **k)
        self.fields["chave"].queryset = chaves_disponiveis(dispositivo.cliente if dispositivo else None)
        self.fields["chave"].cliente_alvo = dispositivo.cliente if dispositivo else None


class DesativarForm(PortalForm, forms.Form):
    DESTINOS = [("estoque", "Volta a ficar disponível (continua com o mesmo dono)"),
                ("inutilizar", "Inutilizar a licença (não pode mais ser usada)")]
    motivo = forms.ChoiceField(label="Motivo", choices=Ativacao.Motivo.choices)
    destino = forms.ChoiceField(label="O que fazer com a licença", choices=DESTINOS, widget=forms.RadioSelect)
    data = campo_data("Data da desativação")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)


class TrocarForm(PortalForm, forms.Form):
    """Troca a licença de um dispositivo: usa uma disponível ou cadastra uma nova (comprada agora)."""
    ORIGENS = [("estoque", "Usar uma licença disponível"), ("nova", "Cadastrar uma licença nova (comprei agora)")]
    origem = forms.ChoiceField(label="Nova licença", choices=ORIGENS, widget=forms.RadioSelect, initial="estoque")
    chave_estoque = ChaveDisponivelField(Chave.objects.none(), label="Licença disponível", required=False)
    nova_chave = forms.CharField(label="Nº de série / chave nova", required=False, max_length=255)
    nova_data_compra = campo_data("Data da compra", required=False)
    nova_vencimento = campo_data("Vencimento (se não for perpétua)", required=False, inicial=False)
    nova_fornecedor = forms.CharField(label="Fornecedor", required=False, max_length=100)
    nova_nota_fiscal = forms.CharField(label="Nota fiscal / pedido", required=False, max_length=60)
    nova_valor = forms.DecimalField(label="Valor (R$)", required=False, max_digits=10, decimal_places=2)
    motivo = forms.ChoiceField(label="Motivo da troca", choices=Ativacao.Motivo.choices, initial="erro_licenca")
    destino_antiga = forms.ChoiceField(label="Licença antiga", choices=DesativarForm.DESTINOS, widget=forms.RadioSelect,
                                       initial="inutilizar")
    data = campo_data("Data da troca")
    observacao = forms.CharField(label="Observação", required=False, max_length=255)

    def __init__(self, *a, ativacao=None, **k):
        super().__init__(*a, **k)
        self.ativacao = ativacao
        campo = self.fields["chave_estoque"]
        cliente = ativacao.dispositivo.cliente
        campo.cliente_alvo = cliente
        qs = chaves_disponiveis(cliente, excluir=ativacao.chave_id)
        campo.queryset = qs
        # mesmo produto primeiro
        lista = sorted(qs, key=lambda c: (c.produto_id != ativacao.chave.produto_id, c.cliente_id != cliente.pk))
        campo.choices = [("", "— selecione —")] + [(c.pk, campo.label_from_instance(c)) for c in lista]

    def clean(self):
        d = super().clean()
        if d.get("origem") == "estoque" and not d.get("chave_estoque"):
            self.add_error("chave_estoque", "Selecione a licença.")
        if d.get("origem") == "nova":
            k = (d.get("nova_chave") or "").strip()
            if not k:
                self.add_error("nova_chave", "Informe a chave nova.")
            elif Chave.objects.filter(chave=k).exists():
                self.add_error("nova_chave", "Esta chave já está cadastrada — use a opção “licença disponível”.")
        return d

    def obter_chave(self, user):
        d = self.cleaned_data
        if d["origem"] == "estoque":
            return d["chave_estoque"]
        antiga = self.ativacao.chave
        return Chave.objects.create(
            cliente=self.ativacao.dispositivo.cliente, produto=antiga.produto, chave=d["nova_chave"].strip(),
            modalidade=antiga.modalidade, ativacoes_max=1, data_compra=d.get("nova_data_compra"),
            vencimento=None if antiga.modalidade == Modalidade.PERPETUA else d.get("nova_vencimento"),
            fornecedor=d.get("nova_fornecedor", ""), nota_fiscal=d.get("nova_nota_fiscal", ""), valor=d.get("nova_valor"),
            criado_por=user,
            observacoes=f"Comprada para substituir {antiga.chave_curta} em {self.ativacao.dispositivo.nome}",
        )


class TransferirForm(PortalForm, forms.Form):
    para = forms.ModelChoiceField(Cliente.objects.none(), label="Novo dono", empty_label="— selecione o cliente —")
    data = campo_data("Data")
    observacao = forms.CharField(label="Observação", required=False, max_length=255,
                                 widget=forms.TextInput(attrs={"placeholder": "Ex.: vendida ao cliente, NF 1234"}))

    def __init__(self, *a, chave=None, **k):
        super().__init__(*a, **k)
        qs = clientes_ativos()
        if chave is not None:
            qs = qs.exclude(pk=chave.cliente_id)
        self.fields["para"].queryset = qs


class InutilizarForm(PortalForm, forms.Form):
    motivo = forms.CharField(label="Motivo", max_length=200,
                             widget=forms.TextInput(attrs={"placeholder": "Ex.: chave bloqueada pela Microsoft"}))
    data = campo_data("Data")
