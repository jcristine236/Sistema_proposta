"""
Gera a base inicial de licenças (data/licencas.json e data/licencas.csv)
a partir do export do ClickUp (Espaço "Área do Cliente", tarefas com status
"licenças" + lista "Quadro de Licenças" da CADDI).

Extraído em 2026-11-30. Cada linha:
(clickup_id, cliente, produto, vencimento_epoch_ms | None, descrição)
"""
import csv
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

BRT = timezone(timedelta(hours=-3))
ROOT = Path(__file__).resolve().parent.parent

RAW = [
    ("86afx9txk", "CADDI", "Microsoft 365 Business Standard", 1775199600000, ""),
    ("86abww3be", "Tchicas Car", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86abww38e", "Tchicas Car", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86abww35g", "Tchicas Car", "Antivírus", None, "Controle de Vencimento de Antivírus"),
    ("86abww33v", "Tchicas Car", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86abww30k", "Tchicas Car", "Office", 1789542000000, "Controle de Vencimento de Office Family"),
    ("86abww14f", "Espaço do Crachá", "Antivírus", None, "Controle de Vencimento de Antivírus"),
    ("86abww12u", "Espaço do Crachá", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86abww0zn", "Espaço do Crachá", "Office", 1789542000000, "Controle de Vencimento de Office Family"),
    ("86abww0w1", "Espaço do Crachá", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86abww0tq", "Espaço do Crachá", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a8keuk3", "RC Empresarial", "Antivírus", None, "Controle de Vencimento de Antivírus\nMENSAL"),
    ("86a8keuf0", "RC Empresarial", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a8keubj", "RC Empresarial", "Hospedagem", 1775199600000, "Controle de Vencimento do Hostgator"),
    ("86a8keu8w", "RC Empresarial", "Office", None, "Controle de Vencimento de Office"),
    ("86a8keu6c", "RC Empresarial", "Registro.br", 1890975600000, "Controle de Vencimento do Registro.br"),
    ("86a7b1yfu", "Paraíso Paisagismo", "Office Family", 1781679600000, "Office Family\nPago R$596,87 em 2025.\nAprovado pelo Cristiano"),
    ("86a66dy60", "Binati", "Backup de E-mail", 1804489200000, "Controle de Vencimento de Backup de e-mail\nAtualmente faz das 4 contas dos sócios"),
    ("86a66dx9k", "RF", "Backup de E-mail", 1799996400000, "Controle de Vencimento de Backup de e-mail e One Drive\n4 Contas\nPagamento anual"),
    ("86a5xqu9b", "Loto 3", "Office Basic", 1794726000000, "Controle de Vencimento de Office\nBasic\nPagamento mensal renovação anual"),
    ("86a5xfm2r", "RF", "Office Standard", 1796367600000, "Controle de Vencimento de Office\nOffice Standard\nAngela e Virgilio"),
    ("86a5ubtqc", "Monteiro", "Office Standard", 1776754800000, "Controle de Vencimento de Office\nStandard\nPagamento mensal com renovação anual."),
    ("86a5nzdrp", "Contadez", "Registro.br", 1796626800000, "Controle de Vencimento do Registro.br\nDomínio CONTADEZCONTABILIDADE.COM.BR"),
    ("86a5ny8y9", "Condomínio Vale Verde", "Antivírus", None, "Controle de Vencimento de Antivírus\nNão tem Antivírus ainda"),
    ("86a5ny8xr", "Condomínio Vale Verde", "Office Family", 1771225200000, "Controle de Vencimento de Office"),
    ("86a5jbd3y", "Acerta", "Office Family", 1788332400000, "Controle de Vencimento de Office\nRenovação automática via cartão de crédito. Não sendo necessário validação e faturamento pela CADDI."),
    ("86a5jbckx", "Acerta", "Office Business Standard", 1774594800000, "Controle de Vencimento de Office"),
    ("86a5fr203", "Vitta", "Hospedagem Hostgator", 1799996400000, "Controle de Vencimento do Hostgator"),
    ("86a5fr1yz", "Vitta", "Antivírus", None, "Controle de Vencimento de Antivírus"),
    ("86a5fr1ya", "Vitta", "Office Basic", 1793775600000, "Controle de Vencimento de Office\nBasic\nPagamento mensal renovação anual"),
    ("86a5fr1xp", "Vitta", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a5fr1x1", "Vitta", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fr1nn", "Uemura", "Registro.br", 1884409200000, "Controle de Vencimento do Registro.br\nDomínio ntwspliberdade.com.br"),
    ("86a5fr1mv", "Uemura", "Antivírus", 1797318000000, "Controle de Vencimento de Antivírus\n8 dispositivos\nESET Anual"),
    ("86a5fr1m3", "Uemura", "Hospedagem", 1853218800000, "Controle de Vencimento da Hostgator"),
    ("86a5fr1kh", "Uemura", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a5fr1jw", "Uemura", "Office Family", 1797318000000, "Controle de Vencimento de Office\nFamily"),
    ("86a5fr19c", "Telas Real", "Antivírus", None, "Controle de Vencimento de Antivírus"),
    ("86a5fr18m", "Telas Real", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a5fr17y", "Telas Real", "Office", None, "Controle de Vencimento de Office"),
    ("86a5fr17g", "Telas Real", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fr16v", "Telas Real", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fr11a", "RF", "Antivírus", 1783666800000, "Controle de Vencimento de Antivírus\n3 dispositivos\nAnual"),
    ("86a5fr10m", "RF", "Hospedagem", 1826262000000, "Controle de Vencimento do Registro.br"),
    ("86a5fr0zw", "RF", "Office Apps for Business", 1786172400000, "Controle de Vencimento de Office\nOffice Apps for Business\n1 licença Dr Reinaldo"),
    ("86a5fr0zd", "RF", "Registro.br", 1817794800000, "Controle de Vencimento do Registro.br"),
    ("86a5fr0z1", "RF", "E-mail Exchange Plano 2", 1797836400000, "Controle de Vencimento de Exchange\nPagamento mensal com renovação anual\nPlano 2\nAngela"),
    ("86a5fr0ta", "Refrimaia", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fr0rf", "Refrimaia", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fr0qy", "Refrimaia", "Office Standard", 1796886000000, "Controle de Vencimento de Office\nStandard\nPagamento mensal com renovação anual"),
    ("86a5fr0q2", "Refrimaia", "Antivírus", 1799996400000, "Controle de Vencimento de Antivírus"),
    ("86a5fqzj7", "Previato", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fqzhm", "Previato", "E-mail", None, "Controle de Vencimento de Exchange\nRenovação automática cartão de crédito"),
    ("86a5fqzh4", "Previato", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fqzgd", "Previato", "Office", None, "Controle de Vencimento de Office\nConfuso\nMaioria 2021, alguns Office 365, renovação automática"),
    ("86a5fqzff", "Previato", "Antivírus", 1836716400000, "Controle de Vencimento de Antivírus"),
    ("86a5fqynx", "Patrono", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fqyne", "Patrono", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fqymw", "Patrono", "Office Family", 1799391600000, "Controle de Vencimento de Office\nFamily"),
    ("86a5fqyme", "Patrono", "Antivírus", None, "Controle de Vencimento de Antivírus\nÉ mensal."),
    ("86a5fqykz", "Patrono", "E-mail", 1794726000000, "Controle de Vencimento de Exchange\nPagamento mensal com renovação anual"),
    ("86a5fq8b7", "North", "Office", None, "Controle de Vencimento de Office\nGerenciado pelo Gilson"),
    ("86a5fq8ar", "North", "E-mail", None, "Controle de Vencimento de Exchange\nGerenciado pelo Gilson"),
    ("86a5fq8ac", "North", "Registro.br", None, "Controle de Vencimento do Registro.br\nGerenciado pelo Gilson"),
    ("86a5fq89z", "North", "Antivírus", 1789455600000, "Controle de Vencimento de Antivírus\nESET\n16 dispositivos"),
    ("86a5fq897", "North", "Hospedagem", None, "Controle de Vencimento do Registro.br\nGerenciado pelo Gilson"),
    ("86a5fq80y", "Nolasco", "Office Standard", None, "Controle de Vencimento de Office\nVencimento com outro fornecedor"),
    ("86a5fq807", "Nolasco", "E-mail", None, "Controle de Vencimento de Exchange\nVencimento com outro fornecedor"),
    ("86a5fq7z5", "Nolasco", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq7yh", "Nolasco", "Antivírus", 1765782000000, "Controle de Vencimento de Antivírus"),
    ("86a5fq7xu", "Nolasco", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq7q2", "Monteiro", "Antivírus", None, "Controle de Vencimento de Antivírus\nMensal\n11 dispositivos"),
    ("86a5fq7pn", "Monteiro", "Office", 1793689200000, "Controle de Vencimento de Office\nFamily\nAnual cobrança automática cartão de crédito"),
    ("86a5fq7nr", "Monteiro", "E-mail", 1785481200000, "Controle de Vencimento de Exchange\nPagamento mensal com renovação anual"),
    ("86a5fq7mn", "Monteiro", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq7kv", "Monteiro", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq7ab", "Microvip (Innovatis)", "E-mail", None, "Controle de Vencimento de Exchange\nEles usam gmail"),
    ("86a5fq79h", "Microvip (Innovatis)", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq791", "Microvip (Innovatis)", "Office", 1799218800000, "Controle de Vencimento de Office\nFamily"),
    ("86a5fq77k", "Microvip (Innovatis)", "Antivírus", None, "Controle de Vencimento de Antivírus\nPacote mensal\n8 dispositivos"),
    ("86a5fq76z", "Microvip (Innovatis)", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq6v4", "Loto 3", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq6ud", "Loto 3", "Antivírus", None, "Controle de Vencimento de Antivírus"),
    ("86a5fq6tv", "Loto 3", "Office Family", 1805266800000, "Controle de Vencimento de Office\nFamily"),
    ("86a5fq6ru", "Loto 3", "E-mail", 1794726000000, "Controle de Vencimento de Exchange"),
    ("86a5fq6ra", "Loto 3", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq6f4", "Konthel", "Hospedagem", None, "Controle de Vencimento de provedor\nUol, administração propria."),
    ("86a5fq6e5", "Konthel", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq6dg", "Konthel", "Antivírus", 1797318000000, "Controle de Vencimento de Antivírus"),
    ("86a5fq6cf", "Konthel", "E-mail", None, "Controle de Vencimento de Exchange\nEles usam através da Uol, administração propria."),
    ("86a5fq6bg", "Konthel", "Office", 1809846000000, "Controle de Vencimento de Office"),
    ("86a5fq61p", "JJR", "E-mail", 1794726000000, "Controle de Vencimento de Exchange"),
    ("86a5fq610", "JJR", "Registro.br", 1973919600000, "Controle de Vencimento do Registro.br"),
    ("86a5fq600", "JJR", "Antivírus", 1797318000000, "Controle de Vencimento de Antivírus"),
    ("86a5fq5ze", "JJR", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq5z0", "JJR", "Office", 1797318000000, "Controle de Vencimento de Office"),
    ("86a5fq50f", "Jfercan", "Office", 1789023600000, "Controle de Vencimento de Office\nOffice Standard"),
    ("86a5fq4ze", "Jfercan", "Antivírus", None, "Controle de Vencimento de Antivírus\nESET mensal"),
    ("86a5fq4yr", "Jfercan", "Registro.br", 1865919600000, "Controle de Vencimento do Registro.br"),
    ("86a5fq4xj", "Jfercan", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq4j6", "Ferraço", "E-mail", None, "Controle de Vencimento de Exchange\nEles usam @uol"),
    ("86a5fq4he", "Ferraço", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq4gw", "Ferraço", "Antivírus", 1814338800000, "Controle de Vencimento de Antivírus\nESET 11 USUARIOS"),
    ("86a5fq4g9", "Ferraço", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq4ey", "Ferraço", "Office", None, "Controle de Vencimento de Office\nEles têm Office 2021"),
    ("86a5fq2yp", "DAZ", "Office Business Standard", 1770534000000, "Controle de Vencimento de Office Business Standard\nPagamento mensal, fidelidade 12 meses"),
    ("86a5fq2y6", "DAZ", "E-mail", 1770534000000, "Controle de Vencimento de Exchange Plano 2 (Plinio)\nMensal com fidelidade 12 meses"),
    ("86a5fq2xc", "DAZ", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq2wv", "DAZ", "Antivírus", 1799564400000, "Controle de Vencimento de Antivírus"),
    ("86a5fq2vx", "DAZ", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq2ka", "Da Soares", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq2ja", "Da Soares", "Office", None, "Controle de Vencimento de Office"),
    ("86a5fq2hn", "Da Soares", "Antivírus", 1799564400000, "Controle de Vencimento de Antivírus"),
    ("86a5fq2h5", "Da Soares", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq2gg", "Da Soares", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a5fq1m4", "Contadez", "E-mail", 1780988400000, "Controle de Vencimento de Exchange\nPagamento mensal com fidelidade 12 meses"),
    ("86a5fq1kh", "Contadez", "Hospedagem", 1784617200000, "Controle de Vencimento da Hostgator"),
    ("86a5fq1jt", "Contadez", "Antivírus", 1802674800000, "Controle de Vencimento de Antivírus"),
    ("86a5fq1jf", "Contadez", "Office", 1796799600000, "Controle de Vencimento de Office Family"),
    ("86a5fq1j8", "Contadez", "Registro.br", 1789628400000, "Controle de Vencimento do Registro.br\nDomínio smacedo.cnt.br"),
    ("86a5fq1bh", "Condomínio Alagoas", "E-mail", None, "Controle de Vencimento de E-mail\nEles usam Gmail gratuito"),
    ("86a5fq1b6", "Condomínio Alagoas", "Antivírus", 1792479600000, "Controle de Vencimento de Antivírus\nESET Anual"),
    ("86a5fq1an", "Condomínio Alagoas", "Office Family", 1796367600000, "Controle de Vencimento de Office"),
    ("86a5fq14r", "Comunicare", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq14a", "Comunicare", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq13p", "Comunicare", "Antivírus", None, "Controle de Vencimento de Antivírus"),
    ("86a5fq139", "Comunicare", "Office", None, "Controle de Vencimento de Office"),
    ("86a5fq12r", "Comunicare", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a5fq0y8", "Colégio Autêntico", "E-mail", None, "Controle de Vencimento de Exchange"),
    ("86a5fq0xx", "Colégio Autêntico", "Office", None, "Controle de Vencimento de Office"),
    ("86a5fq0xj", "Colégio Autêntico", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq0xb", "Colégio Autêntico", "Registro.br", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq0ww", "Colégio Autêntico", "Antivírus", None, "Controle de Vencimento de Antivírus"),
    ("86a5fq0qq", "Binati", "Antivírus", 1778050800000, "Controle de Vencimento de Antivírus\nESET"),
    ("86a5fq0q2", "Binati", "Office", 1804489200000, "Controle de Vencimento de Office Business Standard\nRealizado manualmente o pedido todo ano junto a SND"),
    ("86a5fq0pe", "Binati", "Hospedagem", None, "Controle de Vencimento do Terra\nPacote Mensal"),
    ("86a5fq0nu", "Binati", "Registro.br", 1984374000000, "Controle de Vencimento do Registro.br"),
    ("86a5fq091", "Atelier Vanessa", "Office Business Standard", 1774594800000, "Controle de Vencimento de Office"),
    ("86a5fq08r", "Atelier Vanessa", "Hospedagem", 1799996400000, "Controle de Vencimento do UOL\nO Domínio está no Painel da Uol\nvanessaabbud.com"),
    ("86a5fq07x", "Atelier Vanessa", "Antivírus ESET", None, "Controle de Vencimento de Antivírus\nPacote Mensal\n13 dispositivos"),
    ("86a5fq01h", "Acerta", "Antivírus", None, "Controle de Vencimento de Antivírus\nLICENÇA ESET MENSAL 35 DISPOSITIVOS"),
    ("86a5fq015", "Acerta", "Hospedagem", None, "Controle de Vencimento do Registro.br"),
    ("86a5fq00t", "Acerta", "Registro.br", None, "Controle de Vencimento do Registro.br\nEstá com a empresa do Site deles"),
    ("86a5fq008", "Acerta", "Office Business Basic", 1774594800000, "Controle de Vencimento de Office"),
]


def categoria(produto: str) -> str:
    p = produto.lower()
    if "backup" in p:
        return "Backup"
    if "office" in p or "microsoft 365" in p:
        return "Office / M365"
    if "e-mail" in p or "exchange" in p:
        return "E-mail"
    if "antiv" in p:
        return "Antivírus"
    if "registro.br" in p:
        return "Domínio"
    if "hospedagem" in p:
        return "Hospedagem"
    return "Outros"


def observacoes(desc: str) -> str:
    """Remove a linha padrão 'Controle de Vencimento de ...' e mantém o resto."""
    linhas = [l.strip() for l in desc.splitlines() if l.strip()]
    if linhas and re.match(r"^Controle de Vencimento", linhas[0], re.I):
        linhas = linhas[1:]
    return " | ".join(linhas)


def main() -> None:
    registros = []
    for cid, cliente, produto, due, desc in RAW:
        venc = (
            datetime.fromtimestamp(due / 1000, BRT).date().isoformat() if due else None
        )
        registros.append(
            {
                "id": cid,
                "cliente": cliente,
                "produto": produto.strip(),
                "categoria": categoria(produto),
                "vencimento": venc,
                "observacoes": observacoes(desc),
                "numero_serie": None,
                "quantidade": None,
                "clickup_url": f"https://app.clickup.com/t/{cid}",
            }
        )
    registros.sort(key=lambda r: (r["cliente"].lower(), r["categoria"], r["produto"]))

    out = ROOT / "data"
    out.mkdir(exist_ok=True)
    (out / "licencas.json").write_text(
        json.dumps(registros, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with open(out / "licencas.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(registros[0].keys()), delimiter=";")
        w.writeheader()
        w.writerows(registros)
    print(f"{len(registros)} licenças gravadas em {out}")


if __name__ == "__main__":
    main()
