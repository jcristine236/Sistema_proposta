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
from conversas.models import Comentario, ContaSocial, PublicacaoRede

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
    p = PublicacaoRede.objects.filter(empresa=conta.empresa, externo_id=externo_id).first()
    if p is None:
        try:
            with transaction.atomic():
                p = PublicacaoRede.objects.create(empresa=conta.empresa, conta=conta, rede=rede, externo_id=externo_id,
                                                  texto=texto[:500], link=link[:400], data=data,
                                                  completa=bool(texto or link))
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
             autor=None) -> Comentario | None:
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
                autor_externo=autor_externo[:80], autor_nome=autor_nome[:200], texto=texto[:8000], data=data,
                nosso=nosso, autor=autor, respondido=nosso,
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

def _conta(c: Comentario) -> ContaSocial:
    conta = c.publicacao.conta
    if conta is None:
        raise ErroComentario("A página desta publicação não está mais ligada ao CRM.")
    return conta


def responder(c: Comentario, usuario, texto: str) -> Comentario:
    texto = (texto or "").strip()[:8000]
    if not texto:
        raise ErroComentario("Escreva a resposta.")
    conta = _conta(c)
    alvo = c.pai or c  # resposta vai sempre no comentário principal da conversa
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


def responder_privado(c: Comentario, usuario, texto: str) -> None:
    """Mensagem no Messenger/Direct ligada ao comentário (a Meta aceita uma por comentário, até 7 dias)."""
    texto = (texto or "").strip()[:2000]
    if not texto:
        raise ErroComentario("Escreva a mensagem.")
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
    conta = _conta(c)
    corpo = {"hide": oculto} if c.rede == "instagram" else {"is_hidden": oculto}
    try:
        meta._req(social.token(conta), "POST", c.externo_id, corpo)
    except meta.ErroMeta as e:
        raise ErroComentario(f"Não deu para {'ocultar' if oculto else 'mostrar'}: {_explicar(e)}") from e
    Comentario.objects.filter(pk=c.pk).update(oculto=oculto)


def excluir(c: Comentario) -> None:
    conta = _conta(c)
    try:
        meta._req(social.token(conta), "DELETE", c.externo_id)
    except meta.ErroMeta as e:
        raise ErroComentario(f"Não deu para excluir: {_explicar(e)}") from e
    Comentario.objects.filter(pk=c.pk).update(apagado=True)


def criar_lead(c: Comentario, usuario) -> None:
    if c.pessoa_id:
        return
    canal = "instagram" if c.rede == "instagram" else "messenger"
    usuario_ig = c.autor_nome.lstrip("@") if c.rede == "instagram" else ""
    contato, pessoa = social.novo_lead(c.empresa, canal, "" if c.rede == "instagram" else c.autor_nome, usuario_ig)
    Comentario.objects.filter(empresa=c.empresa, rede=c.rede, autor_externo=c.autor_externo).exclude(
        autor_externo="").update(contato=contato, pessoa=pessoa)
    c.contato, c.pessoa = contato, pessoa
    _linha_do_tempo(c, usuario, f"Comentou numa publicação do {'Instagram' if c.rede == 'instagram' else 'Facebook'}",
                    c.texto)


def _linha_do_tempo(c: Comentario, usuario, titulo, texto):
    if c.pessoa_id or c.contato_id:
        registrar_atividade(c.empresa, titulo=titulo, texto=texto[:600], tipo=c.rede, modulo="conversas",
                            link=f"/admin/conversas/comentarios?pub={c.publicacao_id}", autor=usuario,
                            contato_id=c.contato_id, pessoa_id=c.pessoa_id)


def _explicar(e: meta.ErroMeta) -> str:
    if e.codigo in (10, 200) or "permission" in str(e).lower():
        return ("falta permissão da Meta para comentários. Conecte a página de novo em Configurações → "
                "Facebook e Instagram e aceite as permissões.")
    return str(e)
