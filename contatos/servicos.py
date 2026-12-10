"""Serviços de Contatos usados pelas telas e pelos outros módulos.

Outros módulos guardam só o id da pessoa/empresa cliente e chamam estas funções
(nunca mexem nos models daqui diretamente).
"""

import re
from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from contatos.models import Anexo, Atividade, Contato, Pessoa

DIAS_LIXEIRA = 30


def registrar_atividade(empresa, *, titulo: str, contato_id=None, pessoa_id=None, texto: str = "",
                        tipo: str = "nota", modulo: str = "contatos", link: str | None = None, autor=None,
                        registro_id: str | None = None):
    """Acrescenta um item à linha do tempo do contato (e do registro do módulo, se houver).

    Ignora silenciosamente ids que não são da empresa.
    """
    contato = Contato.objects.filter(id=contato_id, empresa=empresa).first() if contato_id else None
    pessoa = Pessoa.objects.filter(id=pessoa_id, empresa=empresa).first() if pessoa_id else None
    if contato is None and pessoa is None and not registro_id:
        return None
    if contato is None and pessoa is not None and pessoa.organizacao_id:
        contato = pessoa.organizacao
    return Atividade.objects.create(empresa=empresa, contato=contato, pessoa=pessoa, titulo=titulo[:200],
                                    texto=texto, tipo=tipo, modulo=modulo, link=link, autor=autor,
                                    registro_id=registro_id)


def celular_digitos():
    """Expressão SQL com só os dígitos do celular (para comparar com ou sem máscara)."""
    from django.db.models import F, Func, Value

    return Func(F("celular"), Value(r"\D"), Value(""), Value("g"), function="regexp_replace")


def so_digitos(v: str | None) -> str:
    return re.sub(r"\D", "", v or "")


def chave_telefone(v: str | None) -> str:
    """Últimos 11 dígitos (DDD + número), para comparar com ou sem +55."""
    d = so_digitos(v)
    return d[-11:] if len(d) >= 10 else ""


def duplicados(empresa) -> dict[str, list[list]]:
    """Grupos de registros com mesmo e-mail, celular (pessoas) ou CNPJ (empresas)."""
    grupos = {"pessoas": [], "empresas": []}
    por = defaultdict(list)
    for p in Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True).order_by("criado_em"):
        if p.email:
            por[("email", p.email.strip().lower())].append(p)
        tel = chave_telefone(p.celular)
        if tel:
            por[("cel", tel)].append(p)
    vistos = set()
    for lista in por.values():
        ids = tuple(sorted(x.id for x in lista))
        if len(lista) > 1 and ids not in vistos:
            vistos.add(ids)
            grupos["pessoas"].append(lista)
    por = defaultdict(list)
    for c in Contato.objects.filter(empresa=empresa, excluido_em__isnull=True).order_by("criado_em"):
        if so_digitos(c.cnpj):
            por[so_digitos(c.cnpj)].append(c)
        por[("nome", c.organizacao.strip().lower())].append(c)
    vistos = set()
    for lista in por.values():
        ids = tuple(sorted(x.id for x in lista))
        if len(lista) > 1 and ids not in vistos:
            vistos.add(ids)
            grupos["empresas"].append(lista)
    return grupos


_CAMPOS_PESSOA = ("organizacao_id", "cargo", "email", "celular", "telefone", "aniversario", "dono_id", "origem",
                  "base_legal", "consentimento_em")
_CAMPOS_CONTATO = ("razao_social", "cnpj", "responsavel", "email", "celular", "telefone", "site", "segmento", "cep",
                   "endereco", "numero", "complemento", "bairro", "cidade", "uf", "dono_id", "origem", "base_legal",
                   "consentimento_em")


@transaction.atomic
def mesclar(principal, outros: list) -> None:
    """Junta `outros` em `principal`: completa campos vazios, move vínculos e apaga os outros.

    Os outros módulos são avisados pelo evento `contatos.mesclado` para trocar os ids.
    """
    from nucleo.eventos import publicar

    pessoa = isinstance(principal, Pessoa)
    campos = _CAMPOS_PESSOA if pessoa else _CAMPOS_CONTATO
    for o in outros:
        for c in campos:
            if getattr(principal, c) in (None, "") and getattr(o, c) not in (None, ""):
                setattr(principal, c, getattr(o, c))
        principal.campos = {**(o.campos or {}), **(principal.campos or {})}
        principal.aceita_marketing = principal.aceita_marketing or o.aceita_marketing
        principal.etiquetas.add(*o.etiquetas.all())
        filtro = {"pessoa": o} if pessoa else {"contato": o}
        alvo = {"pessoa": principal} if pessoa else {"contato": principal}
        Atividade.objects.filter(**filtro).update(**alvo)
        Anexo.objects.filter(**filtro).update(**alvo)
        if not pessoa:
            o.pessoas.update(organizacao=principal)
            o.propostas.update(contato=principal)
    principal.save()
    ids = [o.id for o in outros]
    tipo = "pessoa" if pessoa else "contato"
    # Avisa antes de apagar: os outros módulos ainda encontram os ids antigos
    publicar("contatos.mesclado", principal.empresa, tipo=tipo, principal_id=principal.id, mesclados=ids)
    type(principal).objects.filter(id__in=ids).delete()


def mover_para_lixeira(registro) -> None:
    registro.excluido_em = timezone.now()
    registro.save(update_fields=["excluido_em", "atualizado_em"])


def restaurar(registro) -> None:
    registro.excluido_em = None
    registro.save(update_fields=["excluido_em", "atualizado_em"])


def esvaziar_lixeira(dias: int = DIAS_LIXEIRA) -> int:
    """Apaga de vez o que está na lixeira há mais de `dias` dias."""
    limite = timezone.now() - timedelta(days=dias)
    n = 0
    for model in (Pessoa, Contato):
        n += model.objects.filter(excluido_em__lt=limite).delete()[1].get(model._meta.label, 0)
    return n


def exportar(registro) -> dict:
    """Dados pessoais do titular (LGPD, art. 18): tudo o que guardamos dele."""
    pessoa = isinstance(registro, Pessoa)
    base = {
        "tipo": "pessoa" if pessoa else "empresa",
        "id": registro.id,
        "campos": registro.campos,
        "origem": registro.origem,
        "baseLegal": registro.base_legal,
        "aceitaMarketing": registro.aceita_marketing,
        "consentimentoEm": registro.consentimento_em.isoformat() if registro.consentimento_em else None,
        "criadoEm": registro.criado_em.isoformat(),
        "etiquetas": [e.nome for e in registro.etiquetas.all()],
    }
    if pessoa:
        base.update(nome=registro.nome, cargo=registro.cargo, email=registro.email, celular=registro.celular,
                    telefone=registro.telefone,
                    aniversario=registro.aniversario.isoformat() if registro.aniversario else None,
                    empresa=registro.organizacao.organizacao if registro.organizacao else None)
    else:
        base.update({k: getattr(registro, k) for k in ("organizacao", "razao_social", "cnpj", "responsavel", "email",
                                                       "celular", "telefone", "site", "segmento", "cep", "endereco",
                                                       "numero", "complemento", "bairro", "cidade", "uf")})
        base["propostas"] = list(registro.propostas.values_list("codigo", flat=True))
    base["linhaDoTempo"] = [{"em": a.criado_em.isoformat(), "titulo": a.titulo, "texto": a.texto}
                            for a in registro.atividades.all()]
    base["anexos"] = [a.nome for a in registro.anexos.all()]
    return base


MAX_ANEXO = 15 * 1024 * 1024


def salvar_anexo(empresa, arq, autor, **alvo):
    """Grava o arquivo na pasta privada de anexos. `alvo`: contato, pessoa ou modulo + registro_id."""
    import re as _re
    import secrets

    from django.conf import settings

    pasta = settings.UPLOAD_DIR / "anexos"
    pasta.mkdir(parents=True, exist_ok=True)
    nome_arquivo = secrets.token_hex(16)
    with open(pasta / nome_arquivo, "xb") as saida:
        for pedaco in arq.chunks():
            saida.write(pedaco)
    nome = _re.sub(r"[\x00-\x1f/\\]", "_", arq.name or "arquivo")[:200]
    return Anexo.objects.create(empresa=empresa, arquivo=nome_arquivo, nome=nome,
                                mime=(arq.content_type or "application/octet-stream")[:100], tamanho=arq.size,
                                autor=autor, **alvo)
