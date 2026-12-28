"""LinkedIn: páginas de empresa (Community Management API). Publica texto, imagens e vídeo; traz e responde
comentários das publicações da página."""

import re
import urllib.parse
from datetime import UTC, datetime

from django.conf import settings

from conversas.provedores.base import ErroRede, Provedor, credencial_de_token, http, primeira_linha

API = "https://api.linkedin.com/rest"
OAUTH = "https://www.linkedin.com/oauth/v2"
ESCOPOS = "rw_organization_admin r_organization_social w_organization_social"
TEXTO_MAX = 3000


def _h():
    return {"LinkedIn-Version": settings.LINKEDIN_VERSAO or "202506", "X-Restli-Protocol-Version": "2.0.0"}


def _q(urn: str) -> str:
    return urllib.parse.quote(urn, safe="")


def texto_linkedin(texto: str) -> str:
    """O LinkedIn interpreta alguns caracteres (formato "little text"): escapa e mantém as #hashtags."""
    t = re.sub(r"([\\|{}@\[\]()<>*_~])", r"\\\1", texto or "")
    return re.sub(r"#(\w+)", r"{hashtag|\\#|\1}", t)


def _data(ms) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, tz=UTC) if ms else datetime.now(tz=UTC)


class LinkedIn(Provedor):
    chave, nome = "linkedin", "LinkedIn"
    descricao = "Páginas de empresa: publicar posts e responder comentários."
    recursos = frozenset({"publicar", "comentarios"})
    acoes_comentario = frozenset({"responder", "excluir"})
    rotulo_conta = "página"

    def configurado(self):
        return bool(settings.LINKEDIN_CLIENT_ID and settings.LINKEDIN_CLIENT_SECRET)

    def url_login(self, retorno, estado, desafio):
        return f"{OAUTH}/authorization?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": settings.LINKEDIN_CLIENT_ID, "redirect_uri": retorno,
            "state": estado, "scope": ESCOPOS})

    def _token(self, form):
        r = http("POST", f"{OAUTH}/accessToken", form={**form, "client_id": settings.LINKEDIN_CLIENT_ID,
                                                         "client_secret": settings.LINKEDIN_CLIENT_SECRET})
        return credencial_de_token(r.dados)

    def trocar_codigo(self, codigo, retorno, verificador):
        return self._token({"grant_type": "authorization_code", "code": codigo, "redirect_uri": retorno})

    def renovar(self, cred):
        if not cred.get("refresh"):
            raise ErroRede("sem renovação", permissao=True)
        return self._token({"grant_type": "refresh_token", "refresh_token": cred["refresh"]})

    def contas(self, cred):
        tk = cred["access"]
        acl = http("GET", f"{API}/organizationAcls", token=tk, headers=_h(),
                   params={"q": "roleAssignee", "role": "ADMINISTRATOR", "state": "APPROVED"}).dados
        saida = []
        for e in acl.get("elements") or []:
            urn = e.get("organization") or e.get("organizationTarget") or ""
            oid = urn.rsplit(":", 1)[-1]
            if not oid.isdigit():
                continue
            o = http("GET", f"{API}/organizations/{oid}", token=tk, headers=_h()).dados
            saida.append({"externo_id": urn, "nome": o.get("localizedName") or f"Página {oid}",
                          "usuario": o.get("vanityName") or ""})
        return saida

    # --- publicar
    def limites(self, texto, midias):
        erros = []
        if len(texto) > TEXTO_MAX:
            erros.append(f"o texto vai até {TEXTO_MAX} caracteres")
        if any(m.video for m in midias) and len(midias) > 1:
            erros.append("vídeo vai sozinho, sem imagens")
        if not texto.strip() and not midias:
            erros.append("escreva o texto")
        return erros

    def _subir_imagem(self, ctx, m) -> str:
        r = http("POST", f"{API}/images?action=initializeUpload", token=ctx.token, headers=_h(),
                 corpo={"initializeUploadRequest": {"owner": ctx.conta.externo_id}}).dados.get("value") or {}
        http("PUT", r["uploadUrl"], token=ctx.token, bruto=ctx.ler(m), tipo=m.mime, timeout=120)
        return r["image"]

    def _subir_video(self, ctx, m) -> str:
        conteudo = ctx.ler(m)
        v = http("POST", f"{API}/videos?action=initializeUpload", token=ctx.token, headers=_h(), corpo={
            "initializeUploadRequest": {"owner": ctx.conta.externo_id, "fileSizeBytes": len(conteudo),
                                        "uploadCaptions": False, "uploadThumbnail": False}}).dados.get("value") or {}
        partes = []
        for i in v.get("uploadInstructions") or []:
            pedaco = conteudo[int(i["firstByte"]):int(i["lastByte"]) + 1]
            r = http("PUT", i["uploadUrl"], bruto=pedaco, tipo="application/octet-stream", timeout=300)
            partes.append(r.headers.get("etag", ""))
        http("POST", f"{API}/videos?action=finalizeUpload", token=ctx.token, headers=_h(), corpo={
            "finalizeUploadRequest": {"video": v["video"], "uploadToken": v.get("uploadToken", ""),
                                      "uploadedPartIds": partes}})
        return v["video"]

    def publicar(self, ctx):
        etapa = dict(ctx.etapa)
        conteudo = None
        if ctx.videos:
            if not etapa.get("video"):
                etapa["video"] = self._subir_video(ctx, ctx.videos[0])
            st = http("GET", f"{API}/videos/{_q(etapa['video'])}", token=ctx.token, headers=_h()).dados
            if st.get("status") == "PROCESSING_FAILED":
                raise ErroRede("o LinkedIn não conseguiu processar o vídeo")
            if st.get("status") not in (None, "AVAILABLE"):
                return {"esperar": etapa}
            conteudo = {"media": {"id": etapa["video"], "title": primeira_linha(ctx.texto, 100)}}
        elif ctx.imagens:
            ids = [self._subir_imagem(ctx, m) for m in ctx.imagens]
            conteudo = {"media": {"id": ids[0]}} if len(ids) == 1 else {"multiImage": {"images": [{"id": i} for i in ids]}}
        corpo = {"author": ctx.conta.externo_id, "commentary": texto_linkedin(ctx.texto), "visibility": "PUBLIC",
                 "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                                  "thirdPartyDistributionChannels": []},
                 "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
        if conteudo:
            corpo["content"] = conteudo
        r = http("POST", f"{API}/posts", token=ctx.token, headers=_h(), corpo=corpo)
        urn = r.headers.get("x-restli-id") or r.dados.get("id") or ""
        return {"id": urn, "link": f"https://www.linkedin.com/feed/update/{urn}/" if urn else ""}

    # --- comentários
    def comentarios(self, conta, token):
        org = conta.externo_id
        posts = http("GET", f"{API}/posts", token=token, headers=_h(),
                     params={"author": org, "q": "author", "count": 10}).dados.get("elements") or []
        saida = []
        for p in posts:
            urn = p.get("id") or ""
            pub = {"id": urn, "texto": (p.get("commentary") or "")[:500],
                   "link": f"https://www.linkedin.com/feed/update/{urn}/", "data": _data(p.get("createdAt"))}
            r = http("GET", f"{API}/socialActions/{_q(urn)}/comments", token=token, headers=_h(),
                     params={"count": 50}).dados
            for c in r.get("elements") or []:
                ator = c.get("actor") or ""
                saida.append({"pub": pub, "id": c.get("commentUrn") or c.get("$URN") or str(c.get("id")),
                              "pai": c.get("parentComment") or "", "autor_id": ator,
                              "autor": conta.nome if ator == org else "Membro do LinkedIn",
                              "texto": (c.get("message") or {}).get("text", ""),
                              "data": _data((c.get("created") or {}).get("time")), "nosso": ator == org})
        return saida

    def responder(self, conta, token, comentario, texto):
        alvo = comentario.externo_id
        r = http("POST", f"{API}/socialActions/{_q(alvo)}/comments", token=token, headers=_h(), corpo={
            "actor": conta.externo_id, "object": comentario.publicacao.externo_id, "parentComment": alvo,
            "message": {"text": texto}})
        return r.headers.get("x-restli-id") or r.dados.get("commentUrn") or r.dados.get("id") or ""

    def excluir(self, conta, token, comentario):
        m = re.search(r",(\d+)\)$", comentario.externo_id)
        cid = m.group(1) if m else comentario.externo_id
        http("DELETE", f"{API}/socialActions/{_q(comentario.publicacao.externo_id)}/comments/{cid}", token=token,
             headers=_h(), params={"actor": conta.externo_id})
