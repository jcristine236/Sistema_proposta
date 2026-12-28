"""Regras do assistente: junta o histórico do lead em todos os canais, calcula quando ele costuma responder,
pede a sugestão à IA, guarda e acompanha (vence quando a conversa anda)."""

import logging
from collections import Counter
from datetime import datetime, time, timedelta
from decimal import Decimal
from statistics import median

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from assistente import ia
from assistente.models import (ConfigIA, FimSequencia, Material, PacoteIA, Situacao, SituacaoPacote, Sugestao, Tipo,
                               TipoMaterial, UsoIA)
from conversas import correio
from conversas.models import Conversa, Direcao, Mensagem
from nucleo.eventos import consultar

log = logging.getLogger(__name__)

DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
NOMES_CANAL = {"email": "E-mail", "whatsapp": "WhatsApp", "messenger": "Facebook Messenger",
               "instagram": "Instagram Direct", "telegram": "Telegram"}
OBS_CANAL = {
    "whatsapp": "no WhatsApp oficial, passadas 24h da última mensagem do lead, só dá para enviar modelo aprovado",
    "messenger": "mensagem livre só até 24h depois da última mensagem do lead (até 7 dias como atendimento humano)",
    "instagram": "mensagem livre só até 24h depois da última mensagem do lead (até 7 dias como atendimento humano)",
    "telegram": "sem prazo, mas só para quem já falou com o bot",
}
LIMITE_HISTORICO = 40
CORTE_TEXTO = 1500


def config(empresa) -> ConfigIA:
    cfg, _ = ConfigIA.objects.get_or_create(empresa=empresa)
    return cfg


def mes_atual() -> str:
    return timezone.localdate().strftime("%Y-%m")


def uso(empresa) -> UsoIA | None:
    return UsoIA.objects.filter(empresa=empresa, mes=mes_atual()).first()


def _contar_uso(empresa, gasto: dict, sugestao: bool = True):
    """Soma tokens e custo do mês; `sugestao=False` para chamada cobrada que não virou sugestão (não gasta cota)."""
    UsoIA.objects.get_or_create(empresa=empresa, mes=mes_atual())
    campos = {"tokens_entrada": F("tokens_entrada") + gasto.get("entrada", 0),
              "tokens_saida": F("tokens_saida") + gasto.get("saida", 0),
              "tokens_cache_leitura": F("tokens_cache_leitura") + gasto.get("cache_leitura", 0),
              "tokens_cache_escrita": F("tokens_cache_escrita") + gasto.get("cache_escrita", 0),
              "custo_usd": F("custo_usd") + ia.custo_usd(gasto)}
    if sugestao:
        campos["sugestoes"] = F("sugestoes") + 1
    else:
        campos["falhas"] = F("falhas") + 1
    UsoIA.objects.filter(empresa=empresa, mes=mes_atual()).update(**campos)
    if sugestao:
        avisar_consumo(empresa)


def cota(empresa, mes: str | None = None) -> dict:
    """Cota do mês: a do plano (ou o limite interno, sem plano) mais os pacotes liberados."""
    mes = mes or mes_atual()
    cfg = config(empresa)
    base = cfg.plano.sugestoes_mes if cfg.plano_id else cfg.limite_mes
    extras = sum(PacoteIA.objects.filter(empresa=empresa, mes=mes, situacao=SituacaoPacote.LIBERADO)
                 .values_list("sugestoes", flat=True))
    u = UsoIA.objects.filter(empresa=empresa, mes=mes).first()
    usadas = u.sugestoes if u else 0
    total = base + extras
    return {"plano": cfg.plano, "base": base, "extras": extras, "total": total, "usadas": usadas,
            "restam": max(total - usadas, 0), "pct": min(round(usadas * 100 / total), 100) if total else 100,
            "uso": u, "pedido": PacoteIA.objects.filter(empresa=empresa, situacao=SituacaoPacote.PEDIDO).first()}


def modelo_da_empresa(empresa) -> str:
    cfg = config(empresa)
    return ia.modelo_do_plano(cfg.plano.modelo if cfg.plano_id else "padrao")


def disponivel(empresa) -> str:
    """'' se dá para gerar agora; senão o motivo, para mostrar na tela."""
    if not ia.configurada():
        return "O assistente de IA ainda não foi ligado nesta instalação."
    cfg = config(empresa)
    if not cfg.ativo:
        return "O assistente de IA está desligado para esta empresa (Configurações → Assistente de IA)."
    c = cota(empresa)
    if c["usadas"] >= c["total"]:
        return (f"As {c['total']} sugestões do mês acabaram. Solicite mais em "
                "Configurações → Assistente de IA.")
    return ""


def _enviar(para, assunto, texto):
    from django.conf import settings
    from django.core.mail import send_mail

    destinos = [d.strip() for d in (para or "").replace(";", ",").split(",") if d.strip()]
    if destinos:
        try:
            send_mail(assunto, texto, settings.DEFAULT_FROM_EMAIL, destinos, fail_silently=True)
        except Exception:  # aviso por e-mail nunca derruba a sugestão
            log.exception("Assistente: falha ao avisar consumo")


def avisar_consumo(empresa):
    """Avisa a empresa (uma vez por mês) aos 80% e aos 100% da cota; aos 100%, também a plataforma."""
    from django.conf import settings

    c = cota(empresa)
    u = c["uso"]
    if u is None or not c["total"]:
        return
    if c["usadas"] >= c["total"] and not u.avisou_100:
        if UsoIA.objects.filter(id=u.id, avisou_100=False).update(avisou_100=True, avisou_80=True):
            texto = (f"As {c['total']} sugestões de IA de {mes_atual()} acabaram. Para continuar recebendo sugestões "
                     "neste mês, solicite mais sugestões em Configurações → Assistente de IA.")
            _enviar(empresa.email_notificacao, "Assistente de IA: a cota do mês acabou", texto)
            _enviar(settings.IA_AVISO_EMAIL, f"[{empresa.nome}] cota de IA esgotada",
                    f"{empresa.nome} usou as {c['total']} sugestões de {mes_atual()}. Oportunidade de pacote extra.")
    elif c["usadas"] * 100 >= c["total"] * 80 and not u.avisou_80:
        if UsoIA.objects.filter(id=u.id, avisou_80=False).update(avisou_80=True):
            _enviar(empresa.email_notificacao, "Assistente de IA: 80% da cota do mês",
                    f"Vocês já usaram {c['usadas']} de {c['total']} sugestões de IA em {mes_atual()}. "
                    "Se precisar de mais, solicite em Configurações → Assistente de IA.")


def pedir_pacote(empresa, usuario) -> PacoteIA:
    """O cliente pede mais sugestões; fica pendente até o superadministrador liberar."""
    from django.conf import settings

    pendente = PacoteIA.objects.filter(empresa=empresa, situacao=SituacaoPacote.PEDIDO).first()
    if pendente:
        return pendente
    cfg = config(empresa)
    qtd, preco = (cfg.plano.pacote_sugestoes, cfg.plano.pacote_preco) if cfg.plano_id else (100, 0)
    p = PacoteIA.objects.create(empresa=empresa, mes=mes_atual(), sugestoes=qtd, preco=preco, pedido_por=usuario)
    _enviar(settings.IA_AVISO_EMAIL, f"[{empresa.nome}] pedido de pacote extra de IA",
            f"{usuario.nome if usuario else 'Alguém'} pediu +{qtd} sugestões de IA para {empresa.nome} "
            f"(preço de tabela R$ {preco}). Combine com o cliente e libere em Configurações → Planos da IA.")
    return p


def liberar_pacote(pacote: PacoteIA, usuario, liberar: bool = True) -> PacoteIA:
    pacote.situacao = SituacaoPacote.LIBERADO if liberar else SituacaoPacote.RECUSADO
    pacote.liberado_por, pacote.liberado_em = usuario, timezone.now()
    if liberar:
        pacote.mes = mes_atual()
    pacote.save()
    if liberar:
        UsoIA.objects.filter(empresa=pacote.empresa, mes=pacote.mes).update(avisou_100=False, avisou_80=False)
    return pacote


def cotacao() -> Decimal:
    from django.conf import settings

    try:
        return Decimal(str(settings.IA_COTACAO_DOLAR or "0"))
    except ArithmeticError:
        return Decimal(0)


def painel_plataforma(mes: str | None = None) -> list[dict]:
    """Por empresa: plano, cota, uso, custo real da IA e receita do mês (para ver a margem)."""
    from nucleo.models import Empresa

    mes = mes or mes_atual()
    dolar = cotacao()
    linhas = []
    for e in Empresa.objects.order_by("nome"):
        c = cota(e, mes)
        u = c["uso"]
        custo = ((u.custo_usd if u else Decimal(0)) * dolar).quantize(Decimal("0.01"))
        pacotes = sum(PacoteIA.objects.filter(empresa=e, mes=mes, situacao=SituacaoPacote.LIBERADO)
                      .values_list("preco", flat=True)) or Decimal(0)
        receita = (c["plano"].preco_mensal if c["plano"] else Decimal(0)) + pacotes
        linhas.append({"empresa": e, "cota": c, "custo_usd": u.custo_usd if u else Decimal(0), "custo": custo,
                       "receita": receita, "margem": receita - custo,
                       "margem_pct": round((receita - custo) * 100 / receita) if receita else None,
                       "por_sugestao": (custo / u.sugestoes).quantize(Decimal("0.01")) if u and u.sugestoes else None,
                       "falhas": u.falhas if u else 0})
    return linhas


# ---- Leitura do lead ------------------------------------------------------------------------------

def conversas_do_lead(conversa):
    """A conversa e as outras do mesmo lead (a pessoa, ou a empresa dela), em qualquer canal."""
    filtro = Q(id=conversa.id)
    if conversa.pessoa_id:
        filtro |= Q(pessoa_id=conversa.pessoa_id)
    elif conversa.contato_id:
        filtro |= Q(contato_id=conversa.contato_id) | Q(pessoa__organizacao_id=conversa.contato_id)
    return Conversa.objects.filter(filtro, empresa=conversa.empresa)


def mensagens_do_lead(conversa, limite=LIMITE_HISTORICO) -> list:
    ms = (Mensagem.objects.filter(empresa=conversa.empresa, conversa__in=conversas_do_lead(conversa))
          .select_related("conversa", "autor").order_by("-data")[:limite])
    return list(reversed(list(ms)))


def padrao_de_resposta(mensagens) -> dict:
    """Quando o lead costuma responder (horas e dias, no fuso local) e quanto demora."""
    horas, dias, demoras = Counter(), Counter(), []
    ultima_nossa = None
    for m in mensagens:
        local = timezone.localtime(m.data)
        if m.direcao == Direcao.ENTRADA:
            horas[local.hour] += 1
            dias[local.weekday()] += 1
            if ultima_nossa is not None:
                demoras.append((m.data - ultima_nossa).total_seconds() / 3600)
                ultima_nossa = None
        else:
            ultima_nossa = ultima_nossa or m.data
    return {"horas": [h for h, _ in horas.most_common(3)], "dias": [d for d, _ in dias.most_common(2)],
            "demora_h": round(median(demoras), 1) if demoras else None, "respostas": sum(horas.values())}


def _dia_util(d) -> bool:
    return d.weekday() < 5


def melhor_horario(cfg, padrao: dict, agora=None, ja=False):
    """Próximo horário bom para chamar: a hora em que o lead costuma responder dentro do horário comercial,
    em dia útil; sem histórico, 10h. Com `ja`, agora mesmo se estiver no horário comercial."""
    agora = timezone.localtime(agora or timezone.now())
    inicio, fim = min(cfg.hora_inicio, 23), max(min(cfg.hora_fim, 24), cfg.hora_inicio + 1)
    if ja and _dia_util(agora) and inicio <= agora.hour < fim:
        return agora.replace(second=0, microsecond=0)
    hora = next((h for h in padrao.get("horas", []) if inicio <= h < fim), None)
    hora = hora if hora is not None else min(max(10, inicio), fim - 1)
    dia = agora.date()
    for _ in range(8):
        alvo = timezone.make_aware(datetime.combine(dia, time(hora, 0)))
        if _dia_util(dia) and alvo > agora + timedelta(minutes=15):
            return alvo
        dia += timedelta(days=1)
    return agora


def _ler_horario(texto: str, cfg, padrao, agora, ja):
    """O horário que a IA escolheu, se fizer sentido (no futuro próximo); senão o calculado."""
    agora = timezone.localtime(agora)
    try:
        alvo = timezone.make_aware(datetime.strptime((texto or "").strip()[:16], "%Y-%m-%d %H:%M"))
    except ValueError:
        return melhor_horario(cfg, padrao, agora, ja)
    if alvo < agora - timedelta(minutes=30) or alvo > agora + timedelta(days=14):
        return melhor_horario(cfg, padrao, agora, ja)
    return max(alvo, agora.replace(second=0, microsecond=0))


def canais_do_lead(conversa) -> list[str]:
    canais = [conversa.canal]
    for c in consultar("conversas.canais", conversa.empresa, contato_id=conversa.contato_id,
                       pessoa_id=conversa.pessoa_id) if (conversa.contato_id or conversa.pessoa_id) else []:
        if c["canal"] not in canais:
            canais.append(c["canal"])
    for c in conversas_do_lead(conversa).values_list("canal", flat=True).distinct():
        if c not in canais and c in NOMES_CANAL:
            canais.append(c)
    return [c for c in canais if c in NOMES_CANAL]


def _negocio_aberto(conversa):
    if not conversa.contato_id:
        return None
    nid = consultar("comercial.negocio_do_contato", conversa.empresa, padrao=None, contato_id=conversa.contato_id)
    if not nid:
        return None
    from comercial.models import Negocio

    return Negocio.objects.filter(id=nid, empresa=conversa.empresa).select_related("etapa").first()


def _negocio(conversa) -> str:
    n = _negocio_aberto(conversa)
    if n is None:
        return ""
    valores = []
    if n.valor_mensal:
        valores.append(f"R$ {n.valor_mensal:.2f}/mês")
    if n.valor_unico:
        valores.append(f"R$ {n.valor_unico:.2f} único")
    return f"{n.titulo} — etapa {n.etapa.nome}" + (f" ({', '.join(valores)})" if valores else "")


def _quem(m) -> str:
    if m.direcao == Direcao.ENTRADA:
        return "LEAD"
    return f"NÓS ({m.autor.nome})" if m.autor_id else "NÓS"


# ---- Regras do time (configuração) ------------------------------------------------------------------

MAX_TOQUES = 5


def toques(cfg) -> list[int]:
    """Dias de espera de cada toque da sequência de retomada: o 1º conta da nossa mensagem sem resposta,
    os seguintes contam do toque anterior."""
    dias = [cfg.dias_sem_resposta]
    for parte in (cfg.intervalos or "").replace(";", ",").split(","):
        if parte.strip().isdigit() and int(parte) > 0:
            dias.append(min(int(parte), 60))
    return dias[:MAX_TOQUES]


def ler_intervalos(valores) -> str:
    """Os campos do formulário (toque 2 em diante) viram "5,7"; um campo vazio encerra a sequência."""
    dias = []
    for v in valores:
        v = (v or "").strip()
        if not v.isdigit() or int(v) <= 0:
            break
        dias.append(str(min(int(v), 60)))
    return ",".join(dias[:MAX_TOQUES - 1])


def regras_time(cfg) -> list[str]:
    """As regras configuradas, em frases: vão para a IA e aparecem no manual da configuração."""
    seq = toques(cfg)
    r = []
    if len(seq) == 1:
        r.append(f"Retomada: um toque só, {seq[0]} dia(s) depois da nossa última mensagem sem resposta.")
    else:
        partes = [f"toque 1, {seq[0]} dia(s) sem resposta"] + [f"toque {i + 1}, {d} dia(s) depois do anterior"
                                                                   for i, d in enumerate(seq[1:], 1)]
        r.append(f"Retomada em {len(seq)} toques: " + "; ".join(partes) + ".")
    r.append("Em cada toque, retome o ponto em aberto ou traga algo novo e útil; nunca cobre (\"conseguiu ver?\", "
             "\"e aí?\") nem repita a mensagem anterior.")
    if cfg.encerramento and len(seq) > 1:
        r.append("O último toque é a mensagem de encerramento: leve, sem culpa, avisando que vai parar de escrever e "
                 "deixando a porta aberta.")
    if cfg.apos_sequencia == "followup":
        r.append("Se o lead não responder ao último toque, o negócio vai para o funil de Follow-up e a IA para de sugerir "
                 "retomadas até haver novidade.")
    else:
        r.append("Se o lead não responder ao último toque, a IA para de sugerir retomadas para essa conversa.")
    if cfg.desconto_max:
        quem = (cfg.desconto_aprovacao or "o gestor").strip()
        r.append(f"Desconto: o vendedor pode oferecer até {cfg.desconto_max}%. Acima disso, quem aprova é {quem}: "
                 "diga ao lead que vai levar o pedido, sem prometer.")
        if cfg.desconto_por_ultimo:
            r.append("Quando o lead achar caro: nunca comece pelo desconto. Primeiro entenda o \"caro\" (comparado com "
                     "quê? valor total, mensalidade ou momento do caixa?), depois mostre o que está incluso e o que "
                     "deixa de custar, depois ofereça um ponto de partida menor; desconto só no fim.")
    else:
        r.append("Desconto: não ofereça nem mencione desconto. Se o lead pedir, diga que vai verificar com o time.")
    r.append(f"Quando o lead disser que vai deixar para depois: pergunte o que está travando e combine uma data "
             f"concreta para retomar; se ele não disser quando, proponha daqui a {cfg.depois_dias} dias.")
    if cfg.uma_pergunta:
        r.append("No máximo uma pergunta por mensagem.")
    return r


def posicao_na_sequencia(mensagens) -> int:
    """Quantos toques nossos (dias com mensagem nossa) seguem sem resposta depois da última mensagem do lead."""
    dias = set()
    for m in reversed(mensagens):
        if m.direcao == Direcao.ENTRADA:
            break
        dias.add(timezone.localtime(m.data).date())
    return len(dias)


def montar_pedido(conversa, tipo, vendedor, agora=None) -> tuple[str, list[str], dict, list]:
    """Texto que vai para a IA, os canais possíveis, o padrão de resposta e as mensagens lidas."""
    agora = timezone.localtime(agora or timezone.now())
    empresa = conversa.empresa
    cfg = config(empresa)
    mensagens = mensagens_do_lead(conversa)
    padrao = padrao_de_resposta(mensagens)
    canais = canais_do_lead(conversa)
    pessoa, contato = conversa.pessoa, conversa.contato or (conversa.pessoa.organizacao if conversa.pessoa else None)
    linhas = [f"Agora: {DIAS[agora.weekday()]}, {agora:%Y-%m-%d %H:%M} (horário de Brasília)."]
    if tipo == Tipo.RETOMADA:
        ultima = conversa.ultima_em
        dias = (agora - ultima).days if ultima else 0
        seq = toques(cfg)
        n = min(max(posicao_na_sequencia(mensagens), 1), len(seq))
        linhas.append(f"Situação: RETOMADA. Mandamos a última mensagem há {dias} dia(s) e o lead não respondeu. "
                      f"Este é o toque {n} de {len(seq)} da sequência de retomada"
                      + (" (o último: mensagem de encerramento)." if cfg.encerramento and n == len(seq) > 1 else ".")
                      + " Sugira como retomar a conversa.")
    else:
        linhas.append("Situação: RESPOSTA. O lead escreveu por último e espera nossa resposta. "
                      "Sugira o que responder agora.")
    linhas += ["", "## Nossa empresa", f"Nome: {empresa.nome}", f"Tom de voz: {cfg.tom or 'profissional e cordial'}",
               f"Horário comercial: {cfg.hora_inicio}h às {cfg.hora_fim}h, segunda a sexta."]
    if cfg.sobre.strip():
        linhas += ["Sobre a empresa e o que vendemos:", cfg.sobre.strip()[:3000]]
    linhas += ["", "## Vendedor", f"Nome: {vendedor.nome if vendedor else '(sem responsável)'}"]
    linhas += ["", "## Lead", f"Nome: {(pessoa.nome if pessoa else conversa.nome) or conversa.email or 'não informado'}"]
    if pessoa and pessoa.cargo:
        linhas.append(f"Cargo: {pessoa.cargo}")
    if contato:
        linhas.append(f"Empresa do lead: {contato.organizacao}")
    negocio = _negocio(conversa)
    if negocio:
        linhas.append(f"Negócio aberto: {negocio}")
    if padrao["respostas"]:
        horas = ", ".join(f"{h}h" for h in padrao["horas"])
        dias = ", ".join(DIAS[d] for d in padrao["dias"])
        demora = f"; costuma levar cerca de {padrao['demora_h']}h para responder" if padrao["demora_h"] else ""
        linhas.append(f"Costuma responder por volta de: {horas} (mais em: {dias}){demora}.")
    linhas += ["", "## Canais disponíveis (use a chave entre parênteses)"]
    for c in canais:
        obs = OBS_CANAL.get(c)
        linhas.append(f"- {NOMES_CANAL[c]} ({c})" + (f": {obs}" if obs else ""))
    linhas += ["", f"## Histórico (últimas {len(mensagens)} mensagens, da mais antiga para a mais nova)", "<historico>"]
    for m in mensagens:
        texto = correio.texto_novo(m.texto) if m.direcao == Direcao.ENTRADA else m.texto
        texto = (texto or "").strip()
        if len(texto) > CORTE_TEXTO:
            texto = texto[:CORTE_TEXTO] + " [...]"
        assunto = f" · assunto: {m.assunto}" if m.conversa.canal == "email" and m.assunto else ""
        linhas.append(f"[{timezone.localtime(m.data):%Y-%m-%d %H:%M} · {NOMES_CANAL.get(m.conversa.canal, m.conversa.canal)}"
                      f" · {_quem(m)}{assunto}]\n{texto or '(sem texto: só anexo)'}")
    linhas.append("</historico>")
    return "\n".join(linhas), canais, padrao, mensagens


# ---- Playbook ------------------------------------------------------------------------------------

LIMITE_PLAYBOOK = 40000  # caracteres do playbook mandados à IA


def proximo_numero(empresa) -> int:
    ultimo = Material.objects.filter(empresa=empresa).order_by("-numero").values_list("numero", flat=True).first()
    return (ultimo or 0) + 1


def texto_playbook(empresa, etapa: str = "") -> tuple[str, set[int]]:
    """Os materiais ativos em texto para a IA (regras e os da etapa do lead primeiro) e os números enviados."""
    etapa = (etapa or "").strip().lower()
    materiais = list(Material.objects.filter(empresa=empresa, ativo=True))

    def ordem(m):
        da_etapa = not m.etapa or m.etapa.strip().lower() == etapa
        return (m.tipo != TipoMaterial.REGRA, not da_etapa, m.numero)

    partes, numeros, total = [], set(), 0
    for m in sorted(materiais, key=ordem):
        cab = f"[nº {m.numero} · {m.get_tipo_display()} · {m.titulo}"
        if m.quando:
            cab += f" · quando usar: {m.quando}"
        if m.etapa:
            cab += f" · etapa: {m.etapa}"
        bloco = f"{cab}]\n{m.conteudo.strip()}"
        if total + len(bloco) > LIMITE_PLAYBOOK:
            break
        partes.append(bloco)
        numeros.add(m.numero)
        total += len(bloco)
    return "\n\n".join(partes), numeros


def fontes_de(s: Sugestao) -> dict[int, Material]:
    nums = {n for o in s.opcoes for n in o.get("fontes", [])}
    return {m.numero: m for m in Material.objects.filter(empresa=s.empresa, numero__in=nums)} if nums else {}


def preparar(sugestoes):
    """Para as telas: cada opção com os materiais do playbook que a IA citou."""
    sugestoes = [s for s in sugestoes if s is not None]
    nums = {n for s in sugestoes for o in s.opcoes for n in o.get("fontes", [])}
    por_empresa = {}
    for m in Material.objects.filter(empresa_id__in={s.empresa_id for s in sugestoes}, numero__in=nums):
        por_empresa[(m.empresa_id, m.numero)] = m
    for s in sugestoes:
        s.opcoes_ver = [dict(o, materiais=[por_empresa[(s.empresa_id, n)] for n in o.get("fontes", [])
                                           if (s.empresa_id, n) in por_empresa]) for o in s.opcoes]
    return sugestoes


# ---- Gerar e acompanhar --------------------------------------------------------------------------

def gerar(conversa, tipo, pedido_por=None, agora=None) -> Sugestao:
    """Pede a sugestão à IA e guarda. Levanta ia.ErroIA com a mensagem para o usuário."""
    empresa = conversa.empresa
    motivo = disponivel(empresa)
    if motivo:
        raise ia.ErroIA(motivo)
    agora = agora or timezone.now()
    cfg = config(empresa)
    vendedor = conversa.responsavel or pedido_por
    pedido, canais, padrao, mensagens = montar_pedido(conversa, tipo, vendedor, agora)
    if not mensagens:
        raise ia.ErroIA("Ainda não há mensagens nesta conversa para a IA ler.")
    negocio = _negocio_aberto(conversa)
    materiais, numeros = texto_playbook(empresa, negocio.etapa.nome if negocio else "")
    playbook = ia.bloco_playbook(materiais, cfg.modo_estrito, cfg.metodo, regras_time(cfg))
    try:
        dados, gasto = ia.gerar(pedido, canais, playbook, modelo_da_empresa(empresa))
    except ia.ErroIA as e:
        if e.uso:
            _contar_uso(empresa, e.uso, sugestao=False)
        raise

    def fontes(o):
        return sorted({n for n in (o.get("fontes") or []) if isinstance(n, int) and n in numeros})

    opcoes = [{"titulo": str(o.get("titulo", ""))[:80], "texto": str(o.get("texto", ""))[:4000], "fontes": fontes(o)}
              for o in (dados.get("opcoes") or []) if isinstance(o, dict) and str(o.get("texto", "")).strip()][:3]
    if not opcoes:
        _contar_uso(empresa, gasto, sugestao=False)
        raise ia.ErroIA("A IA devolveu uma resposta incompleta. Tente de novo.")
    _contar_uso(empresa, gasto)
    canal = dados.get("canal") if dados.get("canal") in canais else conversa.canal
    with transaction.atomic():
        Sugestao.objects.filter(empresa=empresa, conversa=conversa, situacao=Situacao.PENDENTE) \
            .update(situacao=Situacao.VENCIDA)
        return Sugestao.objects.create(
            empresa=empresa, conversa=conversa, contato=conversa.contato, pessoa=conversa.pessoa,
            responsavel=conversa.responsavel or pedido_por, pedido_por=pedido_por, tipo=tipo,
            leitura=str(dados.get("leitura", ""))[:2000], temperatura=dados.get("temperatura") or "",
            proximo_passo=str(dados.get("proximo_passo", ""))[:300], opcoes=opcoes, canal=canal,
            enviar_em=_ler_horario(dados.get("enviar_em", ""), cfg, padrao, agora, ja=tipo == Tipo.RESPOSTA),
            motivo_horario=str(dados.get("motivo_horario", ""))[:300],
            dias_sem_resposta=(agora - conversa.ultima_em).days if tipo == Tipo.RETOMADA and conversa.ultima_em else 0,
            base_em=conversa.ultima_em, estrito=cfg.modo_estrito,
            toque=min(max(posicao_na_sequencia(mensagens), 1), len(toques(cfg))) if tipo == Tipo.RETOMADA else 0,
            sem_material=str(dados.get("sem_material") or "")[:300],
        )


def vencer_superadas(empresa=None):
    """Sugestão pendente perde a vez quando a conversa andou: o lead respondeu (retomada) ou já
    respondemos (resposta)."""
    qs = Sugestao.objects.filter(situacao=Situacao.PENDENTE, conversa__ultima_em__gt=F("base_em"))
    if empresa is not None:
        qs = qs.filter(empresa=empresa)
    return qs.update(situacao=Situacao.VENCIDA)


def candidatas(empresa, agora=None, limite=10) -> list[tuple[Conversa, str]]:
    """Conversas que pedem um toque da IA: lead parado há X dias e (se ligado) lead esperando resposta."""
    agora = agora or timezone.now()
    cfg = config(empresa)
    base = Conversa.objects.filter(empresa=empresa, arquivada=False, responsavel__isnull=False,
                                   canal__in=list(NOMES_CANAL))
    saida = []
    seq = toques(cfg)
    paradas = (base.filter(ultima_direcao=Direcao.SAIDA, ultima_em__lte=agora - timedelta(days=min(seq)),
                           ultima_em__gte=agora - timedelta(days=sum(seq) + 45))
               .exclude(id__in=FimSequencia.objects.filter(empresa=empresa, base_em=F("conversa__ultima_em"))
                        .values("conversa_id"))
               .order_by("-ultima_em")[:limite * 3])
    for c in paradas:
        if Sugestao.objects.filter(empresa=empresa, conversa=c, tipo=Tipo.RETOMADA, base_em=c.ultima_em).exists():
            continue
        n = posicao_na_sequencia(mensagens_do_lead(c))
        if n > len(seq):
            encerrar_sequencia(c, cfg)
        elif n >= 1 and c.ultima_em <= agora - timedelta(days=seq[n - 1]):
            saida.append((c, Tipo.RETOMADA))
    if cfg.sugerir_respostas:
        esperando = (base.filter(ultima_direcao=Direcao.ENTRADA, ultima_em__lte=agora - timedelta(minutes=5),
                                 ultima_em__gte=agora - timedelta(days=2)).order_by("-ultima_em")[:limite * 3])
        for c in esperando:
            if not Sugestao.objects.filter(empresa=empresa, conversa=c, base_em=c.ultima_em).exists():
                saida.append((c, Tipo.RESPOSTA))
    return saida[:limite]


def encerrar_sequencia(conversa, cfg) -> FimSequencia:
    """O lead não respondeu ao último toque: registra (uma vez) e, se configurado, leva o negócio ao Follow-up."""
    fim, novo = FimSequencia.objects.get_or_create(empresa=conversa.empresa, conversa=conversa, base_em=conversa.ultima_em)
    if novo and cfg.apos_sequencia == "followup" and conversa.contato_id:
        fim.movido = bool(consultar("comercial.para_funil", conversa.empresa, padrao=False, contato_id=conversa.contato_id,
                                    funil="Follow-up", origem="sequência de retomada sem resposta"))
        if fim.movido:
            fim.save(update_fields=["movido"])
    return fim


# ---- Ações do vendedor ---------------------------------------------------------------------------

def destino_do_texto(s: Sugestao) -> str:
    """Para onde levar o vendedor com o texto escolhido: a conversa no canal sugerido, ou a tela que
    abre esse canal com o lead."""
    if s.canal == s.conversa.canal:
        return f"/admin/conversas?c={s.conversa_id}#fim"
    outra = conversas_do_lead(s.conversa).filter(canal=s.canal).order_by("-ultima_em").first()
    if outra is not None:
        return f"/admin/conversas?c={outra.id}#fim"
    for c in consultar("conversas.canais", s.empresa, contato_id=s.contato_id, pessoa_id=s.pessoa_id):
        if c["canal"] == s.canal:
            return c["url"]
    return f"/admin/conversas?c={s.conversa_id}#fim"


def marcar_usada(s: Sugestao, opcao: int, situacao=Situacao.USADA):
    s.situacao, s.opcao_usada, s.usada_em = situacao, opcao, timezone.now()
    s.save(update_fields=["situacao", "opcao_usada", "usada_em", "tarefa_id", "atualizado_em"])


def medir(empresa=None, agora=None):
    """Mede o resultado das sugestões usadas: a mensagem saiu de fato (uma mensagem nossa ao lead até 3 dias
    depois de usar) e o lead respondeu (até 7 dias depois do envio)."""
    agora = agora or timezone.now()
    qs = Sugestao.objects.filter(usada_em__isnull=False).select_related("conversa")
    if empresa is not None:
        qs = qs.filter(empresa=empresa)
    for s in qs.filter(enviada_em__isnull=True, usada_em__gte=agora - timedelta(days=3)):
        m = (Mensagem.objects.filter(empresa=s.empresa, conversa__in=conversas_do_lead(s.conversa),
                                     direcao=Direcao.SAIDA, data__gte=s.usada_em - timedelta(minutes=1),
                                     data__lte=s.usada_em + timedelta(days=3)).order_by("data").first())
        if m is not None:
            s.enviada_em = m.data
            s.save(update_fields=["enviada_em"])
    for s in qs.filter(enviada_em__isnull=False, respondeu_em__isnull=True, enviada_em__gte=agora - timedelta(days=8)):
        m = (Mensagem.objects.filter(empresa=s.empresa, conversa__in=conversas_do_lead(s.conversa),
                                     direcao=Direcao.ENTRADA, data__gt=s.enviada_em,
                                     data__lte=s.enviada_em + timedelta(days=7)).order_by("data").first())
        if m is not None:
            s.respondeu_em = m.data
            s.save(update_fields=["respondeu_em"])


def resultados(empresa, dias=90) -> dict:
    """Taxa de resposta das sugestões enviadas, no geral, por tipo e por material do playbook."""
    desde = timezone.now() - timedelta(days=dias)
    enviadas = list(Sugestao.objects.filter(empresa=empresa, enviada_em__gte=desde)
                    .only("opcoes", "opcao_usada", "respondeu_em", "tipo"))
    por_material, por_tipo = {}, {}
    for s in enviadas:
        respondeu = s.respondeu_em is not None
        t = por_tipo.setdefault(s.tipo, [0, 0])
        t[0] += 1
        t[1] += respondeu
        o = s.opcoes[s.opcao_usada] if s.opcao_usada is not None and 0 <= s.opcao_usada < len(s.opcoes) else {}
        for n in o.get("fontes", []):
            m = por_material.setdefault(n, [0, 0])
            m[0] += 1
            m[1] += respondeu

    def taxa(par):
        return {"enviadas": par[0], "respostas": par[1], "taxa": round(100 * par[1] / par[0]) if par[0] else None}

    total = [len(enviadas), sum(1 for s in enviadas if s.respondeu_em)]
    return {"geral": taxa(total), "tipos": {k: taxa(v) for k, v in por_tipo.items()},
            "materiais": {k: taxa(v) for k, v in por_material.items()}, "dias": dias}


def criar_lembrete(s: Sugestao, opcao: int, usuario) -> str:
    """Cria a tarefa na agenda do vendedor no horário sugerido, com o texto escolhido nas notas."""
    from agenda.models import Tarefa, TipoTarefa

    texto = s.opcoes[opcao]["texto"] if 0 <= opcao < len(s.opcoes) else ""
    nome = (s.pessoa.nome if s.pessoa else s.conversa.nome) or s.conversa.email or "o lead"
    tipo = {"whatsapp": TipoTarefa.WHATSAPP, "email": TipoTarefa.EMAIL}.get(s.canal, TipoTarefa.OUTRO)
    canal = NOMES_CANAL.get(s.canal, s.canal)
    t = Tarefa.objects.create(
        empresa=s.empresa, contato=s.contato, pessoa=s.pessoa, responsavel=usuario, criado_por=usuario,
        titulo=f"Enviar mensagem para {nome} por {canal} (sugestão da IA)"[:200], tipo=tipo,
        prazo=s.enviar_em or melhor_horario(config(s.empresa), {}),
        notas=f"{texto}\n\nConversa: /admin/conversas?c={s.conversa_id}"[:5000],
    )
    s.tarefa_id = t.id
    marcar_usada(s, opcao, Situacao.AGENDADA)
    return t.id


def playbook_de_partida(empresa) -> list:
    """Os itens de fábrica da empresa (seed/playbook.py), se houver."""
    from seed.playbook import PLAYBOOK
    return PLAYBOOK.get(empresa.slug, [])


@transaction.atomic
def carregar_partida(empresa, usuario=None) -> int:
    """Acrescenta os itens de partida que faltam (pelo tipo e título). Nunca altera nem reativa os existentes."""
    existentes = {(t, ti.strip().lower()) for t, ti in Material.objects.filter(empresa=empresa).values_list("tipo", "titulo")}
    numero = proximo_numero(empresa)
    novos = 0
    for tipo, titulo, quando, etapa, conteudo in playbook_de_partida(empresa):
        if (tipo, titulo.strip().lower()) in existentes:
            continue
        Material.objects.create(empresa=empresa, numero=numero, tipo=tipo, titulo=titulo, quando=quando, etapa=etapa,
                                conteudo=conteudo, criado_por=usuario)
        existentes.add((tipo, titulo.strip().lower()))
        numero += 1
        novos += 1
    return novos
