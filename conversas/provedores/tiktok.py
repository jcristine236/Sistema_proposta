"""TikTok: publicar vídeos e carrosséis de fotos (Content Posting API, postagem direta). A API não dá acesso aos
comentários. Antes da auditoria do app pelo TikTok, os posts saem como privados (só o dono vê)."""

import urllib.parse

from django.conf import settings

from conversas.provedores.base import ErroRede, Provedor, credencial_de_token, http, primeira_linha

API = "https://open.tiktokapis.com/v2"
PEDACO = 10 * 1024 * 1024
PEDACO_MAX = 64 * 1024 * 1024


def _req(metodo, caminho, token, corpo=None):
    r = http(metodo, f"{API}{caminho}", token=token, corpo=corpo, headers={"Content-Type": "application/json; charset=UTF-8"})
    erro = r.dados.get("error") or {}
    if erro.get("code") not in (None, "", "ok"):
        raise ErroRede(erro.get("message") or erro["code"], permissao="scope" in str(erro.get("code")) or
                       "access_token" in str(erro.get("code")), temporario="rate_limit" in str(erro.get("code")))
    return r.dados.get("data") or {}


class TikTok(Provedor):
    chave, nome = "tiktok", "TikTok"
    descricao = "Perfil: publicar vídeos e carrosséis de fotos."
    recursos = frozenset({"publicar"})
    rotulo_conta = "perfil"

    def configurado(self):
        return bool(settings.TIKTOK_CLIENT_KEY and settings.TIKTOK_CLIENT_SECRET)

    def url_login(self, retorno, estado, desafio):
        return "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode({
            "client_key": settings.TIKTOK_CLIENT_KEY, "scope": "user.info.basic,video.publish",
            "response_type": "code", "redirect_uri": retorno, "state": estado})

    def _token(self, form):
        r = http("POST", f"{API}/oauth/token/", form={**form, "client_key": settings.TIKTOK_CLIENT_KEY,
                                                      "client_secret": settings.TIKTOK_CLIENT_SECRET})
        if r.dados.get("error"):
            raise ErroRede(r.dados.get("error_description") or r.dados["error"], permissao=True)
        return credencial_de_token(r.dados)

    def trocar_codigo(self, codigo, retorno, verificador):
        return self._token({"grant_type": "authorization_code", "code": codigo, "redirect_uri": retorno})

    def renovar(self, cred):
        return self._token({"grant_type": "refresh_token", "refresh_token": cred.get("refresh", "")})

    def contas(self, cred):
        u = (_req("GET", "/user/info/?fields=open_id,display_name,username", cred["access"]).get("user") or {})
        return [{"externo_id": u.get("open_id", ""), "nome": u.get("display_name") or u.get("username") or "TikTok",
                 "usuario": u.get("username", "")}]

    def limites(self, texto, midias):
        erros = []
        videos = [m for m in midias if m.video]
        if not midias:
            erros.append("precisa de um vídeo ou de fotos")
        if videos and len(midias) > 1:
            erros.append("vídeo vai sozinho, sem fotos")
        if len(texto) > 2200:
            erros.append("a legenda vai até 2.200 caracteres")
        return erros

    def publicar(self, ctx):
        etapa = dict(ctx.etapa)
        if not etapa.get("publish_id"):
            opcoes = _req("POST", "/post/publish/creator_info/query/", ctx.token).get("privacy_level_options") or []
            privacidade = "PUBLIC_TO_EVERYONE" if "PUBLIC_TO_EVERYONE" in opcoes or not opcoes else opcoes[0]
            if ctx.videos:
                conteudo = ctx.ler(ctx.videos[0])
                n = len(conteudo)
                pedaco = n if n <= PEDACO_MAX else PEDACO
                total = max(1, n // pedaco)
                d = _req("POST", "/post/publish/video/init/", ctx.token, {
                    "post_info": {"title": ctx.texto[:2200], "privacy_level": privacidade, "disable_comment": False,
                                  "disable_duet": False, "disable_stitch": False},
                    "source_info": {"source": "FILE_UPLOAD", "video_size": n, "chunk_size": pedaco,
                                    "total_chunk_count": total}})
                for i in range(total):
                    ini = i * pedaco
                    fim = n if i == total - 1 else ini + pedaco
                    http("PUT", d["upload_url"], bruto=conteudo[ini:fim], tipo=ctx.videos[0].mime, timeout=600,
                         headers={"Content-Range": f"bytes {ini}-{fim - 1}/{n}"})
            else:
                d = _req("POST", "/post/publish/content/init/", ctx.token, {
                    "post_info": {"title": primeira_linha(ctx.texto, 90), "description": ctx.texto[:4000],
                                  "privacy_level": privacidade, "disable_comment": False, "auto_add_music": True},
                    "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0,
                                    "photo_images": [ctx.link_midia(m) for m in ctx.imagens]},
                    "post_mode": "DIRECT_POST", "media_type": "PHOTO"})
            etapa["publish_id"] = d["publish_id"]
        st = _req("POST", "/post/publish/status/fetch/", ctx.token, {"publish_id": etapa["publish_id"]})
        if st.get("status") == "FAILED":
            raise ErroRede(f"o TikTok recusou ({st.get('fail_reason') or 'sem motivo'})")
        if st.get("status") != "PUBLISH_COMPLETE":
            return {"esperar": etapa}
        ids = st.get("publicaly_available_post_id") or []
        if ids:
            return {"id": str(ids[0]), "link": f"https://www.tiktok.com/@{ctx.conta.usuario}/video/{ids[0]}"}
        return {"id": etapa["publish_id"], "link": ""}  # publicado como privado (app ainda não auditado)
