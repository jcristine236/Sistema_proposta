"""Comentários das publicações do Facebook (página) e do Instagram em Conversas.

Chegam pelo webhook das páginas ligadas (campo "feed" da página e "comments" do Instagram) ou pelo botão
"Trazer comentários recentes". A equipe responde em público, responde no privado (uma vez por comentário,
até 7 dias depois, regra da Meta), oculta ou exclui.
"""

import logging
from datetime import UTC, datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from contatos.servicos import registrar_atividade
from conversas import meta, social
from conversas.models import Comentario, ContaRede, ContaSocial, PublicacaoRede
from conversas.provedores.base import ErroRede

log = logging.getLogger("conversas")

PRIVADA_DIAS = 7


class ErroComentario(Exception):
    pass


def _data(valor):
    if valor in (None, ""):
        return timezone.now()
    if isinstance(valor, (int, float)) or str(valor).isdigit():
        return datetime.fromtimestamp(int(valor), tz=UTC)
    d = parse_datetime(str(valor).replace("+0000", "+00:00"))
    return d or timezone.now()


def publicacao(conta, rede, externo_id, texto="", link="", data=None) -> PublicacaoRede:
    generica = isinstance(conta, ContaRede)
    p = PublicacaoRede.objects.filter(empresa=conta.empresa, externo_id=externo_id).first()
    if p is None:
        dono = {"conta_rede": conta} if generica else {"conta": conta}
        try:
            with transaction.atomic():
                p = PublicacaoRede.objects.create(empresa=conta.empresa, rede=rede, externo_id=externo_id,
                                                  texto=texto[:500], link=link[:400], data=data,
                                                  completa=generica or bool(texto or link), **dono)
        except IntegrityError:
            p = PublicacaoRede.objects.get(empresa=conta.empresa, externo_id=externo_id)
        if not p.completa:
            from fila.tarefas import enfileirar

            enfileirar("conversas.info_publicacao", empresa=conta.empresa, chave=f"pub:{p.id}", publicacao_id=p.id)
    elif (texto or link) and not p.completa:
        p.texto, p.link, p.completa = texto[:500] or p.texto, link[:400] or p.link, True
        p.save(update_fields=["texto", "link", "completa"])
    return p


def completar_publicacao(p: PublicacaoRede) -> None:
    if p.conta is None:
        return
    tk = social.token(p.conta)
    if p.rede == "instagram":
        r = meta._req(tk, "GET", p.externo_id, params={"fields": "caption,permalink,timestamp"})
        p.texto, p.link = (r.get("caption") or "")[:500], (r.get("permalink") or "")[:400]
        p.data = _data(r.get("timestamp")) if r.get("timestamp") else p.data
    else:
        r = meta._req(tk, "GET", p.externo_id, params={"fields": "message,permalink_url,created_time"})
        p.texto, p.link = (r.get("message") or "")[:500], (r.get("permalink_url") or "")[:400]
        p.data = _data(r.get("created_time")) if r.get("created_time") else p.data
    p.completa = True
    p.save(update_fields=["texto", "link", "data", "completa"])


def _guardar(conta, rede, pub, *, externo_id, pai_externo, autor_externo, autor_nome, texto, data, nosso,
             autor=None, nota=None, oculto=False) -> Comentario | None:
    if Comentario.objects.filter(empresa=conta.empresa, externo_id=externo_id).exists():
        return None
    pai = None
    if pai_externo and pai_externo != pub.externo_id:
        pai = Comentario.objects.filter(empresa=conta.empresa, externo_id=pai_externo).first()
    # quem já comentou e virou contato continua ligado
    antigo = Comentario.objects.filter(empresa=conta.empresa, rede=rede, autor_externo=autor_externo,
                                       pessoa__isnull=False).first() if autor_externo and not nosso else None
    try:
        with transaction.atomic():
            c = Comentario.objects.create(
                empresa=conta.empresa, publicacao=pub, rede=rede, externo_id=externo_id, pai=pai,
                autor_externo=autor_externo[:80], autor_nome=autor_nome[:200], texto=texto[:8000],
                data=data or timezone.now(), nosso=nosso, autor=autor, respondido=nosso, nota=nota, oculto=oculto,
                contato=antigo.contato if antigo else None, pessoa=antigo.pessoa if antigo else None)
    except IntegrityError:
        return None
    if nosso and pai is not None and not pai.respondido:
        Comentario.objects.filter(pk=pai.pk).update(respondido=True)
    if not nosso and pai is not None:
        # nova resposta do cliente na conversa: volta para a fila
        Comentario.objects.filter(pk=pai.pk).update(respondido=False, resolvido=False)
    return c


def receber(conta: ContaSocial, rede: str, mudanca: dict) -> bool:
    v = mudanca.get("value") or {}
    campo = mudanca.get("field")
    if rede == "facebook":
        if campo != "feed" or v.get("item") != "comment":
            return False
        cid = v.get("comment_id") or ""
        verbo = v.get("verb") or ""
        if verbo == "remove":
            Comentario.objects.filter(empresa=conta.empresa, externo_id=cid).update(apagado=True)
            return False
        if verbo == "hide":
            Comentario.objects.filter(empresa=conta.empresa, externo_id=cid).update(oculto=True)
            return False
        if verbo == "unhide":
            Comentario.objects.filter(empresa=conta.empresa, externo_id=cid).update(oculto=False)
            return False
        if verbo == "edited":
            Comentario.objects.filter(empresa=conta.empresa, externo_id=cid).update(texto=(v.get("message") or "")[:8000])
            return False
        if verbo != "add" or not cid:
            return False
        de = v.get("from") or {}
        post = v.get("post") or {}
        pub = publicacao(conta, rede, v.get("post_id") or "", link=post.get("permalink_url") or "")
        return _guardar(conta, rede, pub, externo_id=cid, pai_externo=v.get("parent_id") or "",
                        autor_externo=str(de.get("id") or ""), autor_nome=de.get("name") or "",
                        texto=v.get("message") or ("(foto)" if v.get("photo") else ""), data=_data(v.get("created_time")),
                        nosso=str(de.get("id") or "") == conta.page_id) is not None
    if campo != "comments":
        return False
    cid = v.get("id") or ""
    media = (v.get("media") or {}).get("id") or ""
    if not (cid and media):
        return False
    de = v.get("from") or {}
    usuario = de.get("username") or ""
    pub = publicacao(conta, rede, media)
    nosso = str(de.get("id") or "") == conta.ig_id or (usuario and usuario == conta.ig_usuario)
    return _guardar(conta, rede, pub, externo_id=cid, pai_externo=v.get("parent_id") or "",
                    autor_externo=str(de.get("id") or ""), autor_nome=f"@{usuario}" if usuario else "",
                    texto=v.get("text") or "", data=timezone.now(), nosso=bool(nosso)) is not None


# ------------------------------------------------------------------ trazer os recentes

def guardar_da_rede(conta: ContaRede, itens: list[dict]) -> int:
    """Comentários trazidos por um provedor (LinkedIn, YouTube, Google, Threads...). Pais antes dos filhos."""
    n = 0
    for it in sorted(itens, key=lambda i: bool(i.get("pai"))):
        p = it["pub"]
        pub = publicacao(conta, conta.rede, p["id"], p.get("texto") or "", p.get("link") or "", p.get("data"))
        c = _guardar(conta, conta.rede, pub, externo_id=it["id"], pai_externo=it.get("pai") or "",
                     autor_externo=it.get("autor_id") or "", autor_nome=it.get("autor") or "",
                     texto=it.get("texto") or "", data=it.get("data"), nosso=bool(it.get("nosso")),
                     nota=it.get("nota"), oculto=bool(it.get("oculto")))
        n += c is not None
    return n


def buscar_da_rede(conta: ContaRede) -> int:
    from conversas import provedores

    prov = provedores.de(conta.rede)
    if prov is None or "comentarios" not in prov.recursos or not conta.comentarios:
        return 0
    return guardar_da_rede(conta, prov.comentarios(conta, provedores.token(conta)))


def importar(conta: ContaSocial, publicacoes: int = 10) -> int:
    """Comentários das últimas publicações (o webhook só traz os novos)."""
    tk = social.token(conta)
    n = 0
    r = meta._req(tk, "GET", f"{conta.page_id}/posts", params={
        "fields": "id,message,permalink_url,created_time,comments.limit(50){id,from,message,created_time,"
                  "comments.limit(25){id,from,message,created_time}}", "limit": publicacoes})
    for p in r.get("data") or []:
        pub = publicacao(conta, "facebook", p.get("id", ""), p.get("message") or "", p.get("permalink_url") or "",
                         _data(p.get("created_time")))
        for c in ((p.get("comments") or {}).get("data") or []):
            n += _importar_fb(conta, pub, c, p.get("id", ""))
            for f in ((c.get("comments") or {}).get("data") or []):
                n += _importar_fb(conta, pub, f, c.get("id", ""))
    if conta.ig_id:
        r = meta._req(tk, "GET", f"{conta.ig_id}/media", params={
            "fields": "id,caption,permalink,timestamp,comments.limit(50){id,text,username,timestamp,from,"
                      "replies{id,text,username,timestamp,from}}", "limit": publicacoes})
        for m in r.get("data") or []:
            pub = publicacao(conta, "instagram", m.get("id", ""), m.get("caption") or "", m.get("permalink") or "",
                             _data(m.get("timestamp")))
            for c in ((m.get("comments") or {}).get("data") or []):
                n += _importar_ig(conta, pub, c, "")
                for f in ((c.get("replies") or {}).get("data") or []):
                    n += _importar_ig(conta, pub, f, c.get("id", ""))
    return n


def _importar_fb(conta, pub, c, pai) -> int:
    de = c.get("from") or {}
    return int(_guardar(conta, "facebook", pub, externo_id=c.get("id", ""), pai_externo=pai,
                        autor_externo=str(de.get("id") or ""), autor_nome=de.get("name") or "Usuário do Facebook",
                        texto=c.get("message") or "", data=_data(c.get("created_time")),
                        nosso=str(de.get("id") or "") == conta.page_id) is not None)


def _importar_ig(conta, pub, c, pai) -> int:
    usuario = c.get("username") or (c.get("from") or {}).get("username") or ""
    return int(_guardar(conta, "instagram", pub, externo_id=c.get("id", ""), pai_externo=pai,
                        autor_externo=str((c.get("from") or {}).get("id") or ""),
                        autor_nome=f"@{usuario}" if usuario else "", texto=c.get("text") or "",
                        data=_data(c.get("timestamp")), nosso=usuario == conta.ig_usuario) is not None)


# ------------------------------------------------------------------ ações

def acoes(c: Comentario) -> frozenset:
    """O que a rede do comentário deixa fazer por aqui."""
    if c.publicacao.conta_rede_id:
        from conversas import provedores

        prov = provedores.de(c.rede)
        return prov.acoes_comentario if prov else frozenset()
    return frozenset({"responder", "privado", "ocultar", "excluir"})


def _generica(c: Comentario):
    """(provedor, conta, token) quando o comentário é de rede fora da Meta, senão None."""
    if not c.publicacao.conta_rede_id:
        return None
    from conversas import provedores

    conta = c.publicacao.conta_rede
    prov = provedores.de(c.rede)
    try:
        return prov, conta, provedores.token(conta)
    except ErroRede as e:
        raise ErroComentario(str(e)) from e


def _erro_rede(c, e) -> str:
    from conversas import provedores

    return provedores.explicar(c.publicacao.conta_rede, e)


def _conta(c: Comentario) -> ContaSocial:
    if c.publicacao.conta_id is None and c.publicacao.conta_rede_id:
        raise ErroComentario("Esta rede não permite isso por aqui.")
    conta = c.publicacao.conta
    if conta is None:
        raise ErroComentario("A página desta publicação não está mais ligada ao CRM.")
    return conta


def responder(c: Comentario, usuario, texto: str) -> Comentario:
    texto = (texto or "").strip()[:8000]
    if not texto:
        raise ErroComentario("Escreva a resposta.")
    alvo = c.pai or c  # resposta vai sempre no comentário principal da conversa
    g = _generica(c)
    if g is not None:
        return _responder_rede(alvo, usuario, texto, *g)
    conta = _conta(c)
    try:
        if c.rede == "instagram":
            r = meta._req(social.token(conta), "POST", f"{alvo.externo_id}/replies", {"message": texto})
        else:
            r = meta._req(social.token(conta), "POST", f"{alvo.externo_id}/comments", {"message": texto})
    except meta.ErroMeta as e:
        raise ErroComentario(f"Não respondeu: {_explicar(e)}") from e
    nova = _guardar(conta, c.rede, c.publicacao, externo_id=r.get("id") or f"crm:{timezone.now().timestamp()}",
                    pai_externo=alvo.externo_id, autor_externo=conta.page_id if c.rede == "facebook" else conta.ig_id,
                    autor_nome=conta.page_nome if c.rede == "facebook" else f"@{conta.ig_usuario}", texto=texto,
                    data=timezone.now(), nosso=True, autor=usuario)
    Comentario.objects.filter(pk=alvo.pk).update(respondido=True)
    _linha_do_tempo(alvo, usuario, f"Respondeu ao comentário de {alvo.autor_nome}", texto)
    return nova


def _responder_rede(alvo, usuario, texto, prov, conta, tk):
    if "responder" not in prov.acoes_comentario:
        raise ErroComentario("Esta rede não deixa responder por aqui.")
    try:
        novo_id = prov.responder(conta, tk, alvo, texto) or f"crm:{timezone.now().timestamp()}"
    except ErroRede as e:
        raise ErroComentario(f"Não respondeu: {_erro_rede(alvo, e)}") from e
    nova = _guardar(conta, alvo.rede, alvo.publicacao, externo_id=novo_id, pai_externo=alvo.externo_id,
                    autor_externo=conta.externo_id, autor_nome=conta.nome, texto=texto, data=timezone.now(), nosso=True,
                    autor=usuario)
    if nova is None:  # resposta que substitui a anterior (avaliação do Google)
        Comentario.objects.filter(empresa=alvo.empresa, externo_id=novo_id).update(texto=texto[:8000], autor=usuario,
                                                                                    data=timezone.now(), apagado=False)
        nova = Comentario.objects.get(empresa=alvo.empresa, externo_id=novo_id)
    Comentario.objects.filter(pk=alvo.pk).update(respondido=True)
    _linha_do_tempo(alvo, usuario, f"Respondeu no {conta.rede_nome} a {alvo.autor_nome}", texto)
    return nova


def responder_privado(c: Comentario, usuario, texto: str) -> None:
    """Mensagem no Messenger/Direct ligada ao comentário (a Meta aceita uma por comentário, até 7 dias)."""
    texto = (texto or "").strip()[:2000]
    if not texto:
        raise ErroComentario("Escreva a mensagem.")
    if "privado" not in acoes(c):
        raise ErroComentario("Esta rede não deixa mandar mensagem no privado a partir do comentário.")
    if c.privada_em:
        raise ErroComentario("Este comentário já recebeu uma mensagem no privado (a Meta aceita só uma).")
    if timezone.now() - c.data > timedelta(days=PRIVADA_DIAS):
        raise ErroComentario("A Meta só deixa mandar mensagem no privado até 7 dias depois do comentário.")
    conta = _conta(c)
    try:
        meta._req(social.token(conta), "POST", f"{conta.page_id}/messages",
                  {"recipient": {"comment_id": c.externo_id}, "message": {"text": texto}})
    except meta.ErroMeta as e:
        raise ErroComentario(f"Não enviou: {_explicar(e)}") from e
    Comentario.objects.filter(pk=c.pk).update(privada_em=timezone.now(), respondido=True)
    _linha_do_tempo(c, usuario, f"Mensagem no privado para {c.autor_nome}", texto)


def ocultar(c: Comentario, oculto: bool) -> None:
    g = _generica(c)
    if g is not None:
        prov, conta, tk = g
        if "ocultar" not in prov.acoes_comentario:
            raise ErroComentario("Esta rede não deixa ocultar comentários.")
        try:
            prov.ocultar(conta, tk, c, oculto)
        except ErroRede as e:
            raise ErroComentario(f"Não deu para {'ocultar' if oculto else 'mostrar'}: {_erro_rede(c, e)}") from e
        Comentario.objects.filter(pk=c.pk).update(oculto=oculto)
        return
    conta = _conta(c)
    corpo = {"hide": oculto} if c.rede == "instagram" else {"is_hidden": oculto}
    try:
        meta._req(social.token(conta), "POST", c.externo_id, corpo)
    except meta.ErroMeta as e:
        raise ErroComentario(f"Não deu para {'ocultar' if oculto else 'mostrar'}: {_explicar(e)}") from e
    Comentario.objects.filter(pk=c.pk).update(oculto=oculto)


def excluir(c: Comentario) -> None:
    g = _generica(c)
    if g is not None:
        prov, conta, tk = g
        if "excluir" not in prov.acoes_comentario:
            raise ErroComentario("Esta rede não deixa excluir comentários.")
        try:
            prov.excluir(conta, tk, c)
        except ErroRede as e:
            raise ErroComentario(f"Não deu para excluir: {_erro_rede(c, e)}") from e
        Comentario.objects.filter(pk=c.pk).update(apagado=True)
        return
    conta = _conta(c)
    try:
        meta._req(social.token(conta), "DELETE", c.externo_id)
    except meta.ErroMeta as e:
        raise ErroComentario(f"Não deu para excluir: {_explicar(e)}") from e
    Comentario.objects.filter(pk=c.pk).update(apagado=True)


def criar_lead(c: Comentario, usuario) -> None:
    if c.pessoa_id:
        return
    canal = {"instagram": "instagram", "facebook": "messenger"}.get(c.rede, c.rede)
    arroba = c.autor_nome.startswith("@")
    contato, pessoa = social.novo_lead(c.empresa, canal, "" if arroba else c.autor_nome,
                                       c.autor_nome.lstrip("@") if arroba else "")
    Comentario.objects.filter(empresa=c.empresa, rede=c.rede, autor_externo=c.autor_externo).exclude(
        autor_externo="").update(contato=contato, pessoa=pessoa)
    c.contato, c.pessoa = contato, pessoa
    _linha_do_tempo(c, usuario, f"Comentou numa publicação do {c.publicacao.rede_nome}", c.texto)


def _linha_do_tempo(c: Comentario, usuario, titulo, texto):
    if c.pessoa_id or c.contato_id:
        registrar_atividade(c.empresa, titulo=titulo, texto=texto[:600], tipo=c.rede, modulo="conversas",
                            link=f"/admin/conversas/comentarios?pub={c.publicacao_id}", autor=usuario,
                            contato_id=c.contato_id, pessoa_id=c.pessoa_id)


def _explicar(e: meta.ErroMeta) -> str:
    if e.codigo in (10, 200) or "permission" in str(e).lower():
        return ("falta permissão da Meta para comentários. Conecte a página de novo em Configurações → "
                "Redes sociais e aceite as permissões.")
    return str(e)
