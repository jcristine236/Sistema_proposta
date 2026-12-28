"""Assistente de configuração do Microsoft 365 (aplicativo no Entra ID) e validação de ponta a ponta:
credenciais, permissões, acesso às caixas dos vendedores, restrição do aplicativo, validade do segredo,
DNS do domínio e um e-mail de teste enviado e recebido de verdade."""

import secrets
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

from integracoes import microsoft
from marketing.models import ConfigEnvio

NECESSARIAS = {"Mail.Send", "Mail.ReadWrite"}
ACEITAVEIS = NECESSARIAS | {"Mail.Read", "Mail.ReadBasic", "Mail.ReadBasic.All"}


def vendedores(empresa):
    """Usuários ativos da empresa que usam cadências (as caixas que o aplicativo precisa alcançar)."""
    from nucleo.models import Usuario
    from nucleo.permissoes import pode

    qs = Usuario.objects.filter(ativo=True).filter(Q(todas_empresas=True) | Q(membros__empresa=empresa)).distinct()
    return [u for u in qs.order_by("nome") if not u.super_admin and pode(u, "cadencias", "ver")]


def _item(chave, nome, situacao, detalhe, corrigir=""):
    return {"chave": chave, "nome": nome, "situacao": situacao, "detalhe": detalhe, "corrigir": corrigir}


def validar(empresa, usuario, fora_do_grupo: str = "") -> dict:
    """Roda todas as checagens e guarda o resultado na configuração."""
    from marketing.envio import dominio as dominio_de

    config = ConfigEnvio.objects.get(empresa=empresa)
    anterior = config.ms_validacao or {}
    itens, caixas = [], []
    cache.delete(f"ms365-token:{empresa.pk}")
    try:
        tk = microsoft.token(empresa)
        itens.append(_item("credenciais", "Credenciais (locatário, aplicativo e segredo)", "ok",
                           "A Microsoft aceitou o aplicativo e entregou o acesso."))
    except microsoft.ErroMicrosoft as e:
        itens.append(_item("credenciais", "Credenciais (locatário, aplicativo e segredo)", "erro", microsoft.explicar(e),
                           "Confira os passos 1 e 2."))
        return _salvar(config, itens, caixas, anterior)

    # caixas dos vendedores (o teste que decide de verdade)
    alvo = vendedores(empresa) or [usuario]
    if usuario not in alvo:
        alvo = [usuario] + alvo
    for u in alvo[:50]:
        try:
            microsoft.testar(empresa, u.email)
            caixas.append({"email": u.email, "nome": u.nome, "ok": True, "detalhe": "Acesso confirmado."})
        except microsoft.ErroMicrosoft as e:
            caixas.append({"email": u.email, "nome": u.nome, "ok": False, "detalhe": microsoft.explicar(e)})
    falhas = [c for c in caixas if not c["ok"]]

    roles = set(microsoft.papeis(tk))
    faltam, sobram = NECESSARIAS - roles, roles - ACEITAVEIS
    if faltam and falhas:
        itens.append(_item("permissoes", "Permissões do aplicativo", "erro",
                           f"Faltam: {', '.join(sorted(faltam))}." if roles else "Nenhuma permissão de aplicativo concedida.",
                           "Passo 3: adicione as permissões de APLICATIVO e clique em “Conceder consentimento do administrador”."))
    elif faltam:  # acesso funciona por RBAC do Exchange, sem permissão no Entra
        itens.append(_item("permissoes", "Permissões do aplicativo", "ok",
                           "Acesso concedido pelo Exchange (RBAC para aplicativos)."))
    else:
        itens.append(_item("permissoes", "Permissões do aplicativo", "aviso" if sobram else "ok",
                           "Mail.Send e Mail.ReadWrite concedidas com consentimento do administrador." +
                           (f" Também tem: {', '.join(sorted(sobram))}." if sobram else ""),
                           "Remova as permissões que o sistema não usa (princípio do menor privilégio)." if sobram else ""))

    if not falhas:
        itens.append(_item("caixas", "Caixas dos vendedores", "ok", f"{len(caixas)} caixa(s) acessível(is)."))
    else:
        itens.append(_item("caixas", "Caixas dos vendedores", "erro",
                           f"{len(falhas)} de {len(caixas)} sem acesso: " + ", ".join(c["email"] for c in falhas[:5]),
                           "Veja o motivo de cada caixa abaixo. Se usa a restrição do passo 4, inclua o vendedor no grupo."))

    fora = (fora_do_grupo or "").strip().lower()
    if fora:
        try:
            microsoft.testar(empresa, fora)
            itens.append(_item("restricao", "Restrição às caixas dos vendedores", "aviso",
                               f"O aplicativo conseguiu abrir {fora}: ele alcança qualquer caixa da empresa.",
                               "Passo 4: crie a política de acesso do aplicativo (pode levar até 1 hora para valer)."))
        except microsoft.ErroMicrosoft as e:
            ok = e.status == 403 or "denied" in str(e).lower()
            itens.append(_item("restricao", "Restrição às caixas dos vendedores", "ok" if ok else "aviso",
                               f"{fora} foi bloqueada, como deve ser." if ok else microsoft.explicar(e)))
    else:
        itens.append(_item("restricao", "Restrição às caixas dos vendedores", "aviso",
                           "Não testada: informe um e-mail da empresa que NÃO seja de vendedor.",
                           "Recomendado (passo 4): sem a restrição, o aplicativo lê e envia por qualquer caixa da empresa."))

    vence = config.ms_segredo_expira
    hoje = timezone.localdate()
    if vence is None:
        itens.append(_item("segredo", "Validade do segredo", "aviso", "Validade não informada.",
                           "Informe a data em “Expira” (passo 2) para o sistema avisar antes de vencer."))
    elif vence < hoje:
        itens.append(_item("segredo", "Validade do segredo", "erro", f"Venceu em {vence:%d/%m/%Y}.", "Crie um novo segredo."))
    elif vence - hoje <= timedelta(days=30):
        itens.append(_item("segredo", "Validade do segredo", "aviso", f"Vence em {vence:%d/%m/%Y}.",
                           "Crie um novo segredo antes dessa data e atualize aqui."))
    else:
        itens.append(_item("segredo", "Validade do segredo", "ok", f"Vale até {vence:%d/%m/%Y}."))

    from marketing.dominio import verificar

    dom = dominio_de(config.email_remetente) or dominio_de(usuario.email)
    dns = [i for i in verificar(dom, "microsoft365") if i.nome.startswith(("SPF", "DKIM", "DMARC", "MX", "DNS"))]
    pior = "erro" if any(i.situacao == "erro" for i in dns) else "aviso" if any(i.situacao == "aviso" for i in dns) else "ok"
    itens.append(_item("dns", f"Autenticação do domínio {dom}", pior,
                       "; ".join(f"{i.nome}: {'certo' if i.situacao == 'ok' else i.detalhe}" for i in dns),
                       " ".join(i.corrigir for i in dns if i.situacao != "ok" and i.corrigir)))
    return _salvar(config, itens, caixas, anterior)


def _salvar(config, itens, caixas, anterior) -> dict:
    dados = {"em": timezone.now().isoformat(), "itens": itens, "caixas": caixas, "teste": anterior.get("teste") or {}}
    config.ms_validacao = dados
    config.save(update_fields=["ms_validacao"])
    return dados


def enviar_teste(empresa, usuario, externo: str = "") -> dict:
    """Manda um e-mail de teste da caixa do usuário para ela mesma (e, se pedido, para um endereço externo)."""
    from marketing.envio import assinatura_de
    from marketing.render import Destino, montar_pessoal

    config = ConfigEnvio.objects.get(empresa=empresa)
    codigo = secrets.token_hex(3).upper()
    assunto = f"Teste do CRM {codigo}"
    blocos = [{"tipo": "texto", "texto": f"Olá, {usuario.nome.split(' ')[0]}.\n\nEste é o e-mail de teste da "
                                       f"configuração do Microsoft 365 (código {codigo}). Pode apagar."}]
    m = montar_pessoal(empresa, assunto, blocos, Destino(nome=usuario.nome), assinatura=assinatura_de(empresa, usuario))
    teste = {"caixa": usuario.email, "codigo": codigo, "enviado_em": timezone.now().isoformat(), "chegou": False,
             "externo": externo, "erro": ""}
    try:
        microsoft.enviar(empresa, usuario.email, assunto, m.html, usuario.email, usuario.nome)
        if externo:
            microsoft.enviar(empresa, usuario.email, assunto, m.html, externo)
    except microsoft.ErroMicrosoft as e:
        teste["erro"] = microsoft.explicar(e)
    dados = dict(config.ms_validacao or {})
    dados["teste"] = teste
    config.ms_validacao = dados
    config.save(update_fields=["ms_validacao"])
    return teste


def conferir_chegada(empresa) -> dict:
    """Procura o e-mail de teste na Caixa de Entrada (prova que enviar e ler funcionam)."""
    from datetime import UTC, datetime

    config = ConfigEnvio.objects.get(empresa=empresa)
    dados = dict(config.ms_validacao or {})
    teste = dict(dados.get("teste") or {})
    if not teste.get("codigo") or teste.get("chegou") or teste.get("erro"):
        return teste
    desde = datetime.fromisoformat(teste["enviado_em"]) - timedelta(minutes=2)
    try:
        msgs = microsoft.recebidas(empresa, teste["caixa"], desde.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), limite=50)
    except microsoft.ErroMicrosoft as e:
        teste["erro"] = microsoft.explicar(e)
        msgs = []
    achou = next((m for m in msgs if teste["codigo"] in (m.get("subject") or "")), None)
    if achou:
        teste["chegou"], teste["chegou_em"] = True, timezone.now().isoformat()
        cab = {h.get("name", "").lower(): h.get("value", "") for h in achou.get("internetMessageHeaders") or []}
        teste["autenticacao"] = (cab.get("authentication-results") or "")[:400]
    dados["teste"] = teste
    config.ms_validacao = dados
    config.save(update_fields=["ms_validacao"])
    return teste


def resumo(config) -> dict:
    """Situação geral para a tela: passos concluídos e se está pronto para ligar."""
    v = (config.ms_validacao if config else None) or {}
    itens = {i["chave"]: i for i in v.get("itens") or []}
    teste = v.get("teste") or {}
    erros = [i for i in itens.values() if i["situacao"] == "erro"]
    pronto = bool(itens) and not erros and teste.get("chegou")
    from datetime import datetime

    em = datetime.fromisoformat(v["em"]) if v.get("em") else None
    return {"itens": itens, "teste": teste, "erros": erros, "pronto": pronto, "em": em,
            "caixas": v.get("caixas") or []}
