"""Redes sociais além da Meta. `PROVEDORES` lista as redes na ordem em que aparecem nas telas."""

import secrets
import time

from conversas.provedores.base import Contexto, ErroRede, Provedor

__all__ = ["Contexto", "ErroRede", "Provedor"]


def _registro():
    from conversas.provedores.google import PerfilGoogle, YouTube
    from conversas.provedores.linkedin import LinkedIn
    from conversas.provedores.pinterest import Pinterest
    from conversas.provedores.telegram import Telegram
    from conversas.provedores.threads import Threads
    from conversas.provedores.tiktok import TikTok
    from conversas.provedores.x import X

    return {p.chave: p for p in (LinkedIn(), YouTube(), PerfilGoogle(), TikTok(), Threads(), X(), Pinterest(),
                                 Telegram())}


_CACHE: dict = {}


def todos() -> dict[str, Provedor]:
    if not _CACHE:
        _CACHE.update(_registro())
    return _CACHE


def de(rede: str) -> Provedor | None:
    return todos().get(rede)


def nova_credencial() -> str:
    return secrets.token_hex(8)


def cofre_chave(credencial: str) -> str:
    return f"rede.{credencial}"


def token(conta) -> str:
    """Acesso válido da conta, renovado quando está para vencer."""
    from integracoes import cofre

    chave = cofre_chave(conta.credencial)
    cred = cofre.ler(conta.empresa, chave) or {}
    if not cred.get("access"):
        raise ErroRede(f"{conta.rede_nome} sem acesso: conecte de novo em Configurações → Redes sociais.",
                       permissao=True)
    prov = de(conta.rede)
    if cred.get("expira") and cred["expira"] - time.time() < prov.antecedencia:
        try:
            novo = prov.renovar(cred)
        except ErroRede as e:
            if e.temporario:
                raise
            raise ErroRede(f"O acesso ao {conta.rede_nome} venceu: conecte de novo em Configurações → Redes "
                           "sociais.", permissao=True) from e
        cred = {**cred, **{k: v for k, v in novo.items() if v}}
        cofre.guardar(conta.empresa, chave, cred, conta=conta.nome[:100])
    return cred["access"]


def ligar(empresa, usuario, rede: str, credencial: str, opcoes: list[dict]):
    """Cria (ou atualiza) as contas escolhidas. Conta já ligada em outra empresa é recusada."""
    from conversas.models import ContaRede

    ligadas, recusadas = [], []
    for o in opcoes:
        atual = ContaRede.objects.filter(rede=rede, externo_id=o["externo_id"]).first()
        if atual is not None and atual.empresa_id != empresa.pk:
            recusadas.append(o["nome"])
            continue
        antiga = atual.credencial if atual is not None and atual.credencial != credencial else ""
        if atual is None:
            atual = ContaRede(empresa=empresa, rede=rede, externo_id=o["externo_id"],
                              token_webhook=secrets.token_urlsafe(32))
        atual.nome, atual.usuario = o.get("nome", "")[:200], o.get("usuario", "")[:120]
        atual.extra, atual.credencial, atual.erro = {**atual.extra, **(o.get("extra") or {})}, credencial, ""
        atual.save()
        ligadas.append(atual)
        if antiga and not ContaRede.objects.filter(empresa=empresa, credencial=antiga).exists():
            from integracoes import cofre

            cofre.apagar(empresa, cofre_chave(antiga))
    return ligadas, recusadas


def desligar(conta) -> None:
    from conversas.models import ContaRede
    from integracoes import cofre

    chave = cofre_chave(conta.credencial)
    try:
        de(conta.rede).desligar(conta, cofre.ler(conta.empresa, chave) or {})
    except ErroRede:
        pass
    outras = ContaRede.objects.filter(empresa=conta.empresa, credencial=conta.credencial).exclude(pk=conta.pk)
    if not outras.exists():
        cofre.apagar(conta.empresa, chave)
    conta.delete()


def explicar(conta_ou_rede, e: ErroRede) -> str:
    nome = getattr(conta_ou_rede, "rede_nome", None) or conta_ou_rede
    if e.permissao:
        return (f"O {nome} recusou por falta de permissão ({e}). Conecte de novo em Configurações → Redes "
                "sociais e aceite todas as permissões.")
    if e.status == 429:
        return f"Limite de uso do {nome} atingido; tente mais tarde."
    return f"{nome}: {e}"
