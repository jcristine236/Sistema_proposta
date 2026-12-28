"""Threads (Meta): publicar texto, imagem, vídeo e carrossel; trazer, responder e ocultar respostas."""

import time
import urllib.parse

from django.conf import settings
from django.utils.dateparse import parse_datetime

from conversas.provedores.base import ErroRede, Provedor, http

API = "https://graph.threads.net/v1.0"
TEXTO_MAX = 500
TENTATIVAS = 40


def _data(v):
    return parse_datetime(str(v).replace("+0000", "+00:00")) if v else None


class Threads(Provedor):
    chave, nome = "threads", "Threads"
    descricao = "Perfil: publicar posts e responder ou ocultar respostas."
    recursos = frozenset({"publicar", "comentarios"})
    acoes_comentario = frozenset({"responder", "ocultar"})
    rotulo_conta = "perfil"
    antecedencia = 7 * 86400  # o acesso dura 60 dias e é renovado com ele mesmo

    def configurado(self):
        return bool(settings.THREADS_APP_ID and settings.THREADS_APP_SECRET)

    def url_login(self, retorno, estado, desafio):
        return "https://threads.net/oauth/authorize?" + urllib.parse.urlencode({
            "client_id": settings.THREADS_APP_ID, "redirect_uri": retorno, "response_type": "code", "state": estado,
            "scope": "threads_basic,threads_content_publish,threads_read_replies,threads_manage_replies"})

    def trocar_codigo(self, codigo, retorno, verificador):
        curto = http("POST", "https://graph.threads.net/oauth/access_token", form={
            "client_id": settings.THREADS_APP_ID, "client_secret": settings.THREADS_APP_SECRET, "code": codigo,
            "grant_type": "authorization_code", "redirect_uri": retorno}).dados
        longo = http("GET", "https://graph.threads.net/access_token", params={
            "grant_type": "th_exchange_token", "client_secret": settings.THREADS_APP_SECRET,
            "access_token": curto.get("access_token", "")}).dados
        return {"access": longo.get("access_token", ""), "expira": int(time.time()) + int(longo.get("expires_in") or 0)}

    def renovar(self, cred):
        r = http("GET", "https://graph.threads.net/refresh_access_token",
                 params={"grant_type": "th_refresh_token", "access_token": cred["access"]}).dados
        return {"access": r.get("access_token", ""), "expira": int(time.time()) + int(r.get("expires_in") or 0)}

    def contas(self, cred):
        u = http("GET", f"{API}/me", params={"fields": "id,username,name", "access_token": cred["access"]}).dados
        return [{"externo_id": u.get("id", ""), "nome": u.get("name") or u.get("username", ""),
                 "usuario": u.get("username", "")}]

    def _post(self, token, caminho, dados):
        return http("POST", f"{API}/{caminho}", form={**dados, "access_token": token}).dados

    def _get(self, token, caminho, campos, **extra):
        return http("GET", f"{API}/{caminho}", params={"fields": campos, "access_token": token, **extra}).dados

    def limites(self, texto, midias):
        erros = []
        if len(texto) > TEXTO_MAX:
            erros.append(f"o texto vai até {TEXTO_MAX} caracteres ({len(texto)} agora)")
        if not texto.strip() and not midias:
            erros.append("escreva o texto")
        return erros

    def _item(self, ctx, m, carrossel=False):
        d = {"media_type": "VIDEO" if m.video else "IMAGE",
             "video_url" if m.video else "image_url": ctx.link_midia(m)}
        if carrossel:
            d["is_carousel_item"] = "true"
        else:
            d["text"] = ctx.texto
        return d

    def publicar(self, ctx):
        uid = ctx.conta.externo_id
        etapa = dict(ctx.etapa)
        if not etapa.get("container"):
            if not ctx.midias:
                dados = {"media_type": "TEXT", "text": ctx.texto}
            elif len(ctx.midias) == 1:
                dados = self._item(ctx, ctx.midias[0])
            else:
                filhos = [self._post(ctx.token, f"{uid}/threads", self._item(ctx, m, True))["id"] for m in ctx.midias]
                dados = {"media_type": "CAROUSEL", "children": ",".join(filhos), "text": ctx.texto}
            etapa = {"container": self._post(ctx.token, f"{uid}/threads", dados)["id"], "tentativas": 0}
        st = self._get(ctx.token, etapa["container"], "status,error_message")
        if st.get("status") in ("ERROR", "EXPIRED"):
            raise ErroRede(f"o Threads não processou a mídia ({st.get('error_message') or st.get('status')})")
        if st.get("status") != "FINISHED":
            etapa["tentativas"] = etapa.get("tentativas", 0) + 1
            if etapa["tentativas"] > TENTATIVAS:
                raise ErroRede("o Threads demorou demais para processar a mídia")
            return {"esperar": etapa}
        pid = self._post(ctx.token, f"{uid}/threads_publish", {"creation_id": etapa["container"]})["id"]
        link = self._get(ctx.token, pid, "permalink").get("permalink", "")
        return {"id": pid, "link": link}

    def comentarios(self, conta, token):
        posts = self._get(token, f"{conta.externo_id}/threads", "id,text,permalink,timestamp", limit=10).get("data") or []
        saida = []
        for p in posts:
            pub = {"id": p["id"], "texto": (p.get("text") or "")[:500], "link": p.get("permalink", ""),
                   "data": _data(p.get("timestamp"))}
            r = self._get(token, f"{p['id']}/conversation",
                          "id,text,username,timestamp,is_reply_owned_by_me,replied_to,hide_status", reverse="false")
            for c in r.get("data") or []:
                pai = (c.get("replied_to") or {}).get("id", "")
                saida.append({"pub": pub, "id": c["id"], "pai": "" if pai == p["id"] else pai,
                              "autor_id": c.get("username", ""), "autor": f"@{c.get('username', '')}",
                              "texto": c.get("text") or "", "data": _data(c.get("timestamp")),
                              "nosso": bool(c.get("is_reply_owned_by_me")) or c.get("username") == conta.usuario,
                              "oculto": c.get("hide_status") == "HIDDEN"})
        return saida

    def responder(self, conta, token, comentario, texto):
        uid = conta.externo_id
        cont = self._post(token, f"{uid}/threads", {"media_type": "TEXT", "text": texto[:TEXTO_MAX],
                                                     "reply_to_id": comentario.externo_id})["id"]
        return self._post(token, f"{uid}/threads_publish", {"creation_id": cont})["id"]

    def ocultar(self, conta, token, comentario, oculto):
        self._post(token, f"{comentario.externo_id}/manage_reply", {"hide": "true" if oculto else "false"})
