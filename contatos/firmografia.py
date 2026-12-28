"""Dados da empresa cliente usados para segmentar: porte, natureza jurídica (tipo de empresa/capital),
faixa de funcionários e situação de lead."""

UFS = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()

PORTES = {"mei": "MEI", "me": "Microempresa (ME)", "epp": "Pequeno porte (EPP)", "demais": "Médio/grande porte"}

# Faixas iguais às do LinkedIn (a Receita não informa número de funcionários)
FUNCIONARIOS = {"1": "Só o dono", "2-10": "2 a 10", "11-50": "11 a 50", "51-200": "51 a 200", "201-500": "201 a 500",
                "501-1000": "501 a 1.000", "1001-5000": "1.001 a 5.000", "5001+": "Mais de 5.000"}

SITUACOES_LEAD = {"novo": "Novo", "contato": "Em contato", "qualificado": "Qualificado", "descartado": "Descartado"}

# Natureza jurídica (tabela da Receita) agrupada no que interessa para vender
NATUREZA_GRUPOS = {
    "individual": "Empresário individual / EIRELI",
    "limitada": "Limitada (LTDA)",
    "sa_fechada": "S.A. de capital fechado",
    "sa_aberta": "S.A. de capital aberto",
    "cooperativa": "Cooperativa",
    "sem_fins": "Sem fins lucrativos (associação, fundação)",
    "publica": "Órgão público",
    "outras": "Outras",
}
NATUREZAS = {
    "2135": "Empresário (individual)", "2305": "EIRELI (natureza empresária)", "2313": "EIRELI (natureza simples)",
    "2062": "Sociedade empresária limitada", "2240": "Sociedade simples limitada", "2232": "Sociedade simples pura",
    "2046": "Sociedade anônima aberta", "2054": "Sociedade anônima fechada", "2143": "Cooperativa",
    "2011": "Empresa pública", "2038": "Sociedade de economia mista", "3999": "Associação privada",
    "3069": "Fundação privada", "3220": "Organização religiosa", "2259": "Sociedade simples em comandita simples",
}
_GRUPO_FIXO = {"2135": "individual", "2305": "individual", "2313": "individual", "2062": "limitada", "2240": "limitada",
               "2232": "limitada", "2046": "sa_aberta", "2054": "sa_fechada", "2143": "cooperativa"}


def grupo_natureza(codigo: str | None) -> str:
    c = (codigo or "").strip()
    if not c:
        return ""
    if c in _GRUPO_FIXO:
        return _GRUPO_FIXO[c]
    if c[0] == "1" or c in ("2011", "2038"):
        return "publica"
    if c[0] == "3":
        return "sem_fins"
    return "outras"


def codigos_do_grupo(grupo: str) -> tuple[list[str], str | None]:
    """(códigos exatos, prefixo) que formam o grupo, para montar o filtro."""
    if grupo == "publica":
        return ["2011", "2038"], "1"
    if grupo == "sem_fins":
        return [], "3"
    exatos = [c for c, g in _GRUPO_FIXO.items() if g == grupo]
    return exatos, None


def porte_da_receita(porte_rf: str, mei: bool) -> str | None:
    if mei:
        return "mei"
    return {"01": "me", "03": "epp", "05": "demais"}.get(porte_rf or "")
