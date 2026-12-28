"""WhatsApp em Conversas (primeira etapa): o vendedor escreve no CRM, a mensagem fica no histórico do
lead e o WhatsApp (Web ou app) abre com ela pronta para enviar. As respostas ainda não voltam para o
CRM: isso vem com a ligação do número da empresa."""

from urllib.parse import quote

from django.db import IntegrityError, transaction
from django.utils import timezone

from contatos.servicos import registrar_atividade
from conversas.models import Canal, Conversa, Direcao, Mensagem, Origem
from nucleo.ids import novo_id
from propostas.regras.documentos import so_digitos, whatsapp_internacional

CAIXA = "whatsapp-web"


def normalizar(numero: str) -> str:
    d = so_digitos(numero or "")
    return whatsapp_internacional(d) if len(d) >= 10 else ""


def numeros(contato, pessoa) -> list[dict]:
    """Números que dá para chamar: da pessoa, ou da empresa e das pessoas dela (celular primeiro)."""
    vistos, saida = set(), []

    def por(nome, valor, rotulo, p=None, c=None):
        n = normalizar(valor)
        if n and n not in vistos:
            vistos.add(n)
            saida.append({"numero": n, "nome": nome, "rotulo": rotulo, "pessoa": p, "contato": c})

    pessoas = [pessoa] if pessoa else (list(contato.pessoas.filter(excluido_em__isnull=True)) if contato else [])
    for p in pessoas:
        por(p.nome, p.celular, "celular", p, p.organizacao)
        por(p.nome, p.telefone, "telefone", p, p.organizacao)
    if contato and not pessoa:
        nome = contato.responsavel or contato.organizacao
        por(nome, contato.celular, "celular da empresa", None, contato)
        por(nome, contato.telefone, "telefone da empresa", None, contato)
    return saida


def conversa_do_numero(empresa, numero: str):
    return Conversa.objects.filter(empresa=empresa, canal=Canal.WHATSAPP, caixa=CAIXA, chave=numero).first()


def registrar_e_link(empresa, usuario, op: dict, texto: str) -> str:
    """Guarda a mensagem na conversa do número e devolve o link do WhatsApp com o texto."""
    numero, pessoa, contato = op["numero"], op["pessoa"], op["contato"]
    c = conversa_do_numero(empresa, numero)
    if c is None:
        try:
            with transaction.atomic():
                c = Conversa.objects.create(empresa=empresa, canal=Canal.WHATSAPP, caixa=CAIXA, chave=numero,
                                            assunto="WhatsApp", email="", nome=op["nome"][:200], contato=contato,
                                            pessoa=pessoa, responsavel=usuario)
        except IntegrityError:
            c = conversa_do_numero(empresa, numero)
    agora = timezone.now()
    Mensagem.objects.create(empresa=empresa, conversa=c, direcao=Direcao.SAIDA, origem=Origem.WHATSAPP_WEB,
                            de=usuario.nome[:200], para=f"+{numero}", texto=texto, data=agora, chave=f"wa:{novo_id()}",
                            autor=usuario)
    c.ultima_em, c.ultima_direcao, c.previa, c.nao_lida = agora, Direcao.SAIDA, " ".join(texto.split())[:200], False
    c.responsavel = c.responsavel or usuario
    c.save(update_fields=["ultima_em", "ultima_direcao", "previa", "nao_lida", "responsavel"])
    registrar_atividade(empresa, titulo=f"WhatsApp para {op['nome']}", texto=texto[:600], tipo="whatsapp",
                        modulo="conversas", link=f"/admin/conversas?c={c.id}", autor=usuario,
                        contato_id=contato.id if contato else None, pessoa_id=pessoa.id if pessoa else None)
    return f"https://wa.me/{numero}?text={quote(texto)}"


def historico(empresa, numero: str, limite: int = 20) -> list:
    c = conversa_do_numero(empresa, numero)
    return list(c.mensagens.order_by("-data")[:limite])[::-1] if c else []
