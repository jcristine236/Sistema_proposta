"""X (antigo Twitter): publicar posts com texto e até 4 imagens. A API do X é paga pela plataforma conforme o uso;
ler respostas custa caro, então os comentários ficam no app do X."""

import urllib.parse

from django.conf import settings

from conversas.provedores.base import ErroRede, Provedor, credencial_de_token, http, multipart

API = "https://api.x.com/2"
TEXTO_MAX = 280


class X(Provedor):
    chave, nome = "x", "X (Twitter)"
    descricao = "Perfil: publicar posts com texto e imagens."
    recursos = frozenset({"publicar"})
    rotulo_conta = "perfil"

    def configurado(self):
        return bool(settings.X_CLIENT_ID and settings.X_CLIENT_SECRET)

    def url_login(self, retorno, estado, desafio):
        return "https://x.com/i/oauth2/authorize?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": settings.X_CLIENT_ID, "redirect_uri": retorno,
            "scope": "tweet.read tweet.write users.read media.write offline.access", "state": estado,
            "code_challenge": desafio, "code_challenge_method": "S256"})

    def _token(self, form):
        r = http("POST", f"{API}/oauth2/token", form={**form, "client_id": settings.X_CLIENT_ID},
                 basic=(settings.X_CLIENT_ID, settings.X_CLIENT_SECRET))
        return credencial_de_token(r.dados)

    def trocar_codigo(self, codigo, retorno, verificador):
        return self._token({"grant_type": "authorization_code", "code": codigo, "redirect_uri": retorno,
                            "code_verifier": verificador})

    def renovar(self, cred):
        if not cred.get("refresh"):
            raise ErroRede("sem renovação", permissao=True)
        return self._token({"grant_type": "refresh_token", "refresh_token": cred["refresh"]})

    def contas(self, cred):
        u = http("GET", f"{API}/users/me", token=cred["access"]).dados.get("data") or {}
        return [{"externo_id": u.get("id", ""), "nome": u.get("name") or u.get("username", ""),
                 "usuario": u.get("username", "")}]

    def limites(self, texto, midias):
        erros = []
        if len(texto) > TEXTO_MAX:
            erros.append(f"o texto vai até {TEXTO_MAX} caracteres ({len(texto)} agora)")
        if any(m.video for m in midias):
            erros.append("vídeo não é aceito por aqui")
        elif len(midias) > 4:
            erros.append("até 4 imagens")
        if not texto.strip() and not midias:
            erros.append("escreva o texto")
        return erros

    def publicar(self, ctx):
        ids = []
        for m in ctx.imagens:
            corpo, tipo = multipart({"media_category": "tweet_image"}, [("media", m.nome or "imagem.jpg", m.mime,
                                                                          ctx.ler(m))])
            r = http("POST", f"{API}/media/upload", token=ctx.token, bruto=corpo, tipo=tipo, timeout=120).dados
            ids.append(str((r.get("data") or {}).get("id") or r.get("media_id_string") or ""))
        corpo = {"text": ctx.texto}
        if ids:
            corpo["media"] = {"media_ids": ids}
        r = http("POST", f"{API}/tweets", token=ctx.token, corpo=corpo).dados.get("data") or {}
        return {"id": r.get("id", ""), "link": f"https://x.com/{ctx.conta.usuario or 'i'}/status/{r.get('id', '')}"}
