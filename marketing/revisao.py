"""Revisão de entregabilidade de uma cadência: o que no conteúdo ou na configuração aumenta a chance
de spam ou prejudica a reputação da caixa. Mostrada na tela da cadência."""

import re

from marketing.render import links

PALAVRAS_SPAM = ["grátis", "gratis", "promoção", "imperdível", "imperdivel", "desconto", "urgente", "clique aqui",
                 "ganhe", "100%", "oferta", "compre já", "última chance", "ultima chance", "dinheiro", "$$$", "r$"]


def _texto(blocos) -> str:
    return " ".join(str(b.get("texto") or "") for b in blocos or [])


def revisar(cad, passos, config=None) -> list[tuple[str, str]]:
    """[(nivel, mensagem)] — nivel: erro | aviso | dica."""
    r = []
    if config is None or config.provedor == "teste":
        r.append(("aviso", "Envio em modo teste: nada sai de verdade."))
    elif config.canal_cadencias != "microsoft365":
        r.append(("dica", "Os e-mails saem pelo servidor de envio, não da caixa do vendedor. Para saírem do Microsoft "
                          "365 (e aparecerem em Itens Enviados), ligue em Envio de e-mail → Cadências."))
    if cad.estilo != "pessoal":
        r.append(("aviso", "Estilo 'campanha' (cabeçalho, logo e rodapé) em prospecção 1 a 1 parece propaganda e tende a "
                           "cair em Promoções/spam. Prefira o estilo pessoal."))
    if cad.rastrear_aberturas:
        r.append(("aviso", "Rastrear aberturas põe uma imagem invisível no e-mail: filtros corporativos (Microsoft, "
                           "Proofpoint, Mimecast) penalizam. E a medida é imprecisa."))
    if cad.rastrear_cliques:
        r.append(("aviso", "Rastrear cliques troca os links por um endereço do sistema: link com domínio diferente do "
                           "texto é um sinal forte de phishing para os filtros."))
    if not cad.texto_saida.strip():
        r.append(("erro", "Sem frase de saída: a LGPD pede um jeito simples de a pessoa não receber mais."))
    if not cad.dias_uteis:
        r.append(("dica", "Enviando também no fim de semana: e-mail comercial nesse horário rende menos e chama atenção."))
    emails = [p for p in passos if p.tipo == "email"]
    for n, p in enumerate(passos, 1):
        if p.tipo != "email":
            continue
        rotulo = f"Passo {n}"
        if p.modelo is None:
            r.append(("erro", f"{rotulo}: sem modelo de e-mail (será pulado)."))
            continue
        blocos, assunto = p.modelo.blocos or [], p.modelo.assunto or ""
        if emails.index(p) > 0 and p.espera_dias < 2:
            r.append(("aviso", f"{rotulo}: menos de 2 dias depois do e-mail anterior. Seguimento muito rápido irrita e "
                               "gera denúncia de spam."))
        if emails.index(p) > 0 and not p.mesma_conversa:
            r.append(("dica", f"{rotulo}: sai como conversa nova. Responder na mesma conversa ('RE:') dá contexto e "
                              "costuma ter mais resposta."))
        if any(b.get("tipo") == "imagem" for b in blocos):
            r.append(("aviso", f"{rotulo}: tem imagem. Em primeiro contato, e-mail só com texto entrega melhor."))
        if any(b.get("tipo") == "botao" for b in blocos):
            r.append(("dica", f"{rotulo}: o botão vira um link simples no estilo pessoal."))
        n_links = len(links(blocos))
        if n_links > 2:
            r.append(("aviso", f"{rotulo}: {n_links} links. Use no máximo 1 ou 2 em prospecção."))
        texto = _texto(blocos)
        if len(texto) > 1500:
            r.append(("aviso", f"{rotulo}: texto longo ({len(texto)} caracteres). E-mails curtos (até ~120 palavras) "
                               "têm mais resposta."))
        alvo = f"{assunto} {texto}".lower()
        achadas = sorted({w for w in PALAVRAS_SPAM if w in alvo})
        if achadas:
            r.append(("aviso", f"{rotulo}: palavras que filtros associam a propaganda: {', '.join(achadas)}."))
        if len(assunto) > 70:
            r.append(("dica", f"{rotulo}: assunto longo ({len(assunto)} caracteres); no celular aparece cortado."))
        if re.search(r"!{2,}|\?{2,}", assunto) or re.search(r"\b[A-ZÁÉÍÓÚÃÕÇ]{5,}\b", assunto):
            r.append(("aviso", f"{rotulo}: assunto com MAIÚSCULAS ou pontuação repetida."))
        if re.search(r"\{\{\s*contato\.(primeiro_nome|nome)\s*\}\}", f"{assunto} {texto}"):
            r.append(("aviso", f"{rotulo}: usa o nome do contato sem valor padrão. Quem não tem nome cadastrado recebe "
                               "'Olá, ,'. Use {{contato.primeiro_nome|tudo bem}}."))
    return r
