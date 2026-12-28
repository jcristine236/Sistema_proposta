"""Fontes de leads: Google Maps, planilha, formulários de captura e extensão do navegador."""

import csv
import hashlib
import io
import json
import re
import secrets
import zipfile
from pathlib import Path
from urllib.parse import quote

from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render

from contatos.models import Contato, Etiqueta
from integracoes import cofre
from leads import captura as cp
from leads import google
from leads.models import FormularioCaptura, ImportacaoPlanilha, TokenCaptura
from nucleo.auditoria import auditar
from nucleo.auth import exige_sessao, pode_agir
from nucleo.eventos import consultar
from nucleo.permissoes import pode
from painel.views.cadastros import txt

MAX_LINHAS, MAX_ARQUIVO = 3000, 8 * 1024 * 1024


def _etiqueta(request, f):
    et = Etiqueta.objects.filter(empresa=request.empresa, id=f.get("etiqueta")).first() if f.get("etiqueta") else None
    nova = txt(f, "nova_etiqueta", 40)
    if et is None and nova:
        et, _ = Etiqueta.objects.get_or_create(empresa=request.empresa, nome=nova, defaults={"cor": "#2563eb"})
    return et


def _ok(url, msg):
    sep = "&" if "?" in url else "?"
    return redirect(f"{url}{sep}msg={quote(msg)}")


@exige_sessao("leads")
def fontes(request):
    empresa = request.empresa
    return render(request, "leads/fontes.html", {
        "tem_google": bool(google.chave(empresa)),
        "n_formularios": FormularioCaptura.objects.filter(empresa=empresa, ativo=True).count(),
        "tem_token": TokenCaptura.objects.filter(usuario=request.usuario, empresa=empresa).exists(),
    })


# ------------------------------------------------------------------ Google Maps

@exige_sessao("leads")
def google_view(request):
    empresa, u = request.empresa, request.usuario
    pode_config = pode(u, "leads", "configurar")
    if request.method == "POST":
        f = request.POST
        if f.get("acao") == "chave":
            if not pode_config:
                raise Http404
            if f.get("remover"):
                cofre.apagar(empresa, google.COFRE)
                return _ok("/admin/leads/google", "Chave removida.")
            k = txt(f, "chave", 200)
            if k:
                cofre.guardar(empresa, google.COFRE, {"chave": k}, usuario=u)
                auditar(request, usuario=u, empresa_id=empresa.id, acao="EDITAR", entidade="Integracao",
                        entidade_id=None, descricao="Chave do Google Maps")
            return _ok("/admin/leads/google", "Chave salva.")
        if f.get("acao") == "adicionar":
            if not pode_agir(request, "leads", "criar"):
                raise Http404
            return _google_adicionar(request, f)
        raise Http404
    q = (request.GET.get("q") or "").strip()[:200]
    lugares, proxima, erro = [], "", ""
    if q and google.chave(empresa):
        try:
            lugares, proxima = google.buscar(empresa, q, (request.GET.get("pagina") or "")[:400])
        except google.ErroGoogle as e:
            erro = str(e)
        existentes = set(Contato.objects.filter(empresa=empresa, excluido_em__isnull=True,
                                                organizacao__in=[x["nome"] for x in lugares])
                         .values_list("organizacao", flat=True))
        for x in lugares:
            x["ja"] = x["nome"] in existentes
            x["json"] = json.dumps({k: x[k] for k in ("nome", "endereco", "cidade", "uf", "telefone", "site",
                                                      "categoria", "mapa")}, ensure_ascii=False)
    return render(request, "leads/google.html", {
        "q": q, "lugares": lugares, "proxima": proxima, "erro": erro, "tem_chave": bool(google.chave(empresa)),
        "pode_config": pode_config, "etiquetas": Etiqueta.objects.filter(empresa=empresa).order_by("nome"),
        "msg": request.GET.get("msg", "")[:300],
    })


def _google_adicionar(request, f):
    empresa, u = request.empresa, request.usuario
    et = _etiqueta(request, f)
    ler = bool(f.get("ler_site"))
    novos = existentes = 0
    from fila.tarefas import enfileirar

    for bruto in f.getlist("lugar")[:60]:
        try:
            x = json.loads(bruto)
        except ValueError:
            continue
        if not isinstance(x, dict) or not x.get("nome"):
            continue
        nota = " · ".join(v for v in (str(x.get("endereco") or "")[:300], str(x.get("mapa") or "")[:300]) if v)
        r = cp.registrar(empresa, cp.Dados(origem="Google Maps", organizacao=str(x["nome"]), telefone=str(x.get("telefone") or ""),
                                           site=str(x.get("site") or ""), cidade=str(x.get("cidade") or ""),
                                           uf=str(x.get("uf") or ""), segmento=str(x.get("categoria") or ""), nota=nota),
                         usuario=u, etiqueta=et)
        if r.novo_contato:
            novos += 1
            if ler and r.contato.site:
                enfileirar("leads.ler_site", empresa=empresa, chave=f"site:{r.contato.id}", contato_id=r.contato.id,
                           usuario_id=u.id)
        else:
            existentes += 1
    msg = f"{novos} lead(s) novo(s) do Google Maps."
    if existentes:
        msg += f" {existentes} já estavam no CRM."
    if ler and novos:
        msg += " Lendo os sites para achar e-mail e CNPJ."
    return _ok("/admin/leads/lista", msg)


# ------------------------------------------------------------------ planilha

DESTINOS = {
    "": "Ignorar",
    "organizacao": "Empresa (nome)", "cnpj": "CNPJ", "email_empresa": "E-mail da empresa", "telefone": "Telefone",
    "site": "Site", "cidade": "Cidade", "uf": "UF", "segmento": "Segmento / nicho",
    "linkedin_empresa": "LinkedIn da empresa", "funcionarios": "Funcionários",
    "nome": "Pessoa: nome", "email": "Pessoa: e-mail", "celular": "Pessoa: celular", "cargo": "Pessoa: cargo",
    "linkedin": "Pessoa: LinkedIn", "nota": "Observação",
}
_PALPITES = [
    ("cnpj", r"cnpj"), ("email_empresa", r"e-?mail.*(empresa|corporativo)"), ("email", r"e-?mail|correio"),
    ("linkedin_empresa", r"linkedin.*(empresa|company)"), ("linkedin", r"linkedin"), ("site", r"site|website|url"),
    ("celular", r"celular|whats|m[oó]vel"), ("telefone", r"telefone|fone|phone"), ("cargo", r"cargo|fun[cç][aã]o|title|t[ií]tulo"),
    ("organizacao", r"empresa|raz[aã]o|fantasia|company|organiza"), ("nome", r"^nome|contato|name|pessoa"),
    ("cidade", r"cidade|munic[ií]pio|city"), ("uf", r"^uf$|estado|state"), ("segmento", r"segmento|nicho|setor|ramo|ind[uú]stria"),
    ("funcionarios", r"funcion[aá]rios|colaboradores|employees|tamanho"), ("nota", r"obs|nota|coment"),
]


def palpite(coluna: str) -> str:
    c = coluna.strip().lower()
    for destino, rx in _PALPITES:
        if re.search(rx, c):
            return destino
    return ""


def ler_planilha(nome: str, conteudo: bytes) -> tuple[list[str], list[list[str]]]:
    if nome.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        linhas = []
        for row in ws.iter_rows(values_only=True):
            linhas.append(["" if v is None else str(v).strip() for v in row])
            if len(linhas) > MAX_LINHAS + 1:
                break
        wb.close()
    else:
        for cod in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texto = conteudo.decode(cod)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialeto = csv.Sniffer().sniff(texto[:4000], delimiters=",;\t|")
        except csv.Error:
            dialeto = csv.excel
            dialeto.delimiter = ";" if texto[:2000].count(";") > texto[:2000].count(",") else ","
        linhas = []
        for row in csv.reader(io.StringIO(texto), dialeto):
            linhas.append([v.strip() for v in row])
            if len(linhas) > MAX_LINHAS + 1:
                break
    linhas = [r for r in linhas if any(r)]
    if not linhas:
        return [], []
    cab = [c[:80] or f"Coluna {i + 1}" for i, c in enumerate(linhas[0])]
    corpo = [(r + [""] * len(cab))[: len(cab)] for r in linhas[1: MAX_LINHAS + 1]]
    return cab, [[v[:300] for v in r] for r in corpo]


@exige_sessao("leads", "criar")
def importar(request):
    empresa = request.empresa
    erro = ""
    if request.method == "POST":
        arq = request.FILES.get("arquivo")
        if not arq:
            erro = "Escolha um arquivo .csv ou .xlsx."
        elif arq.size > MAX_ARQUIVO:
            erro = "Arquivo grande demais (máximo 8 MB)."
        elif not arq.name.lower().endswith((".csv", ".txt", ".xlsx", ".xlsm")):
            erro = "Formato não aceito. Use .csv ou .xlsx (salve a planilha do Excel ou do Google Sheets nesses formatos)."
        else:
            try:
                cab, linhas = ler_planilha(arq.name, arq.read())
            except Exception:  # noqa: BLE001 — arquivo corrompido ou protegido por senha
                cab, linhas = [], []
                erro = "Não consegui ler este arquivo. Confira se ele não está protegido por senha."
            if not erro and not linhas:
                erro = "A planilha está vazia ou só tem o cabeçalho."
            if not erro:
                imp = ImportacaoPlanilha.objects.create(
                    empresa=empresa, usuario=request.usuario, arquivo=arq.name[:200], colunas=cab, linhas=linhas,
                    mapa={str(i): palpite(c) for i, c in enumerate(cab)})
                return redirect(f"/admin/leads/importar/{imp.id}")
    return render(request, "leads/importar.html", {
        "erro": erro, "recentes": ImportacaoPlanilha.objects.filter(empresa=empresa)[:10],
        "max_linhas": MAX_LINHAS})


@exige_sessao("leads", "criar")
def importar_mapa(request, iid):
    empresa = request.empresa
    imp = ImportacaoPlanilha.objects.filter(empresa=empresa, id=iid).first()
    if imp is None:
        raise Http404
    if request.method == "POST" and imp.estado == ImportacaoPlanilha.Estado.MAPEANDO:
        f = request.POST
        mapa = {str(i): (f.get(f"col{i}") if f.get(f"col{i}") in DESTINOS else "") for i in range(len(imp.colunas))}
        if not any(v in ("organizacao", "cnpj", "nome", "email") for v in mapa.values()):
            return render(request, "leads/importar_mapa.html", _ctx_mapa(imp, mapa, erro=(
                "Indique pelo menos a coluna da empresa, do CNPJ, do nome ou do e-mail.")))
        et = _etiqueta(request, f)
        origem = txt(f, "origem", 60) or f"Planilha: {imp.arquivo}"[:60]
        ler = bool(f.get("ler_site"))
        c = {"empresas_novas": 0, "pessoas_novas": 0, "ja_existiam": 0, "vazias": 0, "avisos": 0}
        from fila.tarefas import enfileirar

        for linha in imp.linhas:
            vals = {}
            for i, destino in mapa.items():
                if destino and int(i) < len(linha) and linha[int(i)]:
                    vals[destino] = (vals.get(destino, "") + " " + linha[int(i)]).strip() if destino == "nota" \
                        else vals.get(destino) or linha[int(i)]
            if not vals:
                c["vazias"] += 1
                continue
            r = cp.registrar(empresa, cp.Dados(origem=origem, **vals), usuario=request.usuario, etiqueta=et)
            if not (r.contato or r.pessoa):
                c["vazias"] += 1
                continue
            c["empresas_novas"] += r.novo_contato
            c["pessoas_novas"] += r.nova_pessoa
            c["ja_existiam"] += not r.novo
            c["avisos"] += len(r.avisos)
            if ler and r.novo_contato and r.contato.site and not r.contato.email:
                enfileirar("leads.ler_site", empresa=empresa, chave=f"site:{r.contato.id}", contato_id=r.contato.id,
                           usuario_id=request.usuario.id)
        imp.mapa, imp.contagens, imp.estado = mapa, c, ImportacaoPlanilha.Estado.CONCLUIDA
        imp.linhas = []  # não guarda os dados depois de importar
        imp.save()
        auditar(request, usuario=request.usuario, empresa_id=empresa.id, acao="CRIAR", entidade="ImportacaoPlanilha",
                entidade_id=imp.id, descricao=f"{imp.arquivo}: {c['empresas_novas']} empresas, {c['pessoas_novas']} pessoas")
        return _ok("/admin/leads/lista", f"Planilha importada: {c['empresas_novas']} empresa(s) e {c['pessoas_novas']} "
                                         f"pessoa(s) novas; {c['ja_existiam']} já estavam no CRM.")
    return render(request, "leads/importar_mapa.html", _ctx_mapa(imp, imp.mapa))


def _ctx_mapa(imp, mapa, erro=""):
    amostra = imp.linhas[:3]
    cols = [{"i": i, "nome": c, "destino": mapa.get(str(i), ""), "exemplos": [r[i] for r in amostra if i < len(r) and r[i]]}
            for i, c in enumerate(imp.colunas)]
    return {"imp": imp, "cols": cols, "destinos": list(DESTINOS.items()), "n": len(imp.linhas), "erro": erro,
            "etiquetas": Etiqueta.objects.filter(empresa=imp.empresa).order_by("nome")}


# ------------------------------------------------------------------ formulários de captura

def base_publica(request) -> str:
    """Endereço aberto à internet (o mesmo das propostas): o painel pode estar restrito ao escritório."""
    from django.conf import settings

    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL.rstrip("/")
    dominio = getattr(request.empresa, "dominio_propostas", "") or ""
    if dominio:
        return f"{settings.PUBLIC_PROTOCOL}://{dominio}"
    return request.build_absolute_uri("/").rstrip("/")


@exige_sessao("leads")
def formularios(request):
    empresa = request.empresa
    if request.method == "POST":
        if not pode_agir(request, "leads", "configurar"):
            raise Http404
        nome = txt(request.POST, "nome", 80)
        if nome:
            fm = FormularioCaptura.objects.create(empresa=empresa, nome=nome, campos=["nome", "email", "celular", "empresa"],
                                                  obrigatorios=["nome", "email"], responsavel=request.usuario)
            return redirect(f"/admin/leads/formularios/{fm.id}")
    return render(request, "leads/formularios.html", {
        "formularios": FormularioCaptura.objects.filter(empresa=empresa).select_related("etiqueta"),
        "pode_config": pode(request.usuario, "leads", "configurar")})


@exige_sessao("leads", "configurar")
def formulario(request, fid):
    from contatos.views.telas import _usuarios_empresa

    empresa = request.empresa
    fm = FormularioCaptura.objects.filter(empresa=empresa, id=fid).first()
    if fm is None:
        raise Http404
    msg = ""
    if request.method == "POST":
        f = request.POST
        if f.get("excluir"):
            fm.delete()
            return redirect("/admin/leads/formularios")
        if f.get("novo_link"):
            fm.token = secrets.token_urlsafe(18)
            fm.save(update_fields=["token"])
            return _ok(f"/admin/leads/formularios/{fm.id}", "Link novo gerado. O antigo parou de funcionar.")
        fm.nome = txt(f, "nome", 80) or fm.nome
        fm.titulo = txt(f, "titulo", 120) or fm.titulo
        fm.texto = txt(f, "texto", 400)
        fm.botao = txt(f, "botao", 40) or "Enviar"
        fm.agradecimento = txt(f, "agradecimento", 300) or fm.agradecimento
        fm.campos = [k for k in FormularioCaptura.CAMPOS if f.get(f"campo_{k}")] or ["nome", "email"]
        fm.obrigatorios = [k for k in fm.campos if f.get(f"obrig_{k}")]
        fm.etiqueta = Etiqueta.objects.filter(empresa=empresa, id=f.get("etiqueta")).first()
        fm.responsavel = next((x for x in _usuarios_empresa(empresa) if x.id == f.get("responsavel")), None)
        cads = {c["id"] for c in consultar("marketing.cadencias", empresa)}
        fm.cadencia_id = f.get("cadencia") if f.get("cadencia") in cads else ""
        fm.pedir_consentimento = bool(f.get("pedir_consentimento"))
        fm.ativo = bool(f.get("ativo"))
        fm.save()
        msg = "Formulário salvo."
    base = base_publica(request)
    return render(request, "leads/formulario.html", {
        "fm": fm, "campos": list(FormularioCaptura.CAMPOS.items()), "link": f"{base}/f/{fm.token}",
        "api": f"{base}/api/leads/formulario/{fm.token}", "msg": msg or request.GET.get("msg", "")[:200],
        "etiquetas": Etiqueta.objects.filter(empresa=empresa).order_by("nome"), "usuarios": _usuarios_empresa(empresa),
        "cadencias": consultar("marketing.cadencias", empresa)})


# ------------------------------------------------------------------ extensão do navegador

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@exige_sessao("leads", "criar")
def extensao(request):
    empresa, u = request.empresa, request.usuario
    novo = ""
    if request.method == "POST":
        if request.POST.get("revogar"):
            TokenCaptura.objects.filter(usuario=u, empresa=empresa, id=request.POST["revogar"]).delete()
        else:
            novo = "crm_" + secrets.token_urlsafe(30)
            TokenCaptura.objects.create(empresa=empresa, usuario=u, prefixo=novo[:8], hash=hash_token(novo))
            auditar(request, usuario=u, empresa_id=empresa.id, acao="CRIAR", entidade="TokenCaptura", entidade_id=None,
                    descricao="Chave da extensão de captura")
    return render(request, "leads/extensao.html", {
        "tokens": TokenCaptura.objects.filter(usuario=u, empresa=empresa).order_by("-criado_em"), "novo": novo,
        "servidor": request.build_absolute_uri("/").rstrip("/")})


PASTA_EXTENSAO = Path(__file__).resolve().parent / "extensao"


@exige_sessao("leads", "criar")
def extensao_baixar(request):
    """Zip da extensão (Chrome/Edge), já com o endereço deste servidor preenchido."""
    servidor = request.build_absolute_uri("/").rstrip("/")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for arq in sorted(PASTA_EXTENSAO.rglob("*")):
            if arq.is_file() and arq.name != "config.js":
                z.write(arq, f"crm-captura/{arq.relative_to(PASTA_EXTENSAO).as_posix()}")
        z.writestr("crm-captura/config.js", f"window.CRM_SERVIDOR = {json.dumps(servidor)};\n")
    r = HttpResponse(buf.getvalue(), content_type="application/zip")
    r["Content-Disposition"] = 'attachment; filename="crm-captura.zip"'
    return r

