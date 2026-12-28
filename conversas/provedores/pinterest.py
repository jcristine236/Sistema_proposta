"""Pinterest: publicar pins (uma imagem ou carrossel de 2 a 5) numa pasta escolhida."""

import re
import urllib.parse

from django.conf import settings

from conversas.provedores.base import ErroRede, Provedor, credencial_de_token, http, primeira_linha

API = "https://api.pinterest.com/v5"


class Pinterest(Provedor):
    chave, nome = "pinterest", "Pinterest"
    descricao = "Pastas: publicar pins com imagem (um ou carrossel)."
    recursos = frozenset({"publicar"})
    rotulo_conta = "pasta"

    def configurado(self):
        return bool(settings.PINTEREST_APP_ID and settings.PINTEREST_APP_SECRET)

    def url_login(self, retorno, estado, desafio):
        return "https://www.pinterest.com/oauth/?" + urllib.parse.urlencode({
            "client_id": settings.PINTEREST_APP_ID, "redirect_uri": retorno, "response_type": "code",
            "scope": "boards:read,pins:read,pins:write,user_accounts:read", "state": estado})

    def _token(self, form):
        r = http("POST", f"{API}/oauth/token", form=form,
                 basic=(settings.PINTEREST_APP_ID, settings.PINTEREST_APP_SECRET))
        return credencial_de_token(r.dados)

    def trocar_codigo(self, codigo, retorno, verificador):
        return self._token({"grant_type": "authorization_code", "code": codigo, "redirect_uri": retorno})

    def renovar(self, cred):
        if not cred.get("refresh"):
            raise ErroRede("sem renovação", permissao=True)
        return self._token({"grant_type": "refresh_token", "refresh_token": cred["refresh"]})

    def contas(self, cred):
        tk = cred["access"]
        usuario = http("GET", f"{API}/user_account", token=tk).dados.get("username", "")
        pastas = http("GET", f"{API}/boards", token=tk, params={"page_size": 100}).dados.get("items") or []
        return [{"externo_id": b["id"], "nome": b.get("name") or "Pasta", "usuario": usuario} for b in pastas]

    def limites(self, texto, midias):
        erros = []
        if not midias or any(m.video for m in midias):
            erros.append("precisa de imagem (vídeo não é aceito por aqui)")
        elif len(midias) > 5:
            erros.append("até 5 imagens")
        if len(texto) > 800:
            erros.append("a descrição vai até 800 caracteres")
        return erros

    def publicar(self, ctx):
        urls = [ctx.link_midia(m) for m in ctx.imagens]
        fonte = ({"source_type": "image_url", "url": urls[0]} if len(urls) == 1 else
                 {"source_type": "multiple_image_urls", "items": [{"url": u} for u in urls]})
        corpo = {"board_id": ctx.conta.externo_id, "title": primeira_linha(ctx.texto, 100),
                 "description": ctx.texto[:800], "media_source": fonte}
        link = re.search(r"https?://\S+", ctx.texto or "")
        if link:
            corpo["link"] = link.group(0)[:2000]
        r = http("POST", f"{API}/pins", token=ctx.token, corpo=corpo).dados
        return {"id": r.get("id", ""), "link": f"https://www.pinterest.com/pin/{r.get('id', '')}/"}
