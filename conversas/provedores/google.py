"""Google: YouTube (publicar vídeos, comentários) e Perfil da Empresa no Google (novidades e avaliações).
Os dois usam o mesmo app OAuth da plataforma (GOOGLE_CLIENT_ID)."""

import urllib.parse
from datetime import datetime

from django.conf import settings
from django.utils.dateparse import parse_datetime

from conversas.provedores.base import ErroRede, Provedor, credencial_de_token, http, primeira_linha

TOKEN = "https://oauth2.googleapis.com/token"
YT = "https://www.googleapis.com/youtube/v3"
YT_UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
GBP_V4 = "https://mybusiness.googleapis.com/v4"
ESTRELAS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5}


def _data(v) -> datetime | None:
    return parse_datetime(v) if v else None


class _Google(Provedor):
    escopos: list = []

    def configurado(self):
        return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)

    def url_login(self, retorno, estado, desafio):
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
            "client_id": settings.GOOGLE_CLIENT_ID, "redirect_uri": retorno, "response_type": "code",
            "scope": " ".join(self.escopos), "access_type": "offline", "prompt": "consent", "state": estado,
            "include_granted_scopes": "true"})

    def _token(self, form):
        r = http("POST", TOKEN, form={**form, "client_id": settings.GOOGLE_CLIENT_ID,
                                      "client_secret": settings.GOOGLE_CLIENT_SECRET})
        return credencial_de_token(r.dados)

    def trocar_codigo(self, codigo, retorno, verificador):
        return self._token({"grant_type": "authorization_code", "code": codigo, "redirect_uri": retorno})

    def renovar(self, cred):
        if not cred.get("refresh"):
            raise ErroRede("sem renovação", permissao=True)
        return self._token({"grant_type": "refresh_token", "refresh_token": cred["refresh"]})

    def desligar(self, conta, cred):
        if cred.get("refresh"):
            http("POST", "https://oauth2.googleapis.com/revoke", form={"token": cred["refresh"]})


class YouTube(_Google):
    chave, nome = "youtube", "YouTube"
    descricao = "Canal: publicar vídeos e responder, ocultar ou excluir comentários."
    recursos = frozenset({"publicar", "comentarios"})
    acoes_comentario = frozenset({"responder", "ocultar", "excluir"})
    rotulo_conta = "canal"
    escopos = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"]

    def contas(self, cred):
        r = http("GET", f"{YT}/channels", token=cred["access"], params={"part": "snippet", "mine": "true"}).dados
        return [{"externo_id": c["id"], "nome": c.get("snippet", {}).get("title") or "Canal",
                 "usuario": (c.get("snippet", {}).get("customUrl") or "").lstrip("@")} for c in r.get("items") or []]

    def limites(self, texto, midias):
        erros = []
        if len([m for m in midias if m.video]) != 1 or len(midias) != 1:
            erros.append("publica só vídeo: ponha um vídeo, sem imagens")
        if len(texto) > 5000:
            erros.append("a descrição vai até 5.000 caracteres")
        return erros

    def publicar(self, ctx):
        video = ctx.videos[0]
        conteudo = ctx.ler(video)
        titulo = primeira_linha(ctx.texto, 100) or video.nome[:100] or "Vídeo"
        r = http("POST", YT_UPLOAD, token=ctx.token, params={"uploadType": "resumable", "part": "snippet,status"},
                 headers={"X-Upload-Content-Type": video.mime, "X-Upload-Content-Length": str(len(conteudo))},
                 corpo={"snippet": {"title": titulo, "description": ctx.texto[:5000], "categoryId": "22"},
                        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}})
        destino = r.headers.get("location")
        if not destino:
            raise ErroRede("o YouTube não abriu o envio do vídeo")
        v = http("PUT", destino, token=ctx.token, bruto=conteudo, tipo=video.mime, timeout=600).dados
        return {"id": v.get("id", ""), "link": f"https://www.youtube.com/watch?v={v.get('id', '')}"}

    def comentarios(self, conta, token):
        r = http("GET", f"{YT}/commentThreads", token=token, params={
            "part": "snippet,replies", "allThreadsRelatedToChannelId": conta.externo_id, "maxResults": 50,
            "order": "time"}).dados
        itens = r.get("items") or []
        videos = sorted({i.get("snippet", {}).get("videoId", "") for i in itens} - {""})
        titulos = {}
        if videos:
            v = http("GET", f"{YT}/videos", token=token, params={"part": "snippet", "id": ",".join(videos[:50])}).dados
            titulos = {x["id"]: x.get("snippet", {}) for x in v.get("items") or []}
        saida = []
        for i in itens:
            sn = i.get("snippet") or {}
            vid = sn.get("videoId", "")
            info = titulos.get(vid, {})
            pub = {"id": vid, "texto": info.get("title", "Vídeo do YouTube"), "data": _data(info.get("publishedAt")),
                   "link": f"https://www.youtube.com/watch?v={vid}"}
            topo = sn.get("topLevelComment") or {}
            for c, pai in [(topo, "")] + [(x, topo.get("id", "")) for x in (i.get("replies") or {}).get("comments") or []]:
                s = c.get("snippet") or {}
                autor = (s.get("authorChannelId") or {}).get("value", "")
                saida.append({"pub": pub, "id": c.get("id", ""), "pai": pai, "autor_id": autor,
                              "autor": s.get("authorDisplayName") or "", "texto": s.get("textOriginal") or "",
                              "data": _data(s.get("publishedAt")), "nosso": autor == conta.externo_id})
        return saida

    def responder(self, conta, token, comentario, texto):
        r = http("POST", f"{YT}/comments", token=token, params={"part": "snippet"},
                 corpo={"snippet": {"parentId": comentario.externo_id, "textOriginal": texto}})
        return r.dados.get("id", "")

    def ocultar(self, conta, token, comentario, oculto):
        http("POST", f"{YT}/comments/setModerationStatus", token=token, params={
            "id": comentario.externo_id, "moderationStatus": "heldForReview" if oculto else "published"})

    def excluir(self, conta, token, comentario):
        if comentario.nosso:
            http("DELETE", f"{YT}/comments", token=token, params={"id": comentario.externo_id})
        else:
            http("POST", f"{YT}/comments/setModerationStatus", token=token,
                 params={"id": comentario.externo_id, "moderationStatus": "rejected"})


class PerfilGoogle(_Google):
    chave, nome = "google", "Google (Perfil da Empresa)"
    descricao = "Perfil da empresa no Google e no Maps: publicar novidades e responder avaliações."
    recursos = frozenset({"publicar", "comentarios"})
    acoes_comentario = frozenset({"responder"})
    rotulo_conta = "local"
    escopos = ["https://www.googleapis.com/auth/business.manage"]

    def contas(self, cred):
        tk = cred["access"]
        contas = http("GET", "https://mybusinessaccountmanagement.googleapis.com/v1/accounts", token=tk).dados
        saida = []
        for a in contas.get("accounts") or []:
            r = http("GET", f"https://mybusinessbusinessinformation.googleapis.com/v1/{a['name']}/locations",
                     token=tk, params={"readMask": "name,title,storefrontAddress", "pageSize": 100}).dados
            for loc in r.get("locations") or []:
                cidade = (loc.get("storefrontAddress") or {}).get("locality", "")
                saida.append({"externo_id": f"{a['name']}/{loc['name']}", "nome": loc.get("title") or "Local",
                              "usuario": cidade})
        return saida

    def limites(self, texto, midias):
        erros = []
        if any(m.video for m in midias):
            erros.append("não publica vídeo")
        if len(midias) > 1:
            erros.append("aceita uma imagem só")
        if len(texto) > 1500:
            erros.append("o texto vai até 1.500 caracteres")
        if not texto.strip():
            erros.append("escreva o texto")
        return erros

    def publicar(self, ctx):
        corpo = {"languageCode": "pt-BR", "summary": ctx.texto[:1500], "topicType": "STANDARD"}
        if ctx.imagens:
            corpo["media"] = [{"mediaFormat": "PHOTO", "sourceUrl": ctx.link_midia(ctx.imagens[0])}]
        r = http("POST", f"{GBP_V4}/{ctx.conta.externo_id}/localPosts", token=ctx.token, corpo=corpo).dados
        return {"id": r.get("name", ""), "link": r.get("searchUrl", "")}

    def comentarios(self, conta, token):
        r = http("GET", f"{GBP_V4}/{conta.externo_id}/reviews", token=token,
                 params={"pageSize": 50, "orderBy": "updateTime desc"}).dados
        pub = {"id": f"{conta.externo_id}/reviews", "texto": f"Avaliações no Google · {conta.nome}", "link": "",
               "data": None}
        saida = []
        for a in r.get("reviews") or []:
            nome = a.get("name", "")
            saida.append({"pub": pub, "id": nome, "pai": "", "autor_id": "",
                          "autor": (a.get("reviewer") or {}).get("displayName") or "Cliente do Google",
                          "texto": a.get("comment") or "(avaliação sem comentário)", "data": _data(a.get("createTime")),
                          "nosso": False, "nota": ESTRELAS.get(a.get("starRating", ""))})
            if a.get("reviewReply"):
                rr = a["reviewReply"]
                saida.append({"pub": pub, "id": f"{nome}/reply", "pai": nome, "autor_id": "", "autor": conta.nome,
                              "texto": rr.get("comment", ""), "data": _data(rr.get("updateTime")), "nosso": True})
        return saida

    def responder(self, conta, token, comentario, texto):
        http("PUT", f"{GBP_V4}/{comentario.externo_id}/reply", token=token, corpo={"comment": texto[:4096]})
        return f"{comentario.externo_id}/reply"
