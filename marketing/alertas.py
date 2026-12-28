"""Tarja laranja "Sem e-mail para marketing": quando um e-mail sai da lista (descadastro, devolução,
reclamação ou verificação que deu inválido) e a empresa do contato não tem outro e-mail que possa
substituir, o contato e a empresa ganham a etiqueta e uma nota na linha do tempo. Some sozinha quando
alguém cadastra um e-mail que funcione."""

from contatos.models import Contato, Etiqueta, Pessoa

ETIQUETA, COR = "Sem e-mail para marketing", "#EA580C"


def _etiqueta(empresa) -> Etiqueta:
    e, _ = Etiqueta.objects.get_or_create(empresa=empresa, nome=ETIQUETA, defaults={"cor": COR})
    return e


def bloqueados(empresa) -> set[str]:
    from marketing.envio import suprimidos
    from marketing.models import VerificacaoEmail

    invalidos = VerificacaoEmail.objects.filter(empresa=empresa, situacao=VerificacaoEmail.Situacao.INVALIDO) \
        .values_list("email", flat=True)
    return set(suprimidos(empresa)) | set(invalidos)


def _usavel(email, bloq) -> bool:
    from marketing.envio import email_valido, normalizar

    e = normalizar(email)
    return bool(e) and email_valido(e) and e not in bloq


def _marcar(obj, etq, nota: str) -> None:
    from contatos.servicos import registrar_atividade

    if obj.etiquetas.filter(pk=etq.pk).exists():
        return
    obj.etiquetas.add(etq)
    kw = {"pessoa_id": obj.id, "contato_id": obj.organizacao_id} if isinstance(obj, Pessoa) else {"contato_id": obj.id}
    registrar_atividade(obj.empresa, titulo=ETIQUETA, tipo="email", modulo="marketing", texto=nota, **kw)


def _tirar(obj, etq) -> None:
    obj.etiquetas.remove(etq)


def avaliar_organizacao(org: Contato, bloq=None, motivo: str = "") -> bool:
    """Marca/desmarca a empresa e as pessoas dela. Devolve True se ficou marcada."""
    empresa = org.empresa
    bloq = bloqueados(empresa) if bloq is None else bloq
    etq = _etiqueta(empresa)
    pessoas = list(Pessoa.objects.filter(empresa=empresa, organizacao=org))
    usaveis = [e for e in [org.email] + [p.email for p in pessoas] if _usavel(e, bloq)]
    if usaveis:
        for obj in [org] + pessoas:
            _tirar(obj, etq)
        return False
    nota = (f"{motivo} " if motivo else "") + "Nenhum outro e-mail desta empresa pode receber marketing. Cadastre o " \
        "e-mail de outra pessoa da empresa para voltar a falar com ela."
    _marcar(org, etq, nota)
    for p in pessoas:
        _marcar(p, etq, nota)
    return True


def avaliar_pessoa(p: Pessoa, bloq=None, motivo: str = "") -> bool:
    if p.organizacao_id:
        return avaliar_organizacao(p.organizacao, bloq, motivo)
    bloq = bloqueados(p.empresa) if bloq is None else bloq
    etq = _etiqueta(p.empresa)
    if _usavel(p.email, bloq):
        _tirar(p, etq)
        return False
    _marcar(p, etq, (f"{motivo} " if motivo else "") + "Esta pessoa não tem outro e-mail para receber marketing.")
    return True


def avaliar_email(empresa, email: str, motivo: str = "") -> int:
    """Chamado quando um e-mail sai da lista. Devolve quantos cadastros ficaram marcados."""
    from marketing.envio import normalizar

    email = normalizar(email)
    if not email:
        return 0
    bloq = bloqueados(empresa)
    orgs = {c.id: c for c in Contato.objects.filter(empresa=empresa, email__iexact=email)}
    soltas = []
    for p in Pessoa.objects.filter(empresa=empresa, email__iexact=email).select_related("organizacao"):
        if p.organizacao_id:
            orgs[p.organizacao_id] = p.organizacao
        else:
            soltas.append(p)
    n = sum(avaliar_organizacao(o, bloq, motivo) for o in orgs.values())
    return n + sum(avaliar_pessoa(p, bloq, motivo) for p in soltas)


def reavaliar(empresa) -> int:
    """Revê quem está marcado (alguém pode ter cadastrado outro e-mail). Devolve quantos foram liberados."""
    etq = Etiqueta.objects.filter(empresa=empresa, nome=ETIQUETA).first()
    if etq is None:
        return 0
    bloq, liberados = bloqueados(empresa), 0
    for org in Contato.objects.filter(empresa=empresa, etiquetas=etq):
        liberados += not avaliar_organizacao(org, bloq)
    for p in Pessoa.objects.filter(empresa=empresa, etiquetas=etq, organizacao__isnull=True):
        liberados += not avaliar_pessoa(p, bloq)
    return liberados
