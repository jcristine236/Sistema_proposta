"""Telas dos relatórios por setor (nucleo.relatorios): lista com o resumo de cada um, relatório completo
com filtros e exportação para Excel e CSV."""

import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone

from nucleo import relatorios as rel
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao
from nucleo.limite import permitir

MAX_TELA = 500
MAX_EXPORTAR = 50_000
_ID = re.compile(r"^[A-Za-z0-9_-]{0,40}$")


def _usuarios(empresa):
    from django.db.models import Q

    from nucleo.models import Usuario

    return list(Usuario.objects.filter(Q(membros__empresa=empresa) | Q(todas_empresas=True), ativo=True)
                .distinct().order_by("nome").only("id", "nome"))


def _contexto(request, r: rel.Relatorio | None = None) -> rel.Contexto:
    chave, inicio, fim, _, _ = rel.ler_periodo(request.GET)
    resp = request.GET.get("responsavel") or ""
    valores = {}
    for f in (r.filtros if r else []):
        v = request.GET.get(f.chave) or ""
        if v and v in {str(o[0]) for o in f.opcoes(request.empresa)}:
            valores[f.chave] = v
    return rel.Contexto(request.empresa, request.usuario, request, inicio, fim, chave,
                        resp if _ID.match(resp) else "", valores)


def _setor(request, depto):
    if depto not in rel.DEPTOS:
        raise Http404
    return rel.do_setor(depto, request.empresa, request.usuario)


def _filtros_tela(request, r=None):
    chave, _, _, de, ate = rel.ler_periodo(request.GET)
    return {"periodo": chave, "periodos": rel.PERIODOS, "de": de, "ate": ate,
            "responsavel": request.GET.get("responsavel") or "",
            "usuarios": _usuarios(request.empresa) if (r is None or r.por_responsavel) else [],
            "extras": [{"f": f, "opcoes": f.opcoes(request.empresa), "valor": request.GET.get(f.chave) or ""}
                       for f in (r.filtros if r else [])]}


@exige_sessao()
def indice(request, depto):
    lista = _setor(request, depto)
    if not lista:
        from django.shortcuts import redirect

        return redirect("/admin/sem-permissao")
    ctx = _contexto(request)
    cartoes = []
    for r in lista:
        try:
            res = r.gerar(ctx)
        except Exception:  # noqa: BLE001 — um relatório com problema não derruba a lista inteira
            import logging

            logging.getLogger(__name__).exception("Relatório %s/%s falhou", depto, r.chave)
            res = None
        cartoes.append({"r": r, "resumo": res.resumo[:4] if res else [], "linhas": len(res.linhas) if res else 0,
                        "erro": res is None})
    return render(request, "painel/relatorios/indice.html", {
        "depto": depto, "titulo": rel.DEPTOS[depto], "cartoes": cartoes, "qs": request.GET.urlencode(),
        **_filtros_tela(request)})


@exige_sessao()
def detalhe(request, depto, chave):
    r = next((x for x in _setor(request, depto) if x.chave == chave), None)
    if r is None:
        raise Http404
    ctx = _contexto(request, r)
    res = r.gerar(ctx)
    formato = request.GET.get("formato")
    if formato in ("csv", "xlsx"):
        if not permitir(f"exportar:{request.usuario.id}", 60, 60 * 60):
            return HttpResponse("Muitas exportações seguidas. Tente de novo em alguns minutos.", status=429)
        auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXPORTAR", entidade="Relatorio",
                entidade_id=f"{depto}/{chave}", descricao=f"{r.titulo} ({len(res.linhas)} linhas, {formato})")
        return (_xlsx if formato == "xlsx" else _csv)(r, res, ctx)
    tot = rel.totais(res)
    linhas = [[{"v": rel.formatar(li.get(c.chave), c.tipo), "link": _link(li.get(c.chave)) if c.tipo == "link" else "",
                "num": c.tipo not in ("texto", "link", "data", "datahora")} for c in res.colunas]
              for li in res.linhas[:MAX_TELA]]
    rodape = [{"v": rel.formatar(tot[c.chave], c.tipo) if tot and c.chave in tot else "",
               "num": c.chave in (tot or {})} for c in res.colunas] if tot else None
    return render(request, "painel/relatorios/detalhe.html", {
        "depto": depto, "titulo_setor": rel.DEPTOS[depto], "r": r, "res": res, "linhas": linhas, "rodape": rodape,
        "cortado": len(res.linhas) > MAX_TELA, "total_linhas": len(res.linhas), "qs": request.GET.urlencode(),
        "outros": [x for x in _setor(request, depto) if x.chave != chave], **_filtros_tela(request, r)})


def _link(v):
    if isinstance(v, (list, tuple)) and len(v) == 2 and str(v[1]).startswith("/admin/"):
        return v[1]
    return ""


def _nome_arquivo(r, ctx, ext):
    return f"{r.depto}-{r.chave}-{ctx.inicio.date().isoformat()}.{ext}"


def _valor_planilha(v, tipo):
    if v is None or v == "":
        return None
    if tipo == "link":
        return v[0] if isinstance(v, (list, tuple)) else str(v)
    if tipo in ("inteiro", "numero", "dinheiro", "pct", "dias", "horas"):
        return float(v)
    if tipo == "datahora" and isinstance(v, datetime):
        return timezone.localtime(v).replace(tzinfo=None)
    if tipo == "data" and isinstance(v, datetime):
        return timezone.localtime(v).date()
    if isinstance(v, (date, Decimal)):
        return v
    return str(v)


def _csv(r, res, ctx):
    buf = io.StringIO()
    buf.write("\ufeff")  # o Excel abre com acentos certos
    w = csv.writer(buf, delimiter=";")
    w.writerow([c.titulo for c in res.colunas])
    for li in res.linhas[:MAX_EXPORTAR]:
        linha = []
        for c in res.colunas:
            v = li.get(c.chave)
            if c.tipo in ("inteiro", "numero", "dinheiro", "pct", "dias", "horas") and v not in (None, ""):
                linha.append(f"{float(v):.2f}".replace(".", ",") if c.tipo != "inteiro" else str(int(v)))
            else:
                linha.append("" if v in (None, "") else rel.formatar(v, c.tipo))
        w.writerow(_sem_formula(linha))
    resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{_nome_arquivo(r, ctx, "csv")}"'
    return resp


def _sem_formula(linha):
    """Texto que começa com = + - @ vira texto no Excel (evita fórmula vinda de dado digitado)."""
    return [("'" + x) if isinstance(x, str) and x[:1] in ("=", "+", "@") or (isinstance(x, str) and x[:1] == "-"
                                                                             and not x[1:2].isdigit()) else x
            for x in linha]


def _xlsx(r, res, ctx):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = r.titulo[:31]
    ws.append([f"{r.titulo} · {ctx.empresa.nome}"])
    ws["A1"].font = Font(bold=True, size=13)
    fim = timezone.localtime(ctx.fim - timedelta(days=1)).date()
    ws.append([f"Período: {timezone.localtime(ctx.inicio).date():%d/%m/%Y} a {fim:%d/%m/%Y}"])
    for rot, val in res.resumo:
        ws.append([rot, val])
    ws.append([])
    ws.append([c.titulo for c in res.colunas])
    cab = ws.max_row
    for cel in ws[cab]:
        cel.font = Font(bold=True, color="FFFFFF")
        cel.fill = PatternFill("solid", fgColor="1E293B")
    formatos = {"dinheiro": '"R$" #,##0.00', "pct": '0.0"%"', "numero": "#,##0.00", "inteiro": "#,##0",
                "dias": '0.0" dias"', "horas": '0.0" h"', "data": "DD/MM/YYYY", "datahora": "DD/MM/YYYY HH:MM"}
    for li in res.linhas[:MAX_EXPORTAR]:
        ws.append(_sem_formula([_valor_planilha(li.get(c.chave), c.tipo) for c in res.colunas]))
        for i, c in enumerate(res.colunas, start=1):
            if c.tipo in formatos:
                ws.cell(row=ws.max_row, column=i).number_format = formatos[c.tipo]
    tot = rel.totais(res)
    if tot:
        ws.append([("Total" if i == 0 else (float(tot[c.chave]) if c.chave in tot else None))
                   for i, c in enumerate(res.colunas)])
        for i, c in enumerate(res.colunas, start=1):
            cel = ws.cell(row=ws.max_row, column=i)
            cel.font = Font(bold=True)
            if c.tipo in formatos:
                cel.number_format = formatos[c.tipo]
    for i, c in enumerate(res.colunas, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(12, min(45, len(c.titulo) + 6))
    ws.freeze_panes = ws.cell(row=cab + 1, column=1)
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(),
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{_nome_arquivo(r, ctx, "xlsx")}"'
    return resp
