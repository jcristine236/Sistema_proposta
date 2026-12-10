"""Telas de Contatos: lista (empresas, pessoas, lixeira), perfil com linha do tempo e anexos."""

import json
import re
import secrets
from datetime import date

from django.conf import settings
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from contatos import campos as cp
from contatos import servicos
from contatos.models import Anexo, Atividade, Contato, Entidade, Etiqueta, Pessoa
from nucleo.auditoria import auditar
from nucleo.auth import SEM_PERMISSAO, exige_sessao, pode_agir
from nucleo.limite import permitir
from nucleo.models import Usuario
from nucleo.permissoes import pode
from painel.views.cadastros import com_query, txt
from propostas.regras.documentos import cnpj_valido, email_valido, formatar_cnpj

PERM = "clientes"
MAX_ANEXO = 15 * 1024 * 1024
BASES_LEGAIS = [
    ("", "Não informada"),
    ("consentimento", "Consentimento"),
    ("contrato", "Execução de contrato"),
    ("legitimo_interesse", "Legítimo interesse"),
    ("obrigacao_legal", "Obrigação legal"),
]
_UF = re.compile(r"^[A-Z]{2}$")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


# ---- Utilidades -------------------------------------------------------------------

def _usuarios_da_empresa(empresa):
    return Usuario.objects.filter(Q(membros__empresa=empresa) | Q(todas_empresas=True), ativo=True,
                                  super_admin=False).distinct().order_by("nome")


def _registro(request, tipo: str, rid: str, lixeira: bool = False):
    model = Pessoa if tipo == "pessoas" else Contato if tipo == "empresas" else None
    if model is None or not _ID.match(rid or ""):
        raise Http404
    q = model.objects.filter(id=rid, empresa=request.empresa)
    if not lixeira:
        q = q.filter(excluido_em__isnull=True)
    r = q.first()
    if r is None:
        raise Http404
    return r


def _url(r) -> str:
    return f"/admin/contatos/{'pessoas' if isinstance(r, Pessoa) else 'empresas'}/{r.id}"


def _nome(r) -> str:
    return r.nome if isinstance(r, Pessoa) else r.organizacao


def _ler_etiquetas(request) -> list:
    ids = [i for i in request.POST.getlist("etiquetas") if _ID.match(i)]
    return list(Etiqueta.objects.filter(empresa=request.empresa, id__in=ids))


def _ler_lgpd(f, registro) -> None:
    base = txt(f, "base_legal", 30)
    registro.base_legal = base if base in dict(BASES_LEGAIS) and base else None
    aceita = f.get("aceita_marketing") == "1"
    if aceita and not registro.aceita_marketing:
        registro.consentimento_em = timezone.now()
    registro.aceita_marketing = aceita


def _ler_dono(request, f):
    uid = txt(f, "dono", 40)
    if not uid:
        return None
    return _usuarios_da_empresa(request.empresa).filter(id=uid).first()


# ---- Lista ------------------------------------------------------------------------

ABAS = {"empresas": "Empresas", "pessoas": "Pessoas", "lixeira": "Lixeira"}


def _tela_lista(request, aba=None, valores=None, **msg):
    empresa = request.empresa
    aba = aba or request.GET.get("aba") or "empresas"
    if aba not in ABAS:
        aba = "empresas"
    busca = (request.GET.get("q") or "").strip()[:80]
    etiqueta = request.GET.get("etiqueta") or ""
    etiquetas = list(Etiqueta.objects.filter(empresa=empresa))
    u = request.usuario
    ctx = {"aba": aba, "abas": ABAS, "busca": busca, "etiqueta": etiqueta, "etiquetas": etiquetas,
           "pode_criar": pode(u, PERM, "criar"), "pode_excluir": pode(u, PERM, "excluir"),
           "pode_configurar": pode(u, "empresa", "editar"), "v": valores or {}, **msg}

    if aba == "empresas":
        q = Q(empresa=empresa, excluido_em__isnull=True)
        if busca:
            digitos = servicos.so_digitos(busca)
            q &= (Q(organizacao__icontains=busca) | Q(razao_social__icontains=busca) | Q(responsavel__icontains=busca)
                  | Q(cnpj__contains=busca) | Q(email__icontains=busca) | Q(cidade__icontains=busca))
            if len(digitos) >= 4:
                q |= Q(empresa=empresa, excluido_em__isnull=True, cnpj__contains=digitos[-4:])
        if etiqueta:
            q &= Q(etiquetas__id=etiqueta)
        ctx["empresas"] = (Contato.objects.filter(q).distinct()
                           .annotate(n_propostas=Count("propostas", distinct=True), n_pessoas=Count("pessoas", distinct=True))
                           .prefetch_related("etiquetas").select_related("dono").order_by("organizacao")[:500])
    elif aba == "pessoas":
        q = Q(empresa=empresa, excluido_em__isnull=True)
        if busca:
            q &= (Q(nome__icontains=busca) | Q(email__icontains=busca) | Q(celular__contains=busca)
                  | Q(organizacao__organizacao__icontains=busca) | Q(cargo__icontains=busca))
        if etiqueta:
            q &= Q(etiquetas__id=etiqueta)
        ctx["pessoas"] = (Pessoa.objects.filter(q).distinct().select_related("organizacao", "dono")
                          .prefetch_related("etiquetas").order_by("nome")[:500])
        ctx["organizacoes"] = Contato.objects.filter(empresa=empresa, excluido_em__isnull=True).order_by("organizacao")
    else:
        ctx["lixeira"] = sorted(
            [{"tipo": "empresas", "r": c, "nome": c.organizacao} for c in
             Contato.objects.filter(empresa=empresa, excluido_em__isnull=False)]
            + [{"tipo": "pessoas", "r": p, "nome": p.nome} for p in
               Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=False)],
            key=lambda x: x["r"].excluido_em, reverse=True)
        ctx["dias_lixeira"] = servicos.DIAS_LIXEIRA
    return render(request, "contatos/lista.html", ctx)


@exige_sessao(PERM)
def lista(request):
    if request.method != "POST":
        return _tela_lista(request)
    f = request.POST
    tipo = txt(f, "tipo", 20)
    if tipo == "pessoa":
        return _criar_pessoa(request)
    return _criar_empresa(request)


def _validar_empresa(f) -> tuple[dict | None, str | None]:
    if not txt(f, "organizacao"):
        return None, "Informe o nome da empresa."
    email = txt(f, "email", 160)
    if email and not email_valido(email):
        return None, "E-mail inválido."
    cnpj = txt(f, "cnpj", 20)
    if cnpj and not cnpj_valido(cnpj):
        return None, "CNPJ inválido."
    uf = txt(f, "uf", 2).upper()
    if uf and not _UF.match(uf):
        return None, "UF inválida."
    cep = servicos.so_digitos(txt(f, "cep", 9))
    if cep and len(cep) != 8:
        return None, "CEP inválido."
    dados = {
        "organizacao": txt(f, "organizacao", 160),
        "razao_social": txt(f, "razaoSocial", 200) or None,
        "cnpj": formatar_cnpj(cnpj) if cnpj else None,
        "responsavel": txt(f, "responsavel", 120) or None,
        "email": email or None,
        "celular": txt(f, "celular", 20) or None,
    }
    for campo, maximo in (("telefone", 20), ("site", 200), ("segmento", 80), ("endereco", 200), ("numero", 20),
                          ("complemento", 80), ("bairro", 80), ("cidade", 80), ("origem", 60)):
        if campo in f:
            dados[campo] = txt(f, campo, maximo) or None
    if "uf" in f:
        dados["uf"] = uf or None
    if "cep" in f:
        dados["cep"] = f"{cep[:5]}-{cep[5:]}" if cep else None
    return dados, None


def _criar_empresa(request):
    f = request.POST
    digitado = {k: txt(f, k, 300) for k in ("organizacao", "cnpj", "responsavel", "email", "celular")}
    if not pode_agir(request, PERM, "criar"):
        return _tela_lista(request, "empresas", digitado, erro=SEM_PERMISSAO)
    dados, problema = _validar_empresa(f)
    if problema:
        return _tela_lista(request, "empresas", digitado, erro=problema)
    if dados["cnpj"] and f.get("mesmo_assim") != "1":
        existe = Contato.objects.filter(empresa=request.empresa, cnpj=dados["cnpj"], excluido_em__isnull=True).first()
        if existe:
            return _tela_lista(request, "empresas", digitado, duplicado=existe,
                               erro=f"Já existe uma empresa com este CNPJ: {existe.organizacao}.")
    c = Contato.objects.create(empresa=request.empresa, dono=request.usuario, **dados)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="CRIAR", entidade="Contato",
            entidade_id=c.id, descricao=c.organizacao)
    return redirect(_url(c))


def _criar_pessoa(request):
    f = request.POST
    digitado = {k: txt(f, k, 300) for k in ("nome", "email", "celular", "cargo", "organizacao_id")}
    if not pode_agir(request, PERM, "criar"):
        return _tela_lista(request, "pessoas", digitado, erro=SEM_PERMISSAO)
    nome = txt(f, "nome", 120)
    if not nome:
        return _tela_lista(request, "pessoas", digitado, erro="Informe o nome da pessoa.")
    email = txt(f, "email", 160)
    if email and not email_valido(email):
        return _tela_lista(request, "pessoas", digitado, erro="E-mail inválido.")
    celular = txt(f, "celular", 20)
    if f.get("mesmo_assim") != "1":
        existe = _pessoa_igual(request.empresa, email, celular)
        if existe:
            return _tela_lista(request, "pessoas", digitado, duplicado=existe,
                               erro=f"Já existe uma pessoa com este e-mail ou celular: {existe.nome}.")
    org_id = txt(f, "organizacao_id", 40)
    org = Contato.objects.filter(id=org_id, empresa=request.empresa).first() if org_id else None
    p = Pessoa.objects.create(empresa=request.empresa, nome=nome, email=email or None, celular=celular or None,
                              cargo=txt(f, "cargo", 80) or None, organizacao=org, dono=request.usuario)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="CRIAR", entidade="Pessoa",
            entidade_id=p.id, descricao=p.nome)
    return redirect(f.get("voltar") if f.get("voltar", "").startswith("/admin/contatos/") else _url(p))


def _pessoa_igual(empresa, email, celular, exceto=None):
    q = Q()
    if email:
        q |= Q(email__iexact=email)
    tel = servicos.chave_telefone(celular)
    if tel:
        q |= Q(cel_digitos__endswith=tel[-8:])
    if not q:
        return None
    candidatos = (Pessoa.objects.annotate(cel_digitos=servicos.celular_digitos())
                  .filter(q, empresa=empresa, excluido_em__isnull=True))
    if exceto:
        candidatos = candidatos.exclude(id=exceto)
    for p in candidatos:
        if (email and (p.email or "").lower() == email.lower()) or (tel and servicos.chave_telefone(p.celular) == tel):
            return p
    return None


# ---- Perfil -----------------------------------------------------------------------

def _tela_perfil(request, r, valores=None, **msg):
    empresa = request.empresa
    pessoa = isinstance(r, Pessoa)
    defs = cp.definicoes(empresa, Entidade.PESSOA if pessoa else Entidade.ORGANIZACAO)
    campos_valores = valores.get("campos") if valores else r.campos
    u = request.usuario
    filtro_tl = Q(pessoa=r) if pessoa else Q(contato=r)
    ctx = {
        "r": r, "pessoa": pessoa, "nome": _nome(r), "url": _url(r), "v": valores or {},
        "campos_extras": cp.para_exibir(defs, campos_valores),
        "etiquetas": Etiqueta.objects.filter(empresa=empresa),
        "marcadas": {e.id for e in r.etiquetas.all()},
        "usuarios": _usuarios_da_empresa(empresa),
        "bases_legais": BASES_LEGAIS,
        "atividades": Atividade.objects.filter(filtro_tl).select_related("autor", "pessoa")[:200],
        "anexos": r.anexos.select_related("autor"),
        "pode_editar": pode(u, PERM, "editar"),
        "pode_excluir": pode(u, PERM, "excluir"),
        "pode_criar": pode(u, PERM, "criar"),
        **msg,
    }
    if pessoa:
        ctx["organizacoes"] = Contato.objects.filter(empresa=empresa, excluido_em__isnull=True).order_by("organizacao")
    else:
        ctx["pessoas"] = r.pessoas.filter(excluido_em__isnull=True)
        ctx["propostas"] = r.propostas.order_by("-criado_em").only("id", "codigo", "titulo", "status", "criado_em")[:50] \
            if pode(u, "propostas", "ver") else []
    return render(request, "contatos/perfil.html", ctx)


@exige_sessao(PERM)
def perfil(request, tipo, rid):
    r = _registro(request, tipo, rid)
    if request.method != "POST":
        return _tela_perfil(request, r)
    if not pode_agir(request, PERM, "editar"):
        return _tela_perfil(request, r, erro=SEM_PERMISSAO)
    f = request.POST
    pessoa = isinstance(r, Pessoa)
    defs = cp.definicoes(request.empresa, Entidade.PESSOA if pessoa else Entidade.ORGANIZACAO)
    valores_campos, problema = cp.validar(defs, f, r.campos)
    digitado = {"campos": valores_campos}
    if problema:
        return _tela_perfil(request, r, digitado, erro=problema)
    if pessoa:
        problema = _aplicar_pessoa(request, r, f)
    else:
        dados, problema = _validar_empresa(f)
        if not problema:
            for k, v in dados.items():
                setattr(r, k, v)
    if problema:
        return _tela_perfil(request, r, digitado, erro=problema)
    r.campos = valores_campos
    r.origem = txt(f, "origem", 60) or None
    r.dono = _ler_dono(request, f)
    _ler_lgpd(f, r)
    r.save()
    r.etiquetas.set(_ler_etiquetas(request))
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EDITAR",
            entidade="Pessoa" if pessoa else "Contato", entidade_id=r.id, descricao=_nome(r))
    return _tela_perfil(request, r, ok="Dados salvos.")


def _aplicar_pessoa(request, p, f) -> str | None:
    nome = txt(f, "nome", 120)
    if not nome:
        return "Informe o nome da pessoa."
    email = txt(f, "email", 160)
    if email and not email_valido(email):
        return "E-mail inválido."
    aniversario = txt(f, "aniversario", 10)
    if aniversario:
        try:
            aniversario = date.fromisoformat(aniversario)
        except ValueError:
            return "Data de aniversário inválida."
    org_id = txt(f, "organizacao_id", 40)
    p.nome = nome
    p.email = email or None
    p.celular = txt(f, "celular", 20) or None
    p.telefone = txt(f, "telefone", 20) or None
    p.cargo = txt(f, "cargo", 80) or None
    p.aniversario = aniversario or None
    p.organizacao = Contato.objects.filter(id=org_id, empresa=request.empresa).first() if org_id else None
    return None


@require_POST
@exige_sessao(PERM)
def nota(request, tipo, rid):
    r = _registro(request, tipo, rid)
    texto = (request.POST.get("texto") or "").strip()[:5000]
    if texto and pode_agir(request, PERM, "ver"):
        alvo = {"pessoa_id": r.id} if isinstance(r, Pessoa) else {"contato_id": r.id}
        servicos.registrar_atividade(request.empresa, titulo="Nota", texto=texto, autor=request.usuario, **alvo)
    return redirect(_url(r) + "#linha-do-tempo")


@require_POST
@exige_sessao(PERM)
def excluir_nota(request, aid):
    a = Atividade.objects.filter(id=aid, empresa=request.empresa, tipo="nota").first()
    if a is None:
        raise Http404
    destino = _url(a.pessoa or a.contato)
    if a.autor_id == request.usuario.id or pode_agir(request, PERM, "excluir"):
        a.delete()
    return redirect(destino + "#linha-do-tempo")


# ---- Anexos -----------------------------------------------------------------------

def _pasta_anexos():
    pasta = settings.UPLOAD_DIR / "anexos"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


@require_POST
@exige_sessao(PERM)
def anexar(request, tipo, rid):
    r = _registro(request, tipo, rid)
    if not pode_agir(request, PERM, "editar"):
        return _tela_perfil(request, r, erro=SEM_PERMISSAO)
    if not permitir(f"anexo:{request.usuario.id}", 60, 60 * 60):
        return _tela_perfil(request, r, erro="Muitos envios. Tente mais tarde.")
    arq = request.FILES.get("arquivo")
    if arq is None:
        return _tela_perfil(request, r, erro="Escolha um arquivo.")
    if arq.size > MAX_ANEXO:
        return _tela_perfil(request, r, erro="Arquivo maior que 15 MB.")
    nome_arquivo = secrets.token_hex(16)
    with open(_pasta_anexos() / nome_arquivo, "xb") as saida:
        for pedaco in arq.chunks():
            saida.write(pedaco)
    alvo = {"pessoa": r} if isinstance(r, Pessoa) else {"contato": r}
    nome = re.sub(r"[\x00-\x1f/\\]", "_", arq.name or "arquivo")[:200]
    Anexo.objects.create(empresa=request.empresa, arquivo=nome_arquivo, nome=nome,
                         mime=(arq.content_type or "application/octet-stream")[:100], tamanho=arq.size,
                         autor=request.usuario, **alvo)
    servicos.registrar_atividade(request.empresa, titulo=f"Anexo: {nome}", tipo="anexo", autor=request.usuario,
                                 **({"pessoa_id": r.id} if isinstance(r, Pessoa) else {"contato_id": r.id}))
    return redirect(_url(r) + "#anexos")


@exige_sessao(PERM)
def baixar_anexo(request, aid):
    a = Anexo.objects.filter(id=aid, empresa=request.empresa).first() if _ID.match(aid) else None
    caminho = settings.UPLOAD_DIR / "anexos" / a.arquivo if a else None
    if a is None or not caminho.is_file():
        raise Http404
    resp = FileResponse(open(caminho, "rb"), as_attachment=True, filename=a.nome,
                        content_type="application/octet-stream")
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "default-src 'none'; sandbox"
    resp["Cache-Control"] = "private, no-store"
    return resp


@require_POST
@exige_sessao(PERM, "editar")
def excluir_anexo(request, aid):
    a = Anexo.objects.filter(id=aid, empresa=request.empresa).first() if _ID.match(aid) else None
    if a is None:
        raise Http404
    destino = _url(a.pessoa or a.contato) if (a.pessoa_id or a.contato_id) else "/admin/contatos"
    (settings.UPLOAD_DIR / "anexos" / a.arquivo).unlink(missing_ok=True)
    a.delete()
    return redirect(destino + "#anexos")


# ---- Lixeira e LGPD ---------------------------------------------------------------

@require_POST
@exige_sessao(PERM, "excluir")
def excluir(request, tipo, rid):
    r = _registro(request, tipo, rid)
    servicos.mover_para_lixeira(r)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXCLUIR",
            entidade="Pessoa" if isinstance(r, Pessoa) else "Contato", entidade_id=r.id, descricao=_nome(r))
    return redirect(com_query("/admin/contatos", request) if request.GET else
                    f"/admin/contatos?aba={'pessoas' if isinstance(r, Pessoa) else 'empresas'}")


@require_POST
@exige_sessao(PERM, "excluir")
def restaurar(request, tipo, rid):
    r = _registro(request, tipo, rid, lixeira=True)
    servicos.restaurar(r)
    return redirect(_url(r))


@require_POST
@exige_sessao(PERM, "excluir")
def apagar(request, tipo, rid):
    """Exclusão definitiva (pedido do titular, LGPD). Só a partir da lixeira."""
    r = _registro(request, tipo, rid, lixeira=True)
    if r.excluido_em is None:
        return redirect(_url(r))
    for a in r.anexos.all():
        (settings.UPLOAD_DIR / "anexos" / a.arquivo).unlink(missing_ok=True)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXCLUIR_DEFINITIVO",
            entidade="Pessoa" if isinstance(r, Pessoa) else "Contato", entidade_id=r.id)
    r.delete()
    return redirect("/admin/contatos?aba=lixeira")


@exige_sessao(PERM, "editar")
def exportar(request, tipo, rid):
    r = _registro(request, tipo, rid, lixeira=True)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="EXPORTAR",
            entidade="Pessoa" if isinstance(r, Pessoa) else "Contato", entidade_id=r.id)
    resp = HttpResponse(json.dumps(servicos.exportar(r), ensure_ascii=False, indent=2),
                        content_type="application/json; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="dados-{r.id}.json"'
    return resp


# ---- Duplicados -------------------------------------------------------------------

@exige_sessao(PERM, "editar")
def duplicados(request):
    return render(request, "contatos/duplicados.html", {"grupos": servicos.duplicados(request.empresa)})


@require_POST
@exige_sessao(PERM, "excluir")
def mesclar(request):
    f = request.POST
    model = Pessoa if f.get("tipo") == "pessoas" else Contato
    ids = [i for i in f.getlist("ids") if _ID.match(i)]
    principal_id = txt(f, "principal", 40)
    registros = list(model.objects.filter(empresa=request.empresa, id__in=ids, excluido_em__isnull=True))
    principal = next((x for x in registros if x.id == principal_id), None)
    outros = [x for x in registros if x.id != principal_id]
    if principal is None or not outros:
        return redirect("/admin/contatos/duplicados")
    servicos.mesclar(principal, outros)
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao="MESCLAR",
            entidade=model.__name__, entidade_id=principal.id, descricao=", ".join(o.id for o in outros))
    return redirect(_url(principal))
