"""Lê a planilha oficial de preços do Ecossistema (.xlsx) e devolve o catálogo
no formato de seed/precos/fase-ecossistema.json.

Isola o formato da planilha (abas "Planos Fase X" + "Pacotes combinados") para
que o preço fique na mão do time: basta reimportar quando mudar valores ou
cadastrar uma fase nova (nova aba "Planos Fase Y").
"""

import re


def _texto(v) -> str:
    return "" if v is None else str(v)


def _acha_coluna(cabecalho, *termos) -> int | None:
    for i, c in enumerate(cabecalho):
        t = _texto(c).lower().replace("\n", " ")
        if any(termo in t for termo in termos):
            return i
    return None


def _nome_da_fase(ws) -> str:
    """Nome legível a partir do título da aba (ex.: 'Fase C: Consultas (...): planos' -> 'Consultas')."""
    titulo = _texto(ws.cell(row=1, column=1).value)
    if ":" in titulo:
        # pega o texto após o 1º ':' e corta no primeiro '(' ou ':' seguinte
        nome = re.split(r"[(:]", titulo.split(":", 1)[1])[0].strip()
        return nome or titulo
    return titulo


def ler_planilha(caminho: str) -> dict:
    """Catálogo {fases, descontoModulos, combos} a partir do .xlsx."""
    try:
        import openpyxl
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("openpyxl não está instalado (adicione ao requirements.txt).") from e

    wb = openpyxl.load_workbook(caminho, data_only=True)
    fases: dict = {}

    for ws in wb.worksheets:
        if not ws.title.lower().startswith("planos fase"):
            continue
        letra = ws.title.split("Fase", 1)[1].strip()[:1].upper()
        if not letra:
            continue
        # Linha de cabeçalho: a que tem "Carteira" / "CNPJ" na primeira célula útil
        hdr_row = hdr = None
        for r in range(1, 7):
            linha = [ws.cell(row=r, column=c).value for c in range(1, ws.max_column + 1)]
            if "carteira" in _texto(linha[0]).lower() or "cnpj" in _texto(linha[0]).lower():
                hdr_row, hdr = r, linha
                break
        if not hdr:
            continue
        c_preco = _acha_coluna(hdr, "preço total", "o que o cliente paga")
        c_prot = _acha_coluna(hdr, "parte sem desconto")

        # Linhas cruas (carteira + sub-dimensão + preço + protegido)
        cruas = []
        for r in range(hdr_row + 1, ws.max_row + 1):
            cnpj = ws.cell(row=r, column=1).value
            preco = ws.cell(row=r, column=c_preco + 1).value if c_preco is not None else None
            if not (isinstance(cnpj, (int, float)) and isinstance(preco, (int, float))):
                continue
            prot = ws.cell(row=r, column=c_prot + 1).value if c_prot is not None else None
            cruas.append({
                "cnpj": int(cnpj), "sub": ws.cell(row=r, column=2).value,
                "preco": round(float(preco), 2),
                "protegido": round(float(prot), 2) if isinstance(prot, (int, float)) else 0.0,
            })

        # Dimensão pelos VALORES (não pelo cabeçalho: I/N/X dizem "não se aplica" sob o rótulo SERPRO)
        subs = [x["sub"] for x in cruas]
        if any(isinstance(s, (int, float)) for s in subs):
            dim = "consultas"
        elif any(_texto(s).strip() in ("Cliente", "Interna") for s in subs):
            dim = "serpro"
        else:
            dim = "unica"

        tabela = []
        for x in cruas:
            linha = {"cnpj": x["cnpj"], "preco": x["preco"], "protegido": x["protegido"]}
            if dim == "consultas":
                if not isinstance(x["sub"], (int, float)):
                    continue
                linha["consultas"] = int(x["sub"])
            elif dim == "serpro":
                contrato = _texto(x["sub"]).strip()
                if contrato not in ("Cliente", "Interna"):
                    continue  # ignora "não se aplica"
                linha["contrato"] = contrato
            tabela.append(linha)

        if tabela:
            fases[letra] = {"nome": _nome_da_fase(ws), "dimensao": dim, "unidade": "CNPJs", "tabela": tabela}

    desc = {"geral": {}, "cinx": {}}
    combos = []
    if "Pacotes combinados" in wb.sheetnames:
        ws = wb["Pacotes combinados"]
        capturando = False
        vistos = set()
        for r in range(1, ws.max_row + 1):
            a = ws.cell(row=r, column=1).value
            b = ws.cell(row=r, column=2).value
            c = ws.cell(row=r, column=3).value
            if a == "Módulos" and b == "Desconto":
                capturando = True
                continue
            if capturando and isinstance(a, (int, float)) and b is not None:
                desc["geral"][str(int(a))] = round(float(b), 4)
                if isinstance(c, (int, float)):
                    desc["cinx"][str(int(a))] = round(float(c), 4)
            elif capturando and not isinstance(a, (int, float)):
                capturando = False
            if a and b and isinstance(c, (int, float)) and "+" in _texto(b):
                chave = (str(a), str(b))
                if chave not in vistos:
                    vistos.add(chave)
                    combos.append({"nome": str(a), "fases": [x.strip() for x in str(b).split("+")]})

    return {
        "_origem": "importado de planilha .xlsx (abas 'Planos Fase *' e 'Pacotes combinados')",
        "_regras": {
            "preco": "preço total mensal que o cliente paga, por faixa de CNPJ",
            "protegido": "parte do preço que NÃO entra no desconto; desconto incide sobre (preco - protegido)",
            "desconto": "% da curva pelo nº de módulos; 'cinx' para módulos só de {C,I,N,X}, senão 'geral'",
            "faixa": "usar a faixa de CNPJ que cobre a carteira (arredonda pra cima); abaixo do mínimo cobra o mínimo",
            "serpro_padrao": "Interna", "consultas_padrao": 1,
        },
        "fases": fases, "descontoModulos": desc, "combos": combos,
    }
