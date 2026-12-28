"""Tarefas em segundo plano das fontes de leads."""

from fila.tarefas import tarefa


@tarefa("leads.ler_site", modulo="leads", max_tentativas=2)
def ler_site(trabalho, contato_id: str, usuario_id: str | None = None):
    """Procura no site do lead: e-mail, CNPJ (completa a empresa pela base do CNPJ) e LinkedIn."""
    from contatos.models import Contato
    from contatos.servicos import registrar_atividade
    from leads import site as st
    from leads.captura import completar_pela_receita, normalizar_linkedin
    from marketing.verificacao import SETOR
    from propostas.regras.documentos import cnpj_valido, formatar_cnpj

    c = Contato.objects.filter(id=contato_id, empresa=trabalho.empresa, excluido_em__isnull=True).first()
    if c is None or not c.site:
        return
    achado = st.ler_site(c.site)
    if achado["erro"]:
        registrar_atividade(trabalho.empresa, titulo="Leitura do site", texto=achado["erro"], tipo="contato",
                            modulo="leads", contato_id=c.id)
        return
    feito = []
    if achado["emails"] and not c.email:
        # Prefere um e-mail que não seja de setor genérico
        proprios = [e for e in achado["emails"] if e.split("@")[0] not in SETOR]
        c.email = (proprios or achado["emails"])[0]
        feito.append(f"e-mail {c.email}")
    if not c.cnpj:
        for cnpj in achado["cnpjs"]:
            if cnpj_valido(cnpj):
                c.cnpj = formatar_cnpj(cnpj)
                feito.append(f"CNPJ {c.cnpj}")
                break
    if achado["linkedin"] and not c.linkedin:
        c.linkedin = normalizar_linkedin(achado["linkedin"]) or None
        if c.linkedin:
            feito.append("LinkedIn")
    c.save()
    if c.cnpj and completar_pela_receita(c):
        feito.append("dados da Receita (porte, CNAE, capital, abertura)")
    outros = [e for e in achado["emails"] if e != c.email][:5]
    texto = ("Encontrado: " + ", ".join(feito) + "." if feito else "Nada novo encontrado.")
    if outros:
        texto += " Outros e-mails no site: " + ", ".join(outros) + "."
    registrar_atividade(trabalho.empresa, titulo="Leitura do site", texto=texto, tipo="contato", modulo="leads",
                        contato_id=c.id)
