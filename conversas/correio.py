"""E-mail em Conversas.

- `enviar`: e-mail escrito pelo vendedor no CRM (novo ou resposta). Sai da caixa dele no Microsoft 365
  (fica nos Itens Enviados do Outlook e responde na mesma conversa) ou pelo SMTP da empresa.
- `registrar_recebida`: chamada quando o Marketing lê a caixa de entrada. Guarda a mensagem inteira se
  for resposta a um envio nosso ou se vier de um contato (e-mails de fora dos contatos não entram).
- `registrar_enviada`: e-mail que o vendedor mandou pelo próprio Outlook para um contato (caixa sincronizada).
"""

import logging
import re
import smtplib
from datetime import datetime, timedelta

from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError, transaction
from django.utils import timezone

from contatos.models import Contato, Pessoa
from contatos.servicos import registrar_atividade
from conversas.models import Canal, Conversa, Direcao, Mensagem, Origem
from integracoes import cofre
from marketing import render
from marketing.envio import (_destino, assinatura_de, caixa_da_cadencia, conexao, config_de, dominio, email_valido,
                             normalizar, novo_token)
from marketing.models import CaixaEnvio, Envio, EstadoEnvio, Supressao
from nucleo.ids import novo_id
from nucleo.limite import permitir
from nucleo.models import Usuario

log = logging.getLogger("conversas")

LIMITE_DIA_USUARIO = 300
_PREFIXO = re.compile(r"^\s*((re|res|fw|fwd|enc|tr|aw|wg)\s*:\s*)+", re.I)


class ErroEnvio(Exception):
    pass


def assunto_base(assunto: str) -> str:
    return _PREFIXO.sub("", assunto or "").strip()[:250]


def texto_novo(texto: str) -> str:
    from marketing.caixa_entrada import texto_novo as corte

    return corte(texto)


def link(conversa) -> str:
    return f"/admin/conversas?c={conversa.id}"


# ------------------------------------------------------------------ quem é quem

def contato_do_email(empresa, email: str):
    """(contato, pessoa) donos deste e-mail, ou (None, None)."""
    email = normalizar(email)
    if not email:
        return None, None
    p = Pessoa.objects.filter(empresa=empresa, email__iexact=email, excluido_em__isnull=True) \
        .select_related("organizacao").first()
    if p:
        return p.organizacao, p
    c = Contato.objects.filter(empresa=empresa, email__iexact=email, excluido_em__isnull=True).first()
    return c, None


def usuario_da_caixa(caixa: str):
    return Usuario.objects.filter(email__iexact=caixa, ativo=True).first() if caixa else None


def _responsavel(caixa, contato, pessoa, padrao=None):
    if contato is None and pessoa is not None:
        contato = pessoa.organizacao
    return padrao or usuario_da_caixa(caixa) or (contato.dono if contato and contato.dono_id else None)


def caixa_do_usuario(empresa, usuario, config) -> tuple[str, str]:
    """(caixa, via) de onde sai o e-mail do vendedor: a dele no Microsoft 365, ou o SMTP da empresa."""
    from integracoes import microsoft

    from integracoes import contas

    if config.provedor != "teste" and config.canal_cadencias == "microsoft365" and microsoft.configurado(empresa):
        return normalizar(usuario.email), "microsoft365"
    propria = contas.conta_do(empresa, usuario) if config.provedor != "teste" else None
    if propria:
        return normalizar(propria.email), "conta"
    return caixa_da_cadencia(usuario, config), "smtp"


# ------------------------------------------------------------------ conversa e mensagem

def _conversa(empresa, *, caixa, chave, assunto, email, nome, contato, pessoa, responsavel, citados=(), envio=None):
    """Acha a conversa a que a mensagem pertence (pelas mensagens citadas, pelo envio ou pela chave) ou cria."""
    base = Mensagem.objects.filter(empresa=empresa).select_related("conversa")
    if citados:
        m = base.filter(message_id__in=list(citados)).order_by("-data").first()
        if m:
            return m.conversa
    if envio is not None:
        m = base.filter(envio=envio).first()
        if m:
            return m.conversa
    chave = (chave or "")[:300] or novo_id()
    c = Conversa.objects.filter(empresa=empresa, canal=Canal.EMAIL, caixa=caixa, chave=chave).first()
    if c:
        return c
    try:
        with transaction.atomic():
            return Conversa.objects.create(empresa=empresa, canal=Canal.EMAIL, caixa=caixa, chave=chave,
                                           assunto=assunto_base(assunto), email=normalizar(email)[:160],
                                           nome=(nome or "")[:200], contato=contato, pessoa=pessoa,
                                           responsavel=responsavel)
    except IntegrityError:
        return Conversa.objects.get(empresa=empresa, canal=Canal.EMAIL, caixa=caixa, chave=chave)


def _guardar(conversa, *, direcao, origem, de, para, assunto, texto, data, chave, message_id="", graph_id="",
             envio=None, autor=None, anexos=False) -> Mensagem | None:
    """Grava a mensagem (uma vez só) e atualiza o resumo da conversa."""
    empresa = conversa.empresa
    if message_id and Mensagem.objects.filter(empresa=empresa, message_id=message_id).exists():
        return None
    try:
        with transaction.atomic():
            m = Mensagem.objects.create(
                empresa=empresa, conversa=conversa, direcao=direcao, origem=origem, de=(de or "")[:200],
                para=", ".join(para)[:600] if isinstance(para, (list, tuple)) else (para or "")[:600],
                assunto=(assunto or "")[:250], texto=(texto or "")[:60000], data=data or timezone.now(),
                chave=(chave or message_id or novo_id())[:300], message_id=(message_id or "")[:300],
                graph_id=(graph_id or "")[:300], envio=envio, autor=autor, anexos=anexos)
    except IntegrityError:
        return None
    if conversa.ultima_em is None or m.data >= conversa.ultima_em:
        conversa.ultima_em, conversa.ultima_direcao = m.data, direcao
        conversa.previa = re.sub(r"\s+", " ", texto_novo(m.texto) or m.texto)[:200]
    if direcao == Direcao.ENTRADA:
        conversa.nao_lida, conversa.arquivada = True, False
    conversa.save(update_fields=["ultima_em", "ultima_direcao", "previa", "nao_lida", "arquivada"])
    return m


# ------------------------------------------------------------------ anexos

ANEXO_MAX = 15 * 1024 * 1024  # por arquivo, ao enviar
ANEXOS_TOTAL = 20 * 1024 * 1024  # por e-mail, ao enviar (limites dos servidores, com folga)
ANEXOS_QTD = 10
RECEBIDO_MAX = 25 * 1024 * 1024  # por arquivo trazido do Outlook
BLOQUEADAS = {"exe", "bat", "cmd", "com", "scr", "pif", "vbs", "vbe", "js", "jse", "wsf", "wsh", "msi", "msp",
              "ps1", "jar", "hta", "cpl", "lnk", "reg", "dll"}


def nome_seguro(nome: str) -> str:
    return re.sub(r"[\x00-\x1f/\\]", "_", (nome or "anexo").strip())[:200] or "anexo"


def ler_uploads(arquivos, whatsapp: bool = False) -> list[dict]:
    """Arquivos escolhidos no formulário → [{"nome", "mime", "conteudo"}], conferindo limites e tipos."""
    lista, total = [], 0
    if whatsapp:
        arquivos = [a for a in arquivos if a and a.size]
        if any(a.size > 16 * 1024 * 1024 for a in arquivos):
            raise ErroEnvio("O WhatsApp aceita arquivos de até 16 MB.")
    arquivos = [a for a in arquivos if a and a.size]
    if len(arquivos) > ANEXOS_QTD:
        raise ErroEnvio(f"No máximo {ANEXOS_QTD} anexos por e-mail.")
    for a in arquivos:
        nome = nome_seguro(a.name)
        if nome.rsplit(".", 1)[-1].lower() in BLOQUEADAS:
            raise ErroEnvio(f"“{nome}”: este tipo de arquivo é bloqueado pelos provedores de e-mail. Envie compactado "
                            "(.zip) ou por link.")
        if a.size > ANEXO_MAX:
            raise ErroEnvio(f"“{nome}” passa de 15 MB. Envie por link (OneDrive, Google Drive).")
        total += a.size
        if total > ANEXOS_TOTAL:
            raise ErroEnvio("Os anexos somam mais de 20 MB. Envie os maiores por link.")
        lista.append({"nome": nome, "mime": (a.content_type or "application/octet-stream")[:100],
                      "conteudo": b"".join(a.chunks())})
    return lista


def pasta_arquivos():
    from django.conf import settings

    pasta = settings.UPLOAD_DIR / "conversas"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def guardar_arquivos(mensagem, arquivos: list[dict]) -> int:
    import secrets

    from conversas.models import Arquivo

    pasta = pasta_arquivos()
    for a in arquivos:
        nome_arquivo = secrets.token_hex(16)
        with open(pasta / nome_arquivo, "xb") as saida:
            saida.write(a["conteudo"])
        Arquivo.objects.create(empresa=mensagem.empresa, mensagem=mensagem, arquivo=nome_arquivo,
                               nome=nome_seguro(a["nome"]), mime=(a.get("mime") or "application/octet-stream")[:100],
                               tamanho=len(a["conteudo"]))
    return len(arquivos)


def apagar_mensagem(m) -> None:
    """Desfaz uma mensagem que não chegou a sair (arquivos e resumo da conversa)."""
    pasta = pasta_arquivos()
    for a in m.arquivos.all():
        (pasta / a.arquivo).unlink(missing_ok=True)
    c = m.conversa
    m.delete()
    ultima = c.mensagens.order_by("-data").first()
    c.ultima_em = ultima.data if ultima else None
    c.ultima_direcao = ultima.direcao if ultima else ""
    c.previa = re.sub(r"\s+", " ", texto_novo(ultima.texto) or ultima.texto)[:200] if ultima else ""
    c.save(update_fields=["ultima_em", "ultima_direcao", "previa"])


def _anexos_recebidos(m, arquivos: list[dict]) -> None:
    """IMAP já traz os arquivos; do Microsoft 365 a fila baixa depois (não atrasa a leitura da caixa)."""
    from fila.tarefas import enfileirar

    if arquivos:
        guardar_arquivos(m, arquivos)
    elif m.anexos and m.graph_id:
        Mensagem.objects.filter(pk=m.pk).update(anexos_obs="baixando")
        enfileirar("conversas.baixar_anexos", empresa=m.empresa, chave=f"anexos:{m.id}", mensagem_id=m.id)


def baixar_anexos(m) -> int:
    """Traz do Microsoft 365 os arquivos anexos da mensagem (sem imagens da assinatura nem e-mails anexados)."""
    from integracoes import microsoft

    empresa, caixa = m.empresa, m.conversa.caixa
    ja = set(m.arquivos.values_list("nome", flat=True))
    trazidos, grandes = 0, 0
    for a in microsoft.anexos_da_mensagem(empresa, caixa, m.graph_id):
        if a.get("isInline") or a.get("@odata.type") != "#microsoft.graph.fileAttachment" or a.get("name") in ja:
            continue
        if (a.get("size") or 0) > RECEBIDO_MAX:
            grandes += 1
            continue
        try:
            conteudo = microsoft.baixar_anexo(empresa, caixa, m.graph_id, a["id"], RECEBIDO_MAX)
        except ValueError:
            grandes += 1
            continue
        trazidos += guardar_arquivos(m, [{"nome": a.get("name"), "mime": a.get("contentType"), "conteudo": conteudo}])
    obs = f"{grandes} arquivo(s) acima de 25 MB ficaram só no Outlook" if grandes else ""
    Mensagem.objects.filter(pk=m.pk).update(anexos_obs=obs)
    return trazidos


# ------------------------------------------------------------------ envio pelo CRM

def enviar(empresa, usuario, *, para: str, texto: str, assunto: str = "", nome: str = "", contato=None, pessoa=None,
           conversa: Conversa | None = None, rastrear: bool = True, anexos: list | None = None) -> Mensagem:
    """Envia agora (o vendedor espera o resultado). Erros viram ErroEnvio com a explicação."""
    from integracoes import microsoft

    config = config_de(empresa)
    if config is None:
        raise ErroEnvio("O envio de e-mail da empresa não está configurado (Configurações → Envio de e-mail).")
    para = normalizar(para)
    if not email_valido(para):
        raise ErroEnvio("E-mail do destinatário inválido.")
    texto = (texto or "").strip()
    if not texto:
        raise ErroEnvio("Escreva a mensagem.")
    if len(texto) > 20000:
        raise ErroEnvio("Mensagem longa demais (máximo de 20.000 caracteres).")
    sup = Supressao.objects.filter(empresa=empresa, email=para).first()
    if sup and sup.motivo in (Supressao.Motivo.DEVOLUCAO, Supressao.Motivo.RECLAMACAO):
        raise ErroEnvio("Este e-mail voltou como inexistente ou marcou nossas mensagens como spam: não dá para "
                        "enviar para ele. Confirme o endereço com o contato.")
    if not permitir(f"conversas-email:{usuario.pk}", LIMITE_DIA_USUARIO, 86400):
        raise ErroEnvio(f"Limite de {LIMITE_DIA_USUARIO} e-mails por dia por usuário atingido.")
    caixa, via = caixa_do_usuario(empresa, usuario, config)
    anterior = None
    if conversa is not None:
        contato, pessoa = contato or conversa.contato, pessoa or conversa.pessoa
        nome = nome or conversa.nome
        anterior = conversa.mensagens.exclude(message_id="").order_by("-data").first()
        assunto = assunto or f"RE: {conversa.assunto}"
    assunto = (assunto or "").strip()[:250]
    if not assunto:
        raise ErroEnvio("Escreva o assunto.")
    blocos = [{"tipo": "texto", "texto": texto}]
    envio = Envio.objects.create(empresa=empresa, contato=contato, pessoa=pessoa, email=para, nome=(nome or "")[:200],
                                 assunto=assunto, blocos=blocos, remetente=usuario, token=novo_token(), avulso=True)
    destino = _destino(envio)
    m = render.montar_pessoal(empresa, assunto, blocos, destino, assinatura=assinatura_de(empresa, usuario),
                              token=envio.token, rastrear_aberturas=rastrear)
    texto = render.preencher(texto, destino.valores(empresa))  # guarda como o cliente leu
    try:
        if via == "microsoft365":
            responder = anterior.graph_id if anterior and anterior.graph_id and conversa.caixa == caixa else None
            r = microsoft.enviar(empresa, caixa, assunto, m.html, para, nome, responder_a=responder, anexos=anexos or [])
            graph_id, msgid, chave = r.get("id", ""), r.get("internetMessageId", ""), r.get("conversationId", "")
        else:
            graph_id, msgid, chave = "", _smtp(empresa, config, caixa, usuario, assunto, m, para, nome, anterior,
                                               anexos or [], propria=via == "conta"), ""
    except microsoft.ErroMicrosoft as e:
        _falhou(envio, microsoft.explicar(e))
    except (smtplib.SMTPException, OSError, ValueError) as e:
        _falhou(envio, f"O servidor de e-mail recusou: {str(e)[:200]}")
    except Exception as e:  # configuração ausente (EnvioNaoConfigurado) e afins
        _falhou(envio, str(e)[:300] or "Não foi possível enviar.")
    agora = timezone.now()
    envio.estado, envio.enviado_em, envio.caixa = EstadoEnvio.ENVIADO, agora, caixa
    envio.message_id, envio.graph_id = msgid[:250], graph_id[:250]
    envio.conversa_id = (chave or (conversa.chave if conversa else "") or msgid)[:250]
    envio.save(update_fields=["estado", "enviado_em", "caixa", "message_id", "graph_id", "conversa_id"])
    CaixaEnvio.objects.get_or_create(empresa=empresa, email=caixa)  # para ler as respostas desta caixa
    if conversa is None:
        conversa = _conversa(empresa, caixa=caixa, chave=chave or msgid, assunto=assunto, email=para, nome=nome,
                             contato=contato, pessoa=pessoa, responsavel=usuario)
    msg = _guardar(conversa, direcao=Direcao.SAIDA, origem=Origem.CRM, de=caixa, para=[para], assunto=assunto,
                   texto=texto, data=agora, chave=f"crm:{envio.id}", message_id=msgid, graph_id=graph_id, envio=envio,
                   autor=usuario, anexos=bool(anexos))
    if msg is not None and anexos:
        guardar_arquivos(msg, anexos)
    conversa.nao_lida = False
    if conversa.responsavel_id is None:
        conversa.responsavel = usuario
    conversa.save(update_fields=["nao_lida", "responsavel"])
    registrar_atividade(empresa, titulo=f"E-mail enviado: {assunto}", texto=texto[:600], tipo="email",
                        modulo="conversas", link=link(conversa), autor=usuario,
                        contato_id=contato.id if contato else None, pessoa_id=pessoa.id if pessoa else None)
    return msg


def _falhou(envio, motivo: str):
    envio.estado, envio.erro = EstadoEnvio.FALHOU, motivo[:1000]
    envio.save(update_fields=["estado", "erro"])
    raise ErroEnvio(motivo)


def _smtp(empresa, config, caixa, usuario, assunto, m, para, nome, anterior, anexos, propria=False) -> str:
    from email.utils import make_msgid

    from integracoes import contas

    msgid = make_msgid(domain=dominio(caixa) or None)
    cab = {"Message-ID": msgid}
    if anterior and anterior.message_id:
        conversa = anterior.conversa
        raiz = conversa.chave if conversa.chave.startswith("<") else anterior.message_id
        cab["In-Reply-To"] = anterior.message_id
        cab["References"] = raiz if raiz == anterior.message_id else f"{raiz} {anterior.message_id}"
    nome_rem = usuario.nome if caixa == normalizar(usuario.email) else config.nome_remetente
    msg = EmailMultiAlternatives(subject=assunto, body=m.texto, from_email=f"{nome_rem} <{caixa}>",
                                 to=[f"{nome} <{para}>" if nome else para],
                                 connection=contas.conexao(contas.conta_do(empresa, usuario)) if propria else conexao(empresa, config),
                                 headers=cab)
    msg.attach_alternative(m.html, "text/html")
    for a in anexos:
        msg.attach(a["nome"], a["conteudo"], a["mime"])
    msg.send()
    return msgid


# ------------------------------------------------------------------ mensagens lidas das caixas

def _data(valor) -> datetime:
    if isinstance(valor, datetime):
        return valor
    try:
        return datetime.fromisoformat(valor) if valor else timezone.now()
    except ValueError:
        return timezone.now()


def caixa_aceita(empresa, caixa: str) -> bool:
    """Só entra em Conversas o que chega a uma caixa sincronizada pelo dono ou à caixa da empresa (IMAP).
    Respostas a envios nossos entram sempre."""
    if CaixaEnvio.objects.filter(empresa=empresa, email=caixa, sincronizar=True).exists():
        return True
    from integracoes.models import ContaEmail

    if caixa and ContaEmail.objects.filter(empresa=empresa, email=caixa, ativa=True, ler_respostas=True).exists():
        return True
    imap = cofre.ler(empresa, "email.imap") or {}
    return bool(caixa) and caixa == normalizar(imap.get("usuario"))


def registrar_recebida(empresa, d: dict, envio_id=None) -> Mensagem | None:
    envio = Envio.objects.filter(id=envio_id, empresa=empresa).select_related(
        "contato", "pessoa", "remetente", "campanha", "inscricao").first() if envio_id else None
    if envio is not None and (envio.contato_id or envio.pessoa_id):
        contato, pessoa = envio.contato, envio.pessoa
        if pessoa is not None and contato is None:
            contato = pessoa.organizacao
    else:
        contato, pessoa = contato_do_email(empresa, d.get("de"))
    if envio is None and contato is None and pessoa is None:
        return None  # e-mail de fora dos contatos: fica só no Outlook
    if envio is None and not caixa_aceita(empresa, d.get("caixa", "")):
        return None
    caixa = d.get("caixa", "")
    citados = list(d.get("ids_citados") or [])
    chave = d.get("conversa_id") or (citados[0] if citados else d.get("message_id"))
    responsavel = _responsavel(caixa, contato, pessoa, envio.remetente if envio else None)
    conversa = _conversa(empresa, caixa=caixa, chave=chave, assunto=d.get("assunto", ""), email=d.get("de", ""),
                         nome=d.get("nome_de", "") or (pessoa.nome if pessoa else ""), contato=contato, pessoa=pessoa,
                         responsavel=responsavel, citados=citados, envio=envio)
    if envio is not None and not envio.avulso and not conversa.mensagens.exists():
        _original_do_envio(conversa, envio)
    m = _guardar(conversa, direcao=Direcao.ENTRADA, origem=Origem.RECEBIDA, de=d.get("de", ""), para=d.get("para") or [],
                 assunto=d.get("assunto", ""), texto=d.get("texto", ""), data=_data(d.get("data")), chave=d.get("chave"),
                 message_id=d.get("message_id", ""), graph_id=d.get("graph_id", ""), anexos=bool(d.get("anexos")))
    if m is not None:
        _anexos_recebidos(m, d.get("arquivos") or [])
    if m is not None and envio is None:
        # resposta a envio já vai para a linha do tempo pelo Marketing ("Respondeu o e-mail")
        registrar_atividade(empresa, titulo=f"E-mail recebido: {m.assunto[:150]}", texto=texto_novo(m.texto)[:600],
                            tipo="email", modulo="conversas", link=link(conversa),
                            contato_id=contato.id if contato else None, pessoa_id=pessoa.id if pessoa else None)
    return m


def _original_do_envio(conversa, envio):
    """A conversa nasceu de uma resposta a cadência ou campanha: mostra o e-mail que foi."""
    from marketing.envio import mensagem as montar

    try:
        texto = montar(envio, envio.empresa.config_envio).texto
    except Exception:  # modelo apagado, configuração ausente...
        texto = ""
    _guardar(conversa, direcao=Direcao.SAIDA, origem=Origem.CAMPANHA if envio.campanha_id else Origem.CADENCIA,
             de=envio.caixa, para=[envio.email], assunto=envio.assunto, texto=texto or f"({envio.assunto})",
             data=envio.enviado_em or envio.criado_em, chave=f"envio:{envio.id}", message_id=envio.message_id,
             graph_id=envio.graph_id, envio=envio, autor=envio.remetente)


def registrar_enviada(empresa, r, usuario=None) -> Mensagem | None:
    """E-mail mandado pelo Outlook (Itens Enviados) para um contato. `r` é um caixa_entrada.Recebida."""
    msgid = r.message_id
    if msgid and (Mensagem.objects.filter(empresa=empresa, message_id=msgid).exists() or
                  Envio.objects.filter(empresa=empresa, message_id=msgid).exists()):
        return None  # já é nosso (CRM, cadência ou campanha)
    contato = pessoa = None
    email = ""
    for destino in r.para:
        contato, pessoa = contato_do_email(empresa, destino)
        if contato or pessoa:
            email = destino
            break
    if not (contato or pessoa):
        return None
    usuario = usuario or usuario_da_caixa(r.caixa)
    conversa = _conversa(empresa, caixa=r.caixa, chave=r.conversa_id or msgid, assunto=r.assunto, email=email,
                         nome=pessoa.nome if pessoa else (contato.responsavel or contato.organizacao),
                         contato=contato, pessoa=pessoa, responsavel=_responsavel(r.caixa, contato, pessoa, usuario),
                         citados=r.ids_citados)
    m = _guardar(conversa, direcao=Direcao.SAIDA, origem=Origem.OUTLOOK, de=r.caixa, para=r.para, assunto=r.assunto,
                 texto=r.texto, data=r.data, chave=r.chave, message_id=msgid, graph_id=r.graph_id, autor=usuario,
                 anexos=r.anexos)
    if m is not None:
        _anexos_recebidos(m, r.arquivos)
        registrar_atividade(empresa, titulo=f"E-mail enviado pelo Outlook: {m.assunto[:150]}",
                            texto=texto_novo(m.texto)[:600], tipo="email", modulo="conversas", link=link(conversa),
                            autor=usuario, contato_id=contato.id if contato else None,
                            pessoa_id=pessoa.id if pessoa else None)
    return m


def ler_enviados(empresa, caixa: CaixaEnvio, desde=None) -> int:
    """Traz os e-mails que o dono da caixa mandou pelo Outlook a contatos."""
    from datetime import UTC

    from integracoes import microsoft
    from marketing.caixa_entrada import _de_graph

    inicio = timezone.now()
    desde = desde or (caixa.ultima_leitura_enviados_em or inicio - timedelta(days=3)) - timedelta(minutes=10)
    try:
        lista = microsoft.enviadas(empresa, caixa.email, desde.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), limite=500)
    except microsoft.ErroMicrosoft as e:
        CaixaEnvio.objects.filter(pk=caixa.pk).update(erro_leitura=microsoft.explicar(e)[:300])
        if e.temporario:
            raise
        return 0
    usuario = usuario_da_caixa(caixa.email)
    n = sum(1 for m in lista if registrar_enviada(empresa, _de_graph(caixa.email, m), usuario))
    CaixaEnvio.objects.filter(pk=caixa.pk).update(ultima_leitura_enviados_em=inicio)
    return n


def importar_historico(empresa, caixa: CaixaEnvio, dias: int = 30) -> int:
    """Ao ligar a sincronização: traz as conversas com contatos dos últimos `dias` (entrada e enviados)."""
    from datetime import UTC

    from integracoes import microsoft
    from marketing import caixa_entrada as cx

    desde = timezone.now() - timedelta(days=dias)
    texto_desde = desde.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    n = 0
    for m in microsoft.recebidas(empresa, caixa.email, texto_desde, limite=500):
        r = cx._de_graph(caixa.email, m)
        tipo = cx.classificar(r)
        if tipo not in (cx.Tipo.RESPOSTA, cx.Tipo.SAIDA):
            continue
        envio = cx.localizar(empresa, r, tipo)
        if registrar_recebida(empresa, r.como_dict(), envio.id if envio else None):
            n += 1
    n += ler_enviados(empresa, caixa, desde=desde)
    return n
