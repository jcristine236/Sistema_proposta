"""Registro de auditoria: quem criou, alterou, ativou, trocou… e o que mudou."""
from datetime import date, datetime
from decimal import Decimal

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db import models

from .models import Auditoria


def _usuario(u):
    return u if (u is not None and getattr(u, "is_authenticated", False)) else None


def valor_legivel(instance, campo) -> str:
    f = instance._meta.get_field(campo)
    if f.is_relation:
        v = getattr(instance, campo, None)
        return str(v) if v is not None else "—"
    v = getattr(instance, campo)
    if v in (None, ""):
        return "—"
    if f.choices:
        return str(dict(f.flatchoices).get(v, v))
    if isinstance(v, bool):
        return "Sim" if v else "Não"
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M")
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, Decimal):
        return f"{v:.2f}".replace(".", ",")
    return str(v)


def campos_editaveis(instance):
    return [f.name for f in instance._meta.concrete_fields
            if f.editable and not f.primary_key and not isinstance(f, (models.FileField,))
            and f.name not in ("criado_em", "atualizado_em")]


def snapshot(instance) -> dict:
    """Retrato legível dos campos do objeto (tire ANTES de validar o formulário)."""
    if instance is None or instance.pk is None:
        return {}
    return {f: valor_legivel(instance, f) for f in campos_editaveis(instance)}


def diferencas(instance, antes: dict) -> dict:
    out = {}
    for f in campos_editaveis(instance):
        depois = valor_legivel(instance, f)
        if antes.get(f, "—") != depois:
            nome = str(instance._meta.get_field(f).verbose_name)
            out[nome[:1].upper() + nome[1:]] = [antes.get(f, "—"), depois]
    return out


def cliente_de(obj):
    Cliente = apps.get_model("cadastros", "Cliente")
    if isinstance(obj, Cliente):
        return obj
    for caminho in ("cliente", "dispositivo.cliente", "chave.cliente", "licenca.cliente"):
        alvo = obj
        try:
            for parte in caminho.split("."):
                alvo = getattr(alvo, parte)
        except AttributeError:
            continue
        if isinstance(alvo, Cliente):
            return alvo
    return None


def registrar(usuario, obj, acao: str, descricao: str = "", alteracoes: dict | None = None, cliente=None,
              vincular: bool = True):
    """vincular=False: o registro aparece no histórico do cliente, mas não na página do objeto."""
    ligado = obj is not None and vincular
    return Auditoria.objects.create(
        usuario=_usuario(usuario), acao=acao,
        content_type=ContentType.objects.get_for_model(obj) if ligado else None,
        object_id=str(getattr(obj, "pk", "") or "") if ligado else "", objeto=str(obj)[:255] if obj is not None else "",
        cliente=cliente if cliente is not None else (cliente_de(obj) if obj is not None else None),
        descricao=descricao[:500], alteracoes=alteracoes or {},
    )


def salvar_form(form, usuario, antes: dict, descricao_criar: str = "") -> object:
    """Salva um ModelForm e registra 'criou' ou 'alterou' com as diferenças."""
    novo = form.instance.pk is None
    obj = form.save()
    if novo:
        registrar(usuario, obj, "criou", descricao_criar)
    else:
        dif = diferencas(obj, antes)
        if dif:
            registrar(usuario, obj, "alterou", ", ".join(dif.keys()), dif)
    return obj


def historico_de(obj, limite: int = 50):
    ct = ContentType.objects.get_for_model(obj)
    return Auditoria.objects.filter(content_type=ct, object_id=str(obj.pk)).select_related("usuario")[:limite]
