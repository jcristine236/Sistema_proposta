"""Posts agendados no Facebook (página) e no Instagram (perfil profissional ligado à página).

Usa as páginas ligadas em Configurações → Redes sociais (conversas.ContaSocial, token no cofre).
A fila publica na hora marcada. O Instagram processa mídia de forma assíncrona: o CRM cria o contêiner,
volta a conferir a cada 30 segundos e publica quando fica pronto.

A Meta busca as imagens e vídeos por um link assinado (24 horas) no endereço público do CRM.
"""

import io
import logging
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.utils import timezone

from conversas import meta
from conversas.models import ContaSocial
from marketing.models import Post, PostDestino, PostMidia, SituacaoPost

log = logging.getLogger("marketing")

IMAGEM_MAX = 8 * 1024 * 1024
VIDEO_MAX = 100 * 1024 * 1024
MIDIAS_MAX = 10
LEGENDA_IG = 2200
HASHTAGS_IG = 30
TIPOS_IMAGEM = {"image/jpeg", "image/png", "image/webp", "image/gif"}
TIPOS_VIDEO = {"video/mp4", "video/quicktime"}
ESPERA_IG = 30  # segundos entre as conferências do processamento
TENTATIVAS_IG = 40  # ~20 minutos


class ErroPost(Exception):
    pass


# ------------------------------------------------------------------ mídias

def pasta():
    p = settings.UPLOAD_DIR / "marketing-posts"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _para_jpeg(conteudo: bytes) -> bytes:
    """O Instagram só aceita JPEG: PNG, WEBP e GIF viram JPEG (fundo branco onde era transparente)."""
    from PIL import Image

    with Image.open(io.BytesIO(conteudo)) as im:
        im.seek(0)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            fundo = Image.new("RGB", im.size, (255, 255, 255))
            fundo.paste(im, mask=im.split()[-1])
            im = fundo
        else:
            im = im.convert("RGB")
        if max(im.size) > 1440:
            im.thumbnail((1440, 1440))
        saida = io.BytesIO()
        im.save(saida, "JPEG", quality=90)
        return saida.getvalue()


def ler_midias(arquivos) -> list[dict]:
    lista = []
    for a in arquivos:
        if not a or not a.size:
            continue
        mime = (a.content_type or "").split(";")[0].lower()
        if mime not in TIPOS_IMAGEM | TIPOS_VIDEO:
            raise ErroPost(f"{a.name}: use imagens (JPG, PNG, WEBP) ou vídeo MP4/MOV.")
        limite = VIDEO_MAX if mime in TIPOS_VIDEO else IMAGEM_MAX
        if a.size > limite:
            raise ErroPost(f"{a.name}: maior que {limite // (1024 * 1024)} MB.")
        conteudo = a.read()
        nome = re.sub(r"[\x00-\x1f/\\]", "_", a.name or "midia")[:200]
        if mime in TIPOS_IMAGEM and mime != "image/jpeg":
            try:
                conteudo, mime = _para_jpeg(conteudo), "image/jpeg"
                nome = re.sub(r"\.\w+$", "", nome) + ".jpg"
            except Exception as e:
                raise ErroPost(f"{a.name}: não deu para abrir a imagem.") from e
        lista.append({"nome": nome, "mime": mime, "conteudo": conteudo})
    return lista


def guardar_midias(post: Post, midias: list[dict]) -> None:
    ordem = post.midias.count()
    for i, m in enumerate(midias):
        nome_arquivo = secrets.token_hex(16)
        with open(pasta() / nome_arquivo, "xb") as f:
            f.write(m["conteudo"])
        PostMidia.objects.create(post=post, arquivo=nome_arquivo, nome=m["nome"], mime=m["mime"],
                                 tamanho=len(m["conteudo"]), ordem=ordem + i)


def apagar_midia(m: PostMidia) -> None:
    (pasta() / m.arquivo).unlink(missing_ok=True)
    m.delete()


def base_publica(empresa) -> str:
    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL.rstrip("/")
    dominio = getattr(empresa, "dominio_propostas", "") or ""
    if dominio:
        return f"{settings.PUBLIC_PROTOCOL}://{dominio}"
    raise ErroPost("O CRM não tem endereço público configurado (PUBLIC_BASE_URL ou domínio das propostas): "
                   "a Meta precisa buscar as imagens por ele.")


def link_midia(empresa, m: PostMidia) -> str:
    return f"{base_publica(empresa)}/api/marketing/midia/{signing.dumps(m.id, salt='marketing-midia')}"


def midia_do_link(assinado: str) -> PostMidia | None:
    try:
        mid = signing.loads(assinado, salt="marketing-midia", max_age=86400)
    except signing.BadSignature:
        return None
    return PostMidia.objects.filter(pk=mid).first()


# ------------------------------------------------------------------ conferências antes de agendar

def destinos_possiveis(empresa) -> list[dict]:
    from conversas import provedores
    from conversas.models import NOMES_REDES, ContaRede

    saida = []
    for c in ContaSocial.objects.filter(empresa=empresa):
        saida.append({"valor": f"{c.id}:facebook", "rede": "facebook", "nome": c.page_nome or c.page_id, "conta": c,
                      "rede_nome": "Facebook"})
        if c.ig_id:
            saida.append({"valor": f"{c.id}:instagram", "rede": "instagram", "nome": f"@{c.ig_usuario}", "conta": c,
                          "rede_nome": "Instagram"})
    for c in ContaRede.objects.filter(empresa=empresa, publicar=True):
        prov = provedores.de(c.rede)
        if prov is None or "publicar" not in prov.recursos:
            continue
        if c.rede == "telegram" and not c.extra.get("canal_id"):
            continue
        nome = c.extra.get("canal_nome") if c.rede == "telegram" else c.nome
        saida.append({"valor": f"r{c.id}", "rede": c.rede, "nome": nome or c.nome, "conta_rede": c,
                      "rede_nome": NOMES_REDES.get(c.rede, c.rede)})
    return saida


def problemas(post: Post) -> list[str]:
    """O que impede publicar (mostrado antes de agendar)."""
    midias = list(post.midias.all())
    videos = [m for m in midias if m.video]
    redes = {d.rede for d in post.destinos.all()}
    erros = []
    if not redes:
        erros.append("Escolha onde publicar.")
    if not post.texto.strip() and not midias:
        erros.append("Escreva o texto ou ponha uma imagem.")
    if len(midias) > MIDIAS_MAX:
        erros.append(f"No máximo {MIDIAS_MAX} imagens ou vídeos.")
    if "instagram" in redes:
        if not midias:
            erros.append("O Instagram não publica só texto: ponha ao menos uma imagem ou um vídeo.")
        if len(post.texto) > LEGENDA_IG:
            erros.append(f"A legenda do Instagram vai até {LEGENDA_IG} caracteres ({len(post.texto)} agora).")
        if len(re.findall(r"#\w", post.texto)) > HASHTAGS_IG:
            erros.append(f"O Instagram aceita até {HASHTAGS_IG} hashtags.")
    if "facebook" in redes and videos and len(midias) > 1:
        erros.append("No Facebook, vídeo vai sozinho: tire as imagens ou faça um post só com o vídeo.")
    from conversas import provedores

    vistos = set()
    for d in post.destinos.all():
        prov = provedores.de(d.rede) if d.conta_rede_id or d.rede not in ("facebook", "instagram") else None
        if prov is None or d.rede in vistos:
            continue
        vistos.add(d.rede)
        for e in prov.limites(post.texto, midias):
            erros.append(f"{d.rede_nome}: {e}.")
    return erros


# ------------------------------------------------------------------ agendar

def agendar(post: Post) -> None:
    from fila.tarefas import enfileirar

    quando = post.agendado_para or timezone.now()
    post.situacao = SituacaoPost.AGENDADO
    post.agendado_para = quando
    post.save(update_fields=["situacao", "agendado_para"])
    PostDestino.objects.filter(post=post).exclude(situacao="publicado").update(situacao="", erro="", etapa={})
    enfileirar("marketing.publicar_post", empresa=post.empresa, executar_em=quando,
               chave=f"post:{post.id}:{int(quando.timestamp())}", post_id=post.id)


def cancelar(post: Post) -> None:
    post.situacao = SituacaoPost.RASCUNHO
    post.save(update_fields=["situacao"])


# ------------------------------------------------------------------ publicar

def publicar(post: Post) -> str:
    """Publica nos destinos que faltam. Devolve "fim" ou "esperar" (Instagram processando)."""
    from integracoes import cofre

    if post.situacao not in (SituacaoPost.AGENDADO, SituacaoPost.PUBLICANDO):
        return "fim"
    if post.agendado_para and post.agendado_para > timezone.now() + timedelta(seconds=60):
        return "fim"  # remarcado para depois: outro trabalho cuida
    Post.objects.filter(pk=post.pk).update(situacao=SituacaoPost.PUBLICANDO)
    midias = list(post.midias.all())
    esperar = False
    for d in post.destinos.select_related("conta", "conta_rede").all():
        if d.situacao in ("publicado", "falhou"):
            continue
        if d.rede not in ("facebook", "instagram"):
            esperar = _outra_rede(post, d, midias) or esperar
            continue
        if d.conta is None:
            _falhou(d, "A página foi desligada do CRM.")
            continue
        tk = (cofre.ler(post.empresa, d.conta.cofre) or {}).get("token", "")
        if not tk:
            _falhou(d, "Página sem acesso: conecte de novo em Configurações → Redes sociais.")
            continue
        try:
            if d.rede == "facebook":
                _facebook(post, d, tk, midias)
            elif _instagram(post, d, tk, midias) == "esperar":
                esperar = True
        except meta.ErroMeta as e:
            if e.temporario and d.etapa.get("tentativas_erro", 0) < 3:
                d.etapa = {**d.etapa, "tentativas_erro": d.etapa.get("tentativas_erro", 0) + 1}
                d.save(update_fields=["etapa"])
                esperar = True
            else:
                _falhou(d, _explicar(e))
        except ErroPost as e:
            _falhou(d, str(e))
    if esperar:
        return "esperar"
    _fechar(post)
    return "fim"


def _outra_rede(post, d, midias) -> bool:
    """Publica num destino fora da Meta. Devolve True se a rede ainda está processando."""
    from conversas import provedores

    conta = d.conta_rede
    if conta is None:
        _falhou(d, "A conta foi desligada do CRM.")
        return False
    prov = provedores.de(d.rede)
    try:
        ctx = provedores.Contexto(conta=conta, token=provedores.token(conta), texto=post.texto, midias=midias,
                                  etapa=d.etapa or {}, link_midia=lambda m: link_midia(post.empresa, m),
                                  ler=lambda m: (pasta() / m.arquivo).read_bytes())
        r = prov.publicar(ctx)
    except provedores.ErroRede as e:
        tentativas = (d.etapa or {}).get("tentativas_erro", 0)
        if e.temporario and tentativas < 3:
            d.etapa = {**(d.etapa or {}), "tentativas_erro": tentativas + 1}
            d.save(update_fields=["etapa"])
            return True
        _falhou(d, provedores.explicar(conta, e))
        return False
    except ErroPost as e:
        _falhou(d, str(e))
        return False
    if "esperar" in r:
        d.situacao, d.etapa = "processando", r["esperar"]
        d.save(update_fields=["situacao", "etapa"])
        return True
    _ok(d, str(r.get("id") or ""), r.get("link") or "")
    return False


def _explicar(e: meta.ErroMeta) -> str:
    texto = str(e)
    if e.codigo in (10, 200) or "permission" in texto.lower():
        return ("A Meta recusou por falta de permissão para publicar. Conecte a página de novo em "
                "Configurações → Redes sociais e aceite as permissões de publicação.")
    if e.codigo == 9 or "limit" in texto.lower():
        return "Limite de publicações da Meta atingido (o Instagram aceita até 50 por dia)."
    return texto


def _falhou(d: PostDestino, erro: str) -> None:
    d.situacao, d.erro = "falhou", erro[:300]
    d.save(update_fields=["situacao", "erro"])


def _ok(d: PostDestino, publicado_id: str, link: str) -> None:
    d.situacao, d.publicado_id, d.link, d.erro = "publicado", publicado_id[:300], link[:300], ""
    d.publicado_em, d.etapa = timezone.now(), {}
    d.save(update_fields=["situacao", "publicado_id", "link", "erro", "publicado_em", "etapa"])


def _fechar(post: Post) -> None:
    situacoes = [d.situacao for d in post.destinos.all()]
    if situacoes and all(s == "publicado" for s in situacoes):
        nova = SituacaoPost.PUBLICADO
    elif any(s == "publicado" for s in situacoes):
        nova = SituacaoPost.PARCIAL
    else:
        nova = SituacaoPost.FALHOU
    Post.objects.filter(pk=post.pk).update(situacao=nova, publicado_em=timezone.now()
                                           if nova != SituacaoPost.FALHOU else None)


def _facebook(post, d, tk, midias) -> None:
    pagina = d.conta.page_id
    texto = post.texto.strip()
    videos = [m for m in midias if m.video]
    if videos:
        r = meta._req(tk, "POST", f"{pagina}/videos", {"file_url": link_midia(post.empresa, videos[0]),
                                                       "description": texto}, timeout=120)
        _ok(d, r.get("id", ""), f"https://www.facebook.com/{pagina}/videos/{r.get('id', '')}")
        return
    if len(midias) == 1:
        r = meta._req(tk, "POST", f"{pagina}/photos", {"url": link_midia(post.empresa, midias[0]), "message": texto},
                      timeout=120)
        pid = r.get("post_id") or r.get("id", "")
    elif midias:
        fotos = []
        for m in midias:
            r = meta._req(tk, "POST", f"{pagina}/photos", {"url": link_midia(post.empresa, m), "published": False},
                          timeout=120)
            fotos.append({"media_fbid": r.get("id")})
        pid = meta._req(tk, "POST", f"{pagina}/feed", {"message": texto, "attached_media": fotos}).get("id", "")
    else:
        pid = meta._req(tk, "POST", f"{pagina}/feed", {"message": texto}).get("id", "")
    _ok(d, pid, f"https://www.facebook.com/{pid}")


def _instagram(post, d, tk, midias) -> str:
    ig = d.conta.ig_id
    if not ig:
        raise ErroPost("A página não tem mais Instagram profissional ligado.")
    if not midias:
        raise ErroPost("O Instagram não publica só texto.")
    etapa = dict(d.etapa or {})
    if not etapa.get("conteiner"):
        legenda = post.texto.strip()[:LEGENDA_IG]
        if len(midias) == 1:
            m = midias[0]
            corpo = {"caption": legenda}
            if m.video:
                corpo.update({"media_type": "REELS", "video_url": link_midia(post.empresa, m)})
            else:
                corpo["image_url"] = link_midia(post.empresa, m)
            etapa["conteiner"] = meta._req(tk, "POST", f"{ig}/media", corpo, timeout=120).get("id", "")
        else:
            filhos = []
            for m in midias:
                corpo = {"is_carousel_item": True}
                if m.video:
                    corpo.update({"media_type": "VIDEO", "video_url": link_midia(post.empresa, m)})
                else:
                    corpo["image_url"] = link_midia(post.empresa, m)
                filhos.append(meta._req(tk, "POST", f"{ig}/media", corpo, timeout=120).get("id", ""))
            etapa["conteiner"] = meta._req(tk, "POST", f"{ig}/media", {
                "media_type": "CAROUSEL", "children": ",".join(filhos), "caption": legenda}, timeout=120).get("id", "")
        if not etapa["conteiner"]:
            raise ErroPost("A Meta não aceitou a mídia.")
        etapa["tentativas"] = 0
    estado = meta._req(tk, "GET", etapa["conteiner"], params={"fields": "status_code,status"})
    codigo = (estado.get("status_code") or "").upper()
    if codigo in ("ERROR", "EXPIRED"):
        raise ErroPost(f"O Instagram não aceitou a mídia ({estado.get('status') or codigo}). "
                       "Confira o formato: imagem até 1440 px, vídeo MP4 de 3 s a 15 min.")
    if codigo not in ("FINISHED", "PUBLISHED"):
        etapa["tentativas"] = etapa.get("tentativas", 0) + 1
        if etapa["tentativas"] > TENTATIVAS_IG:
            raise ErroPost("O Instagram demorou demais para processar o vídeo. Tente de novo.")
        d.situacao, d.etapa = "processando", etapa
        d.save(update_fields=["situacao", "etapa"])
        return "esperar"
    mid = meta._req(tk, "POST", f"{ig}/media_publish", {"creation_id": etapa["conteiner"]}).get("id", "")
    try:
        link = meta._req(tk, "GET", mid, params={"fields": "permalink"}).get("permalink", "")
    except meta.ErroMeta:
        link = f"https://www.instagram.com/{d.conta.ig_usuario}/"
    _ok(d, mid, link)
    return "fim"
