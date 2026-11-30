"""
Consulta de vencimentos de licenças.

Uso:
  python scripts/consultar.py                 # resumo + próximos 60 dias
  python scripts/consultar.py --dias 30       # janela de 30 dias
  python scripts/consultar.py --cliente rf    # filtra por cliente
  python scripts/consultar.py --sem-data      # lista licenças sem vencimento cadastrado
"""
import argparse
import json
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "data" / "licencas.json"


def situacao(venc: str | None, hoje: date) -> tuple[str, int | None]:
    if not venc:
        return "SEM DATA", None
    dias = (date.fromisoformat(venc) - hoje).days
    if dias < 0:
        return "VENCIDA", dias
    if dias <= 30:
        return "CRÍTICO", dias
    if dias <= 60:
        return "ATENÇÃO", dias
    return "OK", dias


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=60)
    ap.add_argument("--cliente")
    ap.add_argument("--sem-data", action="store_true")
    ap.add_argument("--hoje", help="data de referência AAAA-MM-DD")
    a = ap.parse_args()

    hoje = date.fromisoformat(a.hoje) if a.hoje else date.today()
    regs = json.loads(BASE.read_text(encoding="utf-8"))
    if a.cliente:
        regs = [r for r in regs if a.cliente.lower() in r["cliente"].lower()]

    for r in regs:
        r["situacao"], r["dias"] = situacao(r["vencimento"], hoje)

    cont: dict[str, int] = {}
    for r in regs:
        cont[r["situacao"]] = cont.get(r["situacao"], 0) + 1
    print(f"Referência: {hoje.isoformat()} | Total: {len(regs)}")
    print("  " + " | ".join(f"{k}: {v}" for k, v in sorted(cont.items())))
    print()

    if a.sem_data:
        sel = [r for r in regs if r["dias"] is None]
    else:
        sel = sorted(
            (r for r in regs if r["dias"] is not None and r["dias"] <= a.dias),
            key=lambda r: r["dias"],
        )
    for r in sel:
        d = "" if r["dias"] is None else f"{r['dias']:>5}d"
        v = r["vencimento"] or "—"
        print(f"{r['situacao']:<9} {v:<10} {d:>6}  {r['cliente']:<24} {r['produto']}")


if __name__ == "__main__":
    main()
