"""Executa as regras: monta o "caso" (o registro do gatilho), confere as condições e roda as ações.

Cada regra roda uma vez por caso (Execucao.chave). Uma ação que dispara outro evento (ex.: mover de etapa) pode
acionar outras regras, até 3 níveis; a mesma regra nunca se aciona de novo dentro da própria cadeia.
"""

import contextvars
import logging
from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from automacoes.catalogo import ACOES, GATILHOS
from automacoes.models import Execucao, Regra
from nucleo.eventos import consultar
from nucleo.modulos import ligado

log = logging.getLogger(__name__)

_CADEIA: contextvars.ContextVar[tuple] = contextvars.ContextVar("automacoes_cadeia", default=())
MAX_NIVEIS = 3


# ---- Caso: o que o gatilho trouxe -------------------------------------------------------------

def caso_de_negocio(empresa, negocio_id) -> dict:
    n = consultar("comercial.negocio", empresa, padrao={}, negocio_id=negocio_id) if negocio_id else {}
    return dict(n) if n else {}


def caso_do_evento(empresa, gatilho, dados: dict) -> dict | None:
    if gatilho.sujeito == "negocio":
        caso = caso_de_negocio(empresa, dados.get("negocio_id"))
        if not caso:
            return None
        caso["chave"] = f"{caso['negocio_id']}:{caso.get('etapa_id')}:{int(timezone.now().timestamp())}"
        return caso
    if gatilho.sujeito == "proposta":
        caso = {"proposta_id": dados.get("proposta_id"), "contato_id": dados.get("contato_id"),
                "negocio_id": dados.get("negocio_id"), "responsavel_id": dados.get("autor_id"),
                "titulo": f"{dados.get('codigo') or ''} · {dados.get('cliente') or ''}".strip(" ·"),
                "link": f"/admin/propostas/{dados.get('proposta_id')}",
                "valor": float((dados.get("valor_mensal") or 0) + (dados.get("valor_unico") or 0)),
                "chave": str(dados.get("proposta_id"))}
        neg = caso_de_negocio(empresa, caso["negocio_id"])
        if neg:
            caso.update({k: neg[k] for k in ("etapa", "etapa_id", "funil_id")})
        return caso if caso["proposta_id"] else None
    # contato (e-mails do Marketing): liga ao negócio aberto do contato, se houver um só
    contato_id, pessoa_id = dados.get("contato_id"), dados.get("pessoa_id")
    if not contato_id and not pessoa_id:
        return None
    caso = {"contato_id": contato_id, "pessoa_id": pessoa_id, "chave": f"{gatilho.chave}:{dados.get('envio_id')}"}
    nid = consultar("comercial.negocio_do_contato", empresa, padrao=None, contato_id=contato_id) if contato_id else None
    neg = caso_de_negocio(empresa, nid)
    caso.update(neg)
    caso["chave"] = f"{gatilho.chave}:{dados.get('envio_id')}"
    if not caso.get("titulo"):
        caso["titulo"] = _nome_contato(empresa, contato_id, pessoa_id)
    if not caso.get("responsavel_id"):
        caso["responsavel_id"] = _dono_contato(empresa, contato_id, pessoa_id)
    return caso


def _dono_contato(empresa, contato_id, pessoa_id):
    from contatos.models import Contato, Pessoa

    p = Pessoa.objects.filter(empresa=empresa, id=pessoa_id).select_related("organizacao").first() if pessoa_id else None
    if p and p.dono_id:
        return p.dono_id
    c = (p.organizacao if p else None) or (Contato.objects.filter(empresa=empresa, id=contato_id).first() if contato_id else None)
    return c.dono_id if c else None


def _nome_contato(empresa, contato_id, pessoa_id) -> str:
    from contatos.models import Contato, Pessoa

    if pessoa_id:
        p = Pessoa.objects.filter(empresa=empresa, id=pessoa_id).first()
        if p:
            return p.nome
    c = Contato.objects.filter(empresa=empresa, id=contato_id).first() if contato_id else None
    return c.organizacao if c else "Contato"


# ---- Condições --------------------------------------------------------------------------------

def passa(regra: Regra, caso: dict) -> bool:
    p = regra.params or {}
    if p.get("funil_id") and caso.get("funil_id") != p["funil_id"]:
        return False
    if p.get("etapa_id") and caso.get("etapa_id") != p["etapa_id"]:
        return False
    if p.get("valor_min") and float(caso.get("valor") or 0) < float(p["valor_min"]):
        return False
    return True


# ---- Ações ------------------------------------------------------------------------------------

def preencher(texto: str, caso: dict, regra: Regra) -> str:
    trocas = {"{titulo}": caso.get("titulo") or "", "{etapa}": caso.get("etapa") or "",
              "{prazo}": caso.get("prazo") or "", "{dias}": str((regra.params or {}).get("dias") or "")}
    for k, v in trocas.items():
        texto = texto.replace(k, str(v))
    return " ".join(texto.split())


def _prazo(em_dias: int):
    if em_dias <= 0:
        return timezone.now()
    dia = timezone.localdate() + timedelta(days=em_dias)
    return timezone.make_aware(datetime.combine(dia, time(9, 0)))


def _contato_e_pessoa(empresa, caso):
    from contatos.models import Contato, Pessoa

    c = Contato.objects.filter(empresa=empresa, id=caso.get("contato_id")).first() if caso.get("contato_id") else None
    p = Pessoa.objects.filter(empresa=empresa, id=caso.get("pessoa_id")).first() if caso.get("pessoa_id") else None
    return c, p


def fazer(empresa, regra: Regra, acao: dict, caso: dict) -> str:
    """Roda uma ação. Devolve o resumo (ou levanta ValueError com o motivo de não ter feito)."""
    tipo = acao.get("tipo")
    a = ACOES.get(tipo)
    if a is None:
        raise ValueError("ação desconhecida")
    if a.modulo and not ligado(empresa, a.modulo):
        raise ValueError(f"módulo {a.modulo} desligado")
    if tipo == "tarefa":
        resp = caso.get("responsavel_id") or regra.responsavel_padrao_id or regra.criado_por_id
        if not resp:
            raise ValueError("sem responsável")
        titulo = preencher(acao.get("titulo") or "Tarefa da automação", caso, regra)[:200]
        registro = ("comercial", caso["negocio_id"]) if caso.get("negocio_id") else (None, None)
        tid = consultar("agenda.criar_tarefa", empresa, padrao=None, titulo=titulo, responsavel_id=resp,
                        prazo=_prazo(int(acao.get("em_dias") or 0)), tipo=acao.get("tarefa") or "outro",
                        notas=f"Criada pela automação “{regra.nome}”.", contato_id=caso.get("contato_id"),
                        pessoa_id=caso.get("pessoa_id"), modulo=registro[0], registro_id=registro[1])
        if not tid:
            raise ValueError("responsável sem acesso à empresa")
        return f"Tarefa “{titulo}”"
    if tipo == "mover":
        if not caso.get("negocio_id"):
            raise ValueError("sem negócio ligado")
        if not consultar("comercial.mover_negocio", empresa, padrao=False, negocio_id=caso["negocio_id"],
                         etapa_id=acao.get("etapa_id"), origem=f"automação “{regra.nome}”"):
            raise ValueError("não mudou de etapa (já estava nela ou faltam campos exigidos)")
        return "Negócio movido de etapa"
    if tipo == "etiqueta":
        from contatos.models import Etiqueta

        nome = " ".join((acao.get("etiqueta") or "").split())[:40]
        c, p = _contato_e_pessoa(empresa, caso)
        alvo = c or (p.organizacao if p else None)
        if not nome or alvo is None:
            raise ValueError("sem contato ligado")
        e = Etiqueta.objects.filter(empresa=empresa, nome__iexact=nome).first() or Etiqueta.objects.create(
            empresa=empresa, nome=nome)
        alvo.etiquetas.add(e)
        return f"Etiqueta “{e.nome}”"
    if tipo == "nota":
        from contatos.servicos import registrar_atividade

        if not caso.get("contato_id") and not caso.get("pessoa_id"):
            raise ValueError("sem contato ligado")
        texto = preencher(acao.get("texto") or "", caso, regra)[:2000]
        registrar_atividade(empresa, titulo=f"Automação: {regra.nome}"[:200], texto=texto, tipo="nota",
                            modulo="automacoes", contato_id=caso.get("contato_id"), pessoa_id=caso.get("pessoa_id"))
        return "Nota na linha do tempo"
    if tipo == "cadencia":
        c, p = _contato_e_pessoa(empresa, caso)
        if c is None and p is None:
            raise ValueError("sem contato ligado")
        from nucleo.models import Usuario

        resp = Usuario.objects.filter(id=caso.get("responsavel_id") or regra.responsavel_padrao_id).first()
        ok, problema = consultar("marketing.inscrever", empresa, padrao=(False, "módulo desligado"),
                                 cadencia_id=acao.get("cadencia_id"), contato=c, pessoa=p, responsavel=resp)
        if not ok:
            raise ValueError(problema)
        return "Inscrito na cadência"
    raise ValueError("ação desconhecida")


# ---- Execução ---------------------------------------------------------------------------------

def executar(empresa, regra: Regra, caso: dict) -> Execucao | None:
    cadeia = _CADEIA.get()
    if regra.id in cadeia or len(cadeia) >= MAX_NIVEIS or not passa(regra, caso):
        return None
    try:
        with transaction.atomic():
            ex = Execucao.objects.create(empresa=empresa, regra=regra, chave=str(caso.get("chave"))[:120],
                                         titulo=(caso.get("titulo") or "")[:200], link=(caso.get("link") or "")[:200])
    except IntegrityError:
        return None  # já rodou para este caso
    token = _CADEIA.set(cadeia + (regra.id,))
    feitos, falhas = [], []
    try:
        for acao in (regra.acoes or [])[:5]:
            try:
                with transaction.atomic():
                    feitos.append(fazer(empresa, regra, acao, caso))
            except ValueError as e:
                falhas.append(f"{ACOES[acao['tipo']].nome if acao.get('tipo') in ACOES else 'Ação'}: {e}")
            except Exception:
                log.exception("Automação %s falhou na ação %s", regra.id, acao.get("tipo"))
                falhas.append("erro inesperado")
    finally:
        _CADEIA.reset(token)
    ex.ok = not falhas
    ex.resumo = "; ".join(feitos + [f"não feito: {f}" for f in falhas])[:300]
    ex.save(update_fields=["ok", "resumo"])
    Regra.objects.filter(pk=regra.pk).update(execucoes=F("execucoes") + 1, ultima_em=timezone.now())
    return ex


def ao_evento(empresa, chave_gatilho: str, dados: dict) -> int:
    regras = list(Regra.objects.filter(empresa=empresa, gatilho=chave_gatilho, ativa=True))
    if not regras:
        return 0
    g = GATILHOS[chave_gatilho]
    caso = caso_do_evento(empresa, g, dados)
    if not caso:
        return 0
    return sum(1 for r in regras if executar(empresa, r, caso))


def varrer_empresa(empresa) -> int:
    """Gatilhos de tempo: pergunta a cada módulo quem está na situação e roda uma vez por caso."""
    feitas = 0
    for r in Regra.objects.filter(empresa=empresa, ativa=True,
                                  gatilho__in=[k for k, g in GATILHOS.items() if g.consulta]):
        g = GATILHOS[r.gatilho]
        if not ligado(empresa, g.modulo):
            continue
        p = r.params or {}
        args = {"dias": max(int(p.get("dias") or 1), 0)}
        if "funil" in g.params:
            args.update(funil_id=p.get("funil_id") or None, etapa_id=p.get("etapa_id") or None)
        if "so_nao_abertas" in g.params:
            args["so_nao_abertas"] = bool(p.get("so_nao_abertas"))
        for caso in consultar(g.consulta, empresa, padrao=[], **args):
            if executar(empresa, r, dict(caso)):
                feitas += 1
    return feitas
