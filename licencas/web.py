"""Interface web do sistema de licenças.

    python -m licencas.web          # http://localhost:5000
"""
import calendar
import csv
import io
from datetime import date
from functools import wraps

from flask import (Flask, Response, abort, flash, redirect, render_template, request,
                   session, url_for)

from . import config, db, regras

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

ORDEM_SITUACAO = {"VENCIDA": 0, "CRÍTICO": 1, "ATENÇÃO": 2, "OK": 3, "SEM DATA": 4, "INATIVA": 5}
CAMPOS = ["cliente", "produto", "categoria", "fornecedor", "numero_serie", "quantidade",
          "periodicidade", "vencimento", "observacoes"]


@app.template_filter("br")
def data_br(v):
    if not v:
        return "—"
    a, m, d = v[:10].split("-")
    return f"{d}/{m}/{a}" + v[10:16]


def con():
    c = db.conectar()
    db.criar(c)
    return c


def exige_login(f):
    @wraps(f)
    def w(*a, **k):
        if config.APP_SENHA and not session.get("ok"):
            return redirect(url_for("login", next=request.path))
        return f(*a, **k)
    return w


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("senha") == config.APP_SENHA:
            session["ok"] = True
            return redirect(request.args.get("next") or url_for("index"))
        flash("Senha incorreta.", "erro")
    return render_template("login.html")


@app.route("/sair")
def sair():
    session.clear()
    return redirect(url_for("login"))


def enriquecer(r, hoje):
    d = dict(r)
    d["dias"] = regras.dias_para_vencer(d["vencimento"], hoje)
    d["situacao"] = regras.situacao(d["vencimento"], hoje, d["ativo"])
    return d


@app.route("/")
@exige_login
def index():
    hoje = config.hoje()
    with con() as c:
        regs = [enriquecer(r, hoje) for r in c.execute("SELECT * FROM licencas")]
        clientes = [r[0] for r in c.execute("SELECT DISTINCT cliente FROM licencas ORDER BY cliente COLLATE NOCASE")]
    resumo = {k: 0 for k in ORDEM_SITUACAO}
    for r in regs:
        resumo[r["situacao"]] += 1

    q = request.args.get("q", "").strip().lower()
    f_sit = request.args.get("situacao", "")
    f_cat = request.args.get("categoria", "")
    f_cli = request.args.get("cliente", "")
    if not f_sit:
        regs = [r for r in regs if r["situacao"] != "INATIVA"]
    else:
        regs = [r for r in regs if r["situacao"] == f_sit]
    if f_cat:
        regs = [r for r in regs if r["categoria"] == f_cat]
    if f_cli:
        regs = [r for r in regs if r["cliente"] == f_cli]
    if q:
        regs = [r for r in regs if q in " ".join(str(r[k] or "") for k in
                ("cliente", "produto", "numero_serie", "fornecedor", "observacoes")).lower()]
    regs.sort(key=lambda r: (ORDEM_SITUACAO[r["situacao"]], r["vencimento"] or "9999", r["cliente"].lower()))
    return render_template("index.html", regs=regs, resumo=resumo, clientes=clientes,
                           categorias=db.CATEGORIAS, hoje=hoje, args=request.args)


def _form_valores():
    v = {k: (request.form.get(k) or "").strip() or None for k in CAMPOS}
    if not v["cliente"] or not v["produto"]:
        raise ValueError("Cliente e produto são obrigatórios.")
    if v["quantidade"]:
        v["quantidade"] = int(v["quantidade"])
    if v["vencimento"]:
        date.fromisoformat(v["vencimento"])
    v["categoria"] = v["categoria"] or "Outros"
    v["renovacao_automatica"] = 1 if request.form.get("renovacao_automatica") else 0
    return v


@app.route("/licenca/nova", methods=["GET", "POST"])
@exige_login
def nova():
    if request.method == "POST":
        try:
            v = _form_valores()
        except ValueError as e:
            flash(str(e), "erro")
            return render_template("form.html", lic=request.form, categorias=db.CATEGORIAS,
                                   periodicidades=db.PERIODICIDADES, clientes=_clientes())
        ts = config.agora()
        with con() as c:
            cols = list(v)
            cur = c.execute(
                f"INSERT INTO licencas ({','.join(cols)}, criado_em, atualizado_em) "
                f"VALUES ({','.join('?' * len(cols))}, ?, ?)", [*v.values(), ts, ts])
        flash("Licença cadastrada.", "ok")
        return redirect(url_for("detalhe", id=cur.lastrowid))
    return render_template("form.html", lic={"cliente": request.args.get("cliente", "")},
                           categorias=db.CATEGORIAS, periodicidades=db.PERIODICIDADES, clientes=_clientes())


def _clientes():
    with con() as c:
        return [r[0] for r in c.execute("SELECT DISTINCT cliente FROM licencas ORDER BY cliente COLLATE NOCASE")]


def _get(c, id):
    r = c.execute("SELECT * FROM licencas WHERE id=?", (id,)).fetchone()
    if not r:
        abort(404)
    return r


@app.route("/licenca/<int:id>")
@exige_login
def detalhe(id):
    hoje = config.hoje()
    with con() as c:
        lic = enriquecer(_get(c, id), hoje)
        renov = c.execute("SELECT * FROM renovacoes WHERE licenca_id=? ORDER BY id DESC", (id,)).fetchall()
        notif = c.execute("SELECT * FROM notificacoes WHERE licenca_id=? ORDER BY id DESC LIMIT 30", (id,)).fetchall()
    return render_template("detalhe.html", lic=lic, renov=renov, notif=notif,
                           sugestao=sugerir_vencimento(lic))


@app.route("/licenca/<int:id>/editar", methods=["GET", "POST"])
@exige_login
def editar(id):
    with con() as c:
        lic = _get(c, id)
        if request.method == "POST":
            try:
                v = _form_valores()
            except ValueError as e:
                flash(str(e), "erro")
                return render_template("form.html", lic={**dict(lic), **request.form}, categorias=db.CATEGORIAS,
                                       periodicidades=db.PERIODICIDADES, clientes=_clientes())
            sets = ", ".join(f"{k}=?" for k in v)
            c.execute(f"UPDATE licencas SET {sets}, atualizado_em=? WHERE id=?", [*v.values(), config.agora(), id])
            flash("Licença atualizada.", "ok")
            return redirect(url_for("detalhe", id=id))
    return render_template("form.html", lic=lic, categorias=db.CATEGORIAS,
                           periodicidades=db.PERIODICIDADES, clientes=_clientes())


def _somar_meses(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    a, m = d.year + m // 12, m % 12 + 1
    return date(a, m, min(d.day, calendar.monthrange(a, m)[1]))


def sugerir_vencimento(lic) -> str:
    base = date.fromisoformat(lic["vencimento"]) if lic["vencimento"] else config.hoje()
    meses = {"Mensal": 1, "Anual": 12, "Bienal": 24, "Trienal": 36}.get(lic["periodicidade"] or "", 12)
    return _somar_meses(base, meses).isoformat()


@app.route("/licenca/<int:id>/baixa", methods=["POST"])
@exige_login
def baixa(id):
    novo = request.form.get("vencimento_novo", "")
    try:
        date.fromisoformat(novo)
    except ValueError:
        flash("Informe a nova data de vencimento.", "erro")
        return redirect(url_for("detalhe", id=id))
    with con() as c:
        lic = _get(c, id)
        ts = config.agora()
        c.execute("INSERT INTO renovacoes (licenca_id, vencimento_anterior, vencimento_novo, observacao, registrado_em)"
                  " VALUES (?,?,?,?,?)", (id, lic["vencimento"], novo, request.form.get("observacao") or None, ts))
        c.execute("UPDATE licencas SET vencimento=?, atualizado_em=? WHERE id=?", (novo, ts, id))
    flash(f"Renovação registrada. Novo vencimento: {data_br(novo)}. Avisos reiniciados.", "ok")
    return redirect(url_for("detalhe", id=id))


@app.route("/licenca/<int:id>/ativo", methods=["POST"])
@exige_login
def alternar_ativo(id):
    with con() as c:
        lic = _get(c, id)
        c.execute("UPDATE licencas SET ativo=?, atualizado_em=? WHERE id=?", (0 if lic["ativo"] else 1, config.agora(), id))
    flash("Licença desativada (não gera mais avisos)." if lic["ativo"] else "Licença reativada.", "ok")
    return redirect(url_for("detalhe", id=id))


@app.route("/licenca/<int:id>/excluir", methods=["POST"])
@exige_login
def excluir(id):
    with con() as c:
        _get(c, id)
        c.execute("DELETE FROM licencas WHERE id=?", (id,))
    flash("Licença excluída.", "ok")
    return redirect(url_for("index"))


@app.route("/exportar.csv")
@exige_login
def exportar():
    hoje = config.hoje()
    with con() as c:
        regs = [enriquecer(r, hoje) for r in c.execute("SELECT * FROM licencas ORDER BY cliente, produto")]
    buf = io.StringIO()
    cols = ["id", "cliente", "produto", "categoria", "fornecedor", "numero_serie", "quantidade",
            "periodicidade", "renovacao_automatica", "vencimento", "dias", "situacao", "ativo", "observacoes"]
    w = csv.DictWriter(buf, fieldnames=cols, delimiter=";", extrasaction="ignore")
    w.writeheader()
    w.writerows(regs)
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=licencas-{hoje}.csv"})


def main():
    app.run(host="0.0.0.0", port=5000, debug=False)


if __name__ == "__main__":
    main()
