from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm
from django.core.cache import cache
from django.core.exceptions import ValidationError

from .models import Anexo, Configuracao


class PortalForm:
    """Mixin: aplica as classes do Bootstrap e organiza os campos em blocos.

    Defina `grupos = [("Identificação", ["nome", "codigo"]), ("Contato", [...])]` no formulário.
    Campos não listados vão para um bloco final "Outros".
    """
    grupos: list = []

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values():
            w = f.widget
            if isinstance(w, (forms.CheckboxInput, forms.RadioSelect, forms.CheckboxSelectMultiple)):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")

    def blocos(self):
        usados, out = set(), []
        for titulo, nomes in self.grupos:
            campos = [self[n] for n in nomes if n in self.fields]
            usados.update(n for n in nomes if n in self.fields)
            if campos:
                out.append((titulo, campos))
        resto = [self[n] for n in self.fields if n not in usados]
        if resto:
            out.append(("Outros" if out else "", resto))
        return out


DATA = {"type": "date"}


def widget_data():
    return forms.DateInput(attrs=DATA, format="%Y-%m-%d")


class ConfiguracaoForm(PortalForm, forms.ModelForm):
    grupos = [("Avisos por e-mail", ["destinatarios", "marcos"]), ("Portal", ["cliente_empresa", "app_url"])]

    class Meta:
        model = Configuracao
        fields = ["destinatarios", "marcos", "cliente_empresa", "app_url"]
        widgets = {"destinatarios": forms.Textarea(attrs={"rows": 3, "placeholder": "fulano@caddi.com.br"})}

    def clean_marcos(self):
        v = self.cleaned_data["marcos"]
        try:
            nums = [int(x) for x in v.replace(";", ",").split(",") if x.strip()]
        except ValueError:
            raise ValidationError("Use só números separados por vírgula, ex.: 30,15,7,3,0")
        if any(n < 0 for n in nums):
            raise ValidationError("Os dias não podem ser negativos.")
        return ",".join(str(n) for n in sorted(set(nums), reverse=True))


EXTENSOES = {"pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv", "docx", "doc", "txt", "zip", "xml"}


class AnexoForm(PortalForm, forms.Form):
    arquivo = forms.FileField()
    descricao = forms.CharField(label="Descrição", required=False, max_length=200,
                                widget=forms.TextInput(attrs={"placeholder": "Ex.: nota fiscal da compra"}))

    def clean_arquivo(self):
        a = self.cleaned_data["arquivo"]
        ext = a.name.rsplit(".", 1)[-1].lower() if "." in a.name else ""
        if ext not in EXTENSOES:
            raise ValidationError(f"Tipo de arquivo não permitido. Use: {', '.join(sorted(EXTENSOES))}.")
        if a.size > settings.ANEXO_TAMANHO_MAX_MB * 1024 * 1024:
            raise ValidationError(f"Arquivo maior que {settings.ANEXO_TAMANHO_MAX_MB} MB.")
        return a


class LoginForm(AuthenticationForm):
    """Login com limite: após N erros seguidos para o mesmo usuário/IP, bloqueia por alguns minutos."""
    MAX_TENTATIVAS = 5
    BLOQUEIO_MIN = 15

    def _chave(self):
        ip = self.request.META.get("REMOTE_ADDR", "") if self.request else ""
        return f"login:{(self.data.get('username') or '').lower()}:{ip}"

    def clean(self):
        chave = self._chave()
        if cache.get(chave, 0) >= self.MAX_TENTATIVAS:
            raise ValidationError(f"Muitas tentativas erradas. Tente novamente em {self.BLOQUEIO_MIN} minutos.",
                                  code="bloqueado")
        try:
            return super().clean()
        except ValidationError:
            cache.set(chave, cache.get(chave, 0) + 1, self.BLOQUEIO_MIN * 60)
            raise
        finally:
            if self.user_cache is not None:
                cache.delete(chave)
