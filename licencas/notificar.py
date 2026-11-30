"""Envia o e-mail diário de licenças perto do vencimento / vencidas.

Agende para rodar 1x por dia (ex.: 07:30):
    python -m licencas.notificar

Opções:
    --simular        não envia; mostra o que seria enviado (e salva o HTML em data/emails_enviados/)
    --hoje AAAA-MM-DD  data de referência (testes)
    --teste          envia um e-mail simples para validar a configuração SMTP
"""
import argparse
import html
import smtplib
import ssl
import sys
from datetime import date
from email.message import EmailMessage

from . import config, db, regras

GRUPOS = [  # (título, cor, função que diz se a linha pertence ao grupo)
    ("Vencidas — aguardando baixa", "#b42318", lambda d: d < 0),
    ("Vencem hoje", "#b42318", lambda d: d == 0),
    ("Vencem em até 3 dias", "#c4320a", lambda d: 1 <= d <= 3),
    ("Vencem em até 7 dias", "#b54708", lambda d: 4 <= d <= 7),
    ("Vencem em até 15 dias", "#a15c07", lambda d: 8 <= d <= 15),
    ("Vencem em até 30 dias", "#344054", lambda d: 16 <= d <= 30),
]


def pendentes(con, hoje: date) -> list[dict]:
    """Licenças ativas cujo aviso de hoje ainda não foi enviado."""
    out = []
    rows = con.execute(
        "SELECT * FROM licencas WHERE ativo = 1 AND vencimento IS NOT NULL ORDER BY vencimento"
    ).fetchall()
    for r in rows:
        marco = regras.marco_atual(r["vencimento"], hoje)
        if not marco:
            continue
        ja = con.execute(
            "SELECT 1 FROM notificacoes WHERE licenca_id=? AND vencimento=? AND marco=?",
            (r["id"], r["vencimento"], marco),
        ).fetchone()
        if ja:
            continue
        item = dict(r)
        item["marco"] = marco
        item["dias"] = regras.dias_para_vencer(r["vencimento"], hoje)
        out.append(item)
    return out


def _br(d: str) -> str:
    a, m, dd = d.split("-")
    return f"{dd}/{m}/{a}"


def montar_email(itens: list[dict], hoje: date) -> tuple[str, str, str]:
    venc = sum(1 for i in itens if i["dias"] < 0)
    prox = len(itens) - venc
    partes = []
    if prox:
        partes.append(f"{prox} a vencer")
    if venc:
        partes.append(f"{venc} vencida(s)")
    assunto = f"[Licenças] {' e '.join(partes)} — {hoje.strftime('%d/%m/%Y')}"

    h = [
        "<div style='font-family:Segoe UI,Arial,sans-serif;color:#101828;max-width:760px'>",
        f"<h2 style='margin:0 0 4px'>Licenças para renovar</h2>",
        f"<p style='margin:0 0 16px;color:#475467'>Referência {hoje.strftime('%d/%m/%Y')}. "
        "Os avisos se repetem até a renovação ser baixada no sistema.</p>",
    ]
    txt = [f"Licenças para renovar — {hoje.strftime('%d/%m/%Y')}", ""]
    for titulo, cor, cond in GRUPOS:
        g = [i for i in itens if cond(i["dias"])]
        if not g:
            continue
        h.append(f"<h3 style='color:{cor};margin:20px 0 6px'>{titulo} ({len(g)})</h3>")
        h.append("<table cellpadding='6' style='border-collapse:collapse;width:100%;font-size:14px'>")
        h.append("<tr style='background:#f2f4f7;text-align:left'><th>Cliente</th><th>Produto</th>"
                 "<th>Vencimento</th><th>Dias</th><th>Obs.</th><th></th></tr>")
        txt.append(f"== {titulo} ({len(g)}) ==")
        for i in g:
            dias = f"{-i['dias']} atrasado" if i["dias"] < 0 else str(i["dias"])
            link = f"{config.APP_URL}/licenca/{i['id']}"
            obs = i["observacoes"] or ""
            h.append(
                "<tr style='border-bottom:1px solid #eaecf0'>"
                f"<td>{html.escape(i['cliente'])}</td><td>{html.escape(i['produto'])}</td>"
                f"<td>{_br(i['vencimento'])}</td><td>{dias}</td>"
                f"<td style='color:#475467'>{html.escape(obs)}</td>"
                f"<td><a href='{link}'>Dar baixa</a></td></tr>"
            )
            txt.append(f"- {i['cliente']} | {i['produto']} | {_br(i['vencimento'])} | {dias} | {link}")
        h.append("</table>")
        txt.append("")
    h.append(f"<p style='margin-top:24px'><a href='{config.APP_URL}'>Abrir o sistema de licenças</a></p></div>")
    return assunto, "\n".join(txt), "".join(h)


def enviar(assunto: str, texto: str, corpo_html: str | None = None) -> None:
    if not (config.SMTP_USUARIO and config.SMTP_SENHA and config.NOTIFICAR_PARA):
        raise RuntimeError("Configure SMTP_USUARIO, SMTP_SENHA e NOTIFICAR_PARA no arquivo .env")
    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = config.SMTP_REMETENTE
    msg["To"] = ", ".join(config.NOTIFICAR_PARA)
    msg.set_content(texto)
    if corpo_html:
        msg.add_alternative(corpo_html, subtype="html")
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(config.SMTP_USUARIO, config.SMTP_SENHA)
        s.send_message(msg)


def executar(hoje: date, simular: bool = False) -> int:
    with db.conectar() as con:
        db.criar(con)
        itens = pendentes(con, hoje)
        if not itens:
            print("Nenhum aviso pendente hoje.")
            return 0
        assunto, texto, corpo = montar_email(itens, hoje)
        if simular:
            pasta = config.ROOT / "data" / "emails_enviados"
            pasta.mkdir(parents=True, exist_ok=True)
            arq = pasta / f"simulado-{hoje.isoformat()}.html"
            arq.write_text(corpo, encoding="utf-8")
            print(assunto)
            print(texto)
            print(f"\n(simulação — nada enviado; HTML salvo em {arq})")
            return len(itens)
        enviar(assunto, texto, corpo)
        ts = config.agora()
        con.executemany(
            "INSERT OR IGNORE INTO notificacoes (licenca_id, vencimento, marco, enviado_em) VALUES (?,?,?,?)",
            [(i["id"], i["vencimento"], i["marco"], ts) for i in itens],
        )
        con.commit()
        print(f"E-mail enviado para {', '.join(config.NOTIFICAR_PARA)}: {assunto}")
        return len(itens)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--hoje")
    ap.add_argument("--teste", action="store_true")
    a = ap.parse_args()
    if a.teste:
        enviar("[Licenças] Teste de configuração", "Se você recebeu este e-mail, o SMTP está funcionando.")
        print("E-mail de teste enviado.")
        return
    hoje = date.fromisoformat(a.hoje) if a.hoje else config.hoje()
    try:
        executar(hoje, a.simular)
    except Exception as e:  # noqa: BLE001
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
