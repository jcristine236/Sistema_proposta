"""Tarefas de Conversas: trazer os e-mails que os vendedores mandam pelo Outlook (caixas sincronizadas)."""

from datetime import timedelta

from fila.tarefas import enfileirar, periodica, tarefa


@periodica("conversas.sincronizar", a_cada=timedelta(minutes=5), modulo=None)
def sincronizar(trabalho):
    from integracoes import microsoft
    from marketing.models import CaixaEnvio
    from nucleo.modulos import ligado

    n = 0
    for c in CaixaEnvio.objects.filter(sincronizar=True).select_related("empresa"):
        empresa = c.empresa
        if not ligado(empresa, "conversas") or not microsoft.configurado(empresa):
            continue
        enfileirar("conversas.ler_enviados", empresa=empresa, chave=f"ler-enviados:{c.id}", caixa_id=c.id)
        n += 1
    return {"leituras": n}


@tarefa("conversas.ler_enviados", modulo="conversas", max_tentativas=3)
def ler_enviados(trabalho, caixa_id):
    from conversas.correio import ler_enviados as ler
    from marketing.models import CaixaEnvio

    c = CaixaEnvio.objects.select_related("empresa").filter(pk=caixa_id, sincronizar=True).first()
    return {"trazidas": ler(c.empresa, c) if c else 0}


@tarefa("conversas.importar_historico", modulo="conversas", max_tentativas=2)
def importar_historico(trabalho, caixa_id, dias=30):
    from conversas.correio import importar_historico as importar
    from marketing.models import CaixaEnvio

    c = CaixaEnvio.objects.select_related("empresa").filter(pk=caixa_id, sincronizar=True).first()
    return {"trazidas": importar(c.empresa, c, dias) if c else 0}


@tarefa("conversas.baixar_anexos", modulo="conversas", max_tentativas=4)
def baixar_anexos(trabalho, mensagem_id):
    from conversas.correio import baixar_anexos as baixar
    from conversas.models import Mensagem
    from integracoes.microsoft import ErroMicrosoft

    m = Mensagem.objects.select_related("conversa", "empresa").filter(pk=mensagem_id).first()
    if m is None or not m.graph_id:
        return {"trazidos": 0}
    try:
        return {"trazidos": baixar(m)}
    except ErroMicrosoft as e:
        if e.temporario:
            raise
        Mensagem.objects.filter(pk=m.pk).update(anexos_obs="Não foi possível trazer os anexos: veja no Outlook")
        return {"erro": str(e)[:200]}


@tarefa("conversas.baixar_midia_wa", modulo="conversas", max_tentativas=4)
def baixar_midia_wa(trabalho, mensagem_id, midia_id, arquivo_nome, mime):
    from conversas.meta import ErroMeta
    from conversas.models import Mensagem
    from conversas.whatsapp import baixar_midia_meta

    m = Mensagem.objects.select_related("empresa").filter(pk=mensagem_id).first()
    if m is None:
        return {"trazidos": 0}
    try:
        return {"trazidos": baixar_midia_meta(m, midia_id, arquivo_nome, mime)}
    except ErroMeta as e:
        if e.temporario:
            raise
        Mensagem.objects.filter(pk=m.pk).update(anexos_obs="Não foi possível trazer o arquivo: veja no WhatsApp")
        return {"erro": str(e)[:200]}


@tarefa("conversas.perfil_social", modulo="conversas", max_tentativas=4)
def perfil_social(trabalho, conversa_id):
    from conversas.models import Conversa
    from conversas.social import completar_perfil

    c = Conversa.objects.select_related("empresa").filter(pk=conversa_id).first()
    if c is not None:
        completar_perfil(c)
    return {"ok": bool(c)}


@tarefa("conversas.baixar_midia_social", modulo="conversas", max_tentativas=4)
def baixar_midia_social(trabalho, mensagem_id, midias):
    from conversas.meta import ErroMeta
    from conversas.models import Mensagem
    from conversas.social import baixar_midias

    m = Mensagem.objects.select_related("empresa").filter(pk=mensagem_id).first()
    if m is None:
        return {"trazidos": 0}
    try:
        return {"trazidos": baixar_midias(m, [tuple(x) for x in midias])}
    except ErroMeta as e:
        if e.temporario:
            raise
        Mensagem.objects.filter(pk=m.pk).update(anexos_obs="Não foi possível trazer o arquivo: veja no app")
        return {"erro": str(e)[:200]}


@tarefa("conversas.info_publicacao", modulo="conversas", max_tentativas=3)
def info_publicacao(trabalho, publicacao_id):
    from conversas.comentarios import completar_publicacao
    from conversas.meta import ErroMeta
    from conversas.models import PublicacaoRede

    p = PublicacaoRede.objects.select_related("conta", "conta__empresa").filter(pk=publicacao_id).first()
    if p is None or p.completa:
        return {"ok": True}
    try:
        completar_publicacao(p)
    except ErroMeta as e:
        if e.temporario:
            raise
        return {"erro": str(e)[:200]}
    return {"ok": True}


@tarefa("conversas.importar_comentarios", modulo="conversas", max_tentativas=3)
def importar_comentarios(trabalho, conta_id):
    from conversas.comentarios import importar
    from conversas.meta import ErroMeta
    from conversas.models import ContaSocial

    conta = ContaSocial.objects.select_related("empresa").filter(pk=conta_id).first()
    if conta is None:
        return {"trazidos": 0}
    try:
        n = importar(conta)
    except ErroMeta as e:
        if e.temporario:
            raise
        ContaSocial.objects.filter(pk=conta.pk).update(erro=f"Comentários: {e}"[:300])
        return {"erro": str(e)[:200]}
    return {"trazidos": n}


@periodica("conversas.comentarios_redes", a_cada=timedelta(minutes=15), modulo="conversas")
def comentarios_redes(trabalho):
    """Agenda a busca de comentários de cada conta (LinkedIn, YouTube, Google, Threads...)."""
    from conversas import provedores
    from conversas.models import ContaRede

    redes = [k for k, p in provedores.todos().items() if "comentarios" in p.recursos]
    n = 0
    for c in ContaRede.objects.filter(rede__in=redes, comentarios=True).select_related("empresa"):
        enfileirar("conversas.comentarios_conta", empresa=c.empresa, chave=f"comentrede:{c.id}", conta_id=c.id)
        n += 1
    return {"contas": n}


@tarefa("conversas.comentarios_conta", modulo="conversas", max_tentativas=3)
def comentarios_conta(trabalho, conta_id):
    from django.utils import timezone

    from conversas.comentarios import buscar_da_rede
    from conversas.models import ContaRede
    from conversas.provedores import ErroRede, explicar

    conta = ContaRede.objects.select_related("empresa").filter(pk=conta_id).first()
    if conta is None:
        return {"trazidos": 0}
    try:
        n = buscar_da_rede(conta)
    except ErroRede as e:
        if e.temporario:
            raise
        ContaRede.objects.filter(pk=conta.pk).update(erro=f"Comentários: {explicar(conta, e)}"[:300])
        return {"erro": str(e)[:200]}
    ContaRede.objects.filter(pk=conta.pk).update(ultimo_evento_em=timezone.now(), erro="")
    return {"trazidos": n}


@tarefa("conversas.baixar_midia_telegram", modulo="conversas", max_tentativas=4)
def baixar_midia_telegram(trabalho, mensagem_id, conta_id, arquivos):
    from conversas.models import ContaRede, Mensagem
    from conversas.provedores import ErroRede, telegram

    m = Mensagem.objects.filter(pk=mensagem_id).first()
    conta = ContaRede.objects.select_related("empresa").filter(pk=conta_id).first()
    if m is None or conta is None:
        return {"ok": False}
    try:
        return {"baixados": telegram.baixar(conta, m, arquivos)}
    except ErroRede as e:
        if e.temporario:
            raise
        Mensagem.objects.filter(pk=m.pk).update(anexos_obs=f"Não deu para trazer o arquivo: {e}"[:200])
        return {"erro": str(e)[:200]}
