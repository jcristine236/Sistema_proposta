"""Checagem do domínio de envio no DNS: MX, SPF, DKIM e DMARC, com o que corrigir em cada caso.
Pensado para o cenário "cadências saem do Microsoft 365, campanhas saem de um provedor"."""

import re
from dataclasses import dataclass

from marketing.dns_email import resolver

INCLUDES = {
    "microsoft365": ("spf.protection.outlook.com", "Microsoft 365"),
    "ses": ("amazonses.com", "Amazon SES"),
    "brevo": ("spf.brevo.com", "Brevo"),
    "sendgrid": ("sendgrid.net", "SendGrid"),
    "mailgun": ("mailgun.org", "Mailgun"),
}


@dataclass
class Item:
    nome: str
    situacao: str  # ok | aviso | erro
    detalhe: str
    corrigir: str = ""


def _txt(nome: str) -> list[str] | None:
    """Registros TXT; [] se não houver; None se o DNS não respondeu."""
    import dns.exception
    import dns.resolver

    try:
        return [b"".join(r.strings).decode("utf-8", "replace") for r in resolver().resolve(nome, "TXT")]
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except dns.exception.DNSException:
        return None


def _mx(nome: str) -> list[str] | None:
    import dns.exception
    import dns.resolver

    try:
        return sorted(str(r.exchange).rstrip(".").lower() for r in resolver().resolve(nome, "MX"))
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except dns.exception.DNSException:
        return None


def _cname(nome: str) -> str | None:
    import dns.exception
    import dns.resolver

    try:
        return str(resolver().resolve(nome, "CNAME")[0].target).rstrip(".").lower()
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return ""
    except dns.exception.DNSException:
        return None


def _consultas_spf(spf: str) -> int:
    return len(re.findall(r"(?:^|\s)[+~?-]?(include:|a\b|a:|mx\b|mx:|ptr|exists:|redirect=)", spf))


def verificar(dominio: str, canal_cadencias: str = "smtp", provedor_campanhas: str = "",
              dominio_campanhas: str = "") -> list[Item]:
    dominio = (dominio or "").strip().lower()
    itens: list[Item] = []
    sem_dns = Item("DNS", "aviso", "Não foi possível consultar o DNS agora. Tente de novo em alguns minutos.")

    mx = _mx(dominio)
    if mx is None:
        return [sem_dns]
    if not mx:
        itens.append(Item("MX (recebimento)", "erro", "O domínio não tem MX: respostas não chegam e muitos servidores recusam o envio.",
                          f"Cadastre o MX do seu provedor de e-mail (no Microsoft 365: {dominio.replace('.', '-')}.mail.protection.outlook.com)."))
    elif canal_cadencias == "microsoft365" and not any(m.endswith("mail.protection.outlook.com") for m in mx):
        itens.append(Item("MX (recebimento)", "aviso", f"MX aponta para {', '.join(mx)}, não para o Microsoft 365.",
                          "Confira se as caixas dos vendedores estão mesmo no Microsoft 365."))
    else:
        itens.append(Item("MX (recebimento)", "ok", ", ".join(mx)))

    txts = _txt(dominio)
    spfs = [t for t in (txts or []) if t.lower().startswith("v=spf1")]
    precisa = []
    if canal_cadencias == "microsoft365":
        precisa.append(INCLUDES["microsoft365"])
    if provedor_campanhas in INCLUDES and (not dominio_campanhas or dominio_campanhas == dominio):
        precisa.append(INCLUDES[provedor_campanhas])
    if txts is None:
        itens.append(sem_dns)
    elif not spfs:
        inc = " ".join(f"include:{p[0]}" for p in precisa) or "include:spf.protection.outlook.com"
        itens.append(Item("SPF", "erro", "Sem registro SPF: qualquer um pode se passar pelo domínio e os filtros desconfiam.",
                          f"Crie um TXT em {dominio}: v=spf1 {inc} -all"))
    elif len(spfs) > 1:
        itens.append(Item("SPF", "erro", "Há mais de um registro SPF: isso invalida todos.",
                          "Junte tudo num registro só (um único v=spf1 ... com todos os include)."))
    else:
        spf = spfs[0]
        faltam = [p[1] for p in precisa if p[0] not in spf.lower()]
        if faltam:
            itens.append(Item("SPF", "erro", f"O SPF não autoriza: {', '.join(faltam)}. ({spf})",
                              "Acrescente " + " ".join(f"include:{p[0]}" for p in precisa if p[1] in faltam) +
                              " antes do -all/~all."))
        elif re.search(r"[+?]all\b", spf) or not re.search(r"[-~]all\b|redirect=", spf):
            itens.append(Item("SPF", "aviso", f"O SPF termina de forma permissiva. ({spf})", "Termine com -all (ou ~all)."))
        elif _consultas_spf(spf) > 10:
            itens.append(Item("SPF", "erro", "O SPF faz mais de 10 consultas: os servidores o tratam como inválido.",
                              "Remova include que não usa mais ou use um serviço de 'achatamento' de SPF."))
        else:
            itens.append(Item("SPF", "ok", spf))

    if canal_cadencias == "microsoft365":
        s1, s2 = _cname(f"selector1._domainkey.{dominio}"), _cname(f"selector2._domainkey.{dominio}")
        if s1 is None or s2 is None:
            itens.append(sem_dns)
        elif s1 and s2:
            itens.append(Item("DKIM (Microsoft 365)", "ok", f"selector1 → {s1}"))
        else:
            itens.append(Item("DKIM (Microsoft 365)", "erro", "Assinatura DKIM do Microsoft 365 não está publicada.",
                              "No Microsoft Defender (Políticas → Autenticação de e-mail → DKIM), copie os dois CNAME "
                              "(selector1 e selector2) para o DNS e ative a assinatura do domínio."))
    else:
        itens.append(Item("DKIM", "aviso", "A chave DKIM depende do provedor (cada um usa um seletor próprio).",
                          "Confirme no painel do provedor que o domínio aparece como verificado/autenticado."))

    dm = _txt(f"_dmarc.{dominio}")
    dmarcs = [t for t in (dm or []) if t.lower().startswith("v=dmarc1")]
    if dm is None:
        itens.append(sem_dns)
    elif not dmarcs:
        itens.append(Item("DMARC", "erro", "Sem DMARC. Desde 2024 Gmail e Yahoo exigem DMARC de quem envia em volume.",
                          f"Crie um TXT em _dmarc.{dominio}: v=DMARC1; p=none; rua=mailto:dmarc@{dominio} "
                          "(depois de algumas semanas sem falhas, suba para p=quarantine)."))
    else:
        d = dmarcs[0].lower()
        politica = (re.search(r"\bp=(\w+)", d) or [None, "?"])[1]
        rua = "rua=" in d
        if politica == "none":
            itens.append(Item("DMARC", "aviso", f"DMARC em monitoramento (p=none){'' if rua else ', sem relatórios (rua)'}.",
                              "Ok para começar. Acompanhe os relatórios e, sem falhas, passe para p=quarantine."))
        else:
            itens.append(Item("DMARC", "ok" if rua else "aviso", dmarcs[0],
                              "" if rua else "Acrescente rua=mailto:... para receber os relatórios."))

    if provedor_campanhas and provedor_campanhas != "microsoft365" and (not dominio_campanhas or dominio_campanhas == dominio):
        itens.append(Item("Separação de reputação", "aviso",
                          "Campanhas em massa saem do mesmo domínio das caixas dos vendedores.",
                          f"Use um subdomínio só para campanhas (ex.: news.{dominio}), autenticado no provedor. Se uma "
                          "campanha tiver reclamações, a reputação das caixas do Microsoft 365 não é afetada."))
    elif dominio_campanhas and dominio_campanhas != dominio:
        itens.append(Item("Separação de reputação", "ok", f"Campanhas saem de {dominio_campanhas}, separado de {dominio}."))
    return itens
