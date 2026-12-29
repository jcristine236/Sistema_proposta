"""Telas de Contatos: lista (empresas, pessoas, lixeira), perfil com linha do tempo e anexos."""

import json
import re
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
MAX_ANEXO = servicos.MAX_ANEXO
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


def _usuarios_empresa(empresa):
    from nucleo.models import Usuario

    return list(Usuario.objects.filter(Q(membros__empresa=empresa) | Q(todas_empresas=True), ativo=True)
                .distinct().order_by("nome").only("id", "nome"))


def _tela_lista(request, aba=None, valores=None, **msg):
    empresa = request.empresa
    aba = aba or request.GET.get("aba") or "empresas"
    if aba not in ABAS:
        aba = "empresas"
    from contatos import filtros as fl
    from contatos import firmografia as fg
    from contatos.models import Segmento

    segmentos = list(Segmento.objects.filter(empresa=empresa))
    seg = next((x for x in segmentos if x.id == request.GET.get("segmento")), None)
    filtros = fl.ler(seg.filtros) if seg else fl.ler(request.GET)
    busca = filtros.get("q", "")
    etiqueta = (filtros.get("etiqueta") or [""])[0]
    etiquetas = list(Etiqueta.objects.filter(empresa=empresa))
    u = request.usuario
    avancados = {k: v for k, v in filtros.items() if k not in ("q", "etiqueta")}
    ctx = {"aba": aba, "abas": ABAS, "busca": busca, "etiqueta": etiqueta, "etiquetas": etiquetas,
           "pode_criar": pode(u, PERM, "criar"), "pode_excluir": pode(u, PERM, "excluir"),
           "pode_configurar": pode(u, "empresa", "editar"), "v": valores or {}, **msg,
           "f": filtros, "avancados": bool(avancados), "hidden_aba": [("aba", aba)], "pode_segmento": True, "segmentos": segmentos, "seg": seg,
           "resumo_filtro": fl.resumo(filtros, etiquetas), "url_filtro": fl.para_url(filtros),
           "portes": list(fg.PORTES.items()), "naturezas": list(fg.NATUREZA_GRUPOS.items()),
           "faixas": list(fg.FUNCIONARIOS.items()), "situacoes_lead": list(fg.SITUACOES_LEAD.items()),
           "ufs": fg.UFS,
           "donos": _usuarios_empresa(empresa),
           "origens": sorted({o for o in Contato.objects.filter(empresa=empresa).exclude(origem__isnull=True)
                             .exclude(origem="").values_list("origem", flat=True).distinct()[:60]})}

    if aba == "empresas":
        qs = fl.empresas(empresa, filtros)
        ctx["total"] = qs.count()
        ctx["empresas"] = (Contato.objects.filter(id__in=qs.values("id"))
                           .annotate(n_propostas=Count("propostas", distinct=True), n_pessoas=Count("pessoas", distinct=True))
                           .prefetch_related("etiquetas").select_related("dono").order_by("organizacao")[:500])
    elif aba == "pessoas":
        qs = fl.pessoas(empresa, filtros)
        ctx["total"] = qs.count()
        ctx["pessoas"] = (Pessoa.objects.filter(id__in=qs.values("id")).select_related("organizacao", "dono")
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


def _voltar_seguro(url: str, padrao: str = "/admin/contatos") -> str:
    return url if url.startswith("/admin/") and "//" not in url and "\\" not in url else padrao


@require_POST
@exige_sessao(PERM)
def segmentos(request):
    """Salva ou exclui um segmento (filtro salvo) de contatos."""
    from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

    from django.http import QueryDict

    from contatos import filtros as fl
    from contatos.models import Segmento

    f, empresa = request.POST, request.empresa
    voltar = _voltar_seguro(f.get("voltar") or "")
    partes = urlsplit(voltar)
    params = {k: v for k, v in parse_qs(partes.query).items() if k in ("aba",)}
    if f.get("excluir"):
        Segmento.objects.filter(empresa=empresa, id=f["excluir"]).delete()
        return redirect(urlunsplit(("", "", partes.path, urlencode(params, doseq=True), "")))
    filtros = fl.ler(QueryDict(f.get("filtros") or ""))
    nome = txt(f, "nome", 80)
    if not nome or not filtros:
        return redirect(voltar)
    seg, _ = Segmento.objects.update_or_create(empresa=empresa, nome=nome,
                                               defaults={"filtros": filtros, "criado_por": request.usuario})
    auditar(request, usuario=request.usuario, empresa_id=empresa.id, acao="CRIAR", entidade="Segmento",
            entidade_id=seg.id, descricao=nome)
    params["segmento"] = [seg.id]
    return redirect(urlunsplit(("", "", partes.path, urlencode(params, doseq=True), "")))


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
    problema = _firmografia(f, dados)
    if problema:
        return None, problema
    if "cep" in f:
        dados["cep"] = f"{cep[:5]}-{cep[5:]}" if cep else None
    return dados, None


def _firmografia(f, dados) -> str | None:
    """Campos de segmentação (só os que vieram no formulário)."""
    from contatos import firmografia as fg

    if "linkedin" in f:
        dados["linkedin"] = txt(f, "linkedin", 200) or None
    if "cnae" in f:
        cnae = servicos.so_digitos(txt(f, "cnae", 12))
        dados["cnae"] = cnae[:7] or None
    if "natureza" in f:
        nat = servicos.so_digitos(txt(f, "natureza", 6))
        dados["natureza"] = nat[:4] or None
    if "porte" in f:
        dados["porte"] = f.get("porte") if f.get("porte") in fg.PORTES else None
    if "funcionarios" in f:
        dados["funcionarios"] = f.get("funcionarios") if f.get("funcionarios") in fg.FUNCIONARIOS else None
    if "situacao_lead" in f:
        dados["situacao_lead"] = f.get("situacao_lead") if f.get("situacao_lead") in fg.SITUACOES_LEAD else None
    if "capital_social" in f:
        bruto = txt(f, "capital_social", 24)
        if bruto:
            from contatos.filtros import _decimal

            valor = _decimal(bruto)
            if valor is None or valor < 0:
                return "Capital social inválido."
            dados["capital_social"] = valor
        else:
            dados["capital_social"] = None
    if "abertura" in f:
        bruto = txt(f, "abertura", 10)
        try:
            dados["abertura"] = date.fromisoformat(bruto) if bruto else None
        except ValueError:
            return "Data de abertura inválida."
    return None


def _criar_empresa(request):
    f = request.POST
    digitado = {k: txt(f, k, 300) for k in ("organizacao", "cnpj", "responsavel", "email", "celular", "razaoSocial",
                                            "segmento", "telefone", "site", "cep", "endereco", "numero", "complemento",
                                            "bairro", "cidade", "uf", "cnae", "natureza", "porte", "capital_social",
                                            "abertura")}
    digitado["socios"] = (f.get("socios") or "")[:3000]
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
    if f.get("com_socios") == "1":
        for linha in (f.get("socios") or "").splitlines()[:15]:
            nome, _, cargo = linha.partition("|")
            nome = nome.strip()[:120]
            if nome and not Pessoa.objects.filter(empresa=request.empresa, organizacao=c, nome__iexact=nome).exists():
                Pessoa.objects.create(empresa=request.empresa, organizacao=c, nome=nome, cargo=cargo.strip()[:80] or None,
                                      dono=request.usuario, origem="Sócio (Receita)")
    return redirect(_url(c))


def _criar_pessoa(request):
    f = request.POST
    digitado = {k: txt(f, k, 300) for k in ("nome", "email", "celular", "cargo", "organizacao_id", "cep", "endereco",
                                            "numero", "complemento", "bairro", "cidade", "uf")}
    if not pode_agir(request, PERM, "criar"):
        return _tela_lista(request, "pessoas", digitado, erro=SEM_PERMISSAO)
    nome = txt(f, "nome", 120)
    if not nome:
        return _tela_lista(request, "pessoas", digitado, erro="Informe o nome da pessoa.")
    email = txt(f, "email", 160)
    if email and not email_valido(email):
        return _tela_lista(request, "pessoas", digitado, erro="E-mail inválido.")
    celular = txt(f, "celular", 20)
    endereco, problema = _endereco(f)
    if problema:
        return _tela_lista(request, "pessoas", digitado, erro=problema)
    if f.get("mesmo_assim") != "1":
        existe = _pessoa_igual(request.empresa, email, celular)
        if existe:
            return _tela_lista(request, "pessoas", digitado, duplicado=existe,
                               erro=f"Já existe uma pessoa com este e-mail ou celular: {existe.nome}.")
    org_id = txt(f, "organizacao_id", 40)
    org = Contato.objects.filter(id=org_id, empresa=request.empresa).first() if org_id else None
    p = Pessoa.objects.create(empresa=request.empresa, nome=nome, email=email or None, celular=celular or None,
                              cargo=txt(f, "cargo", 80) or None, organizacao=org, dono=request.usuario, **endereco)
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
    from contatos import firmografia as fg
    from nucleo.eventos import consultar

    ids = {"pessoa_id": r.id} if pessoa else {"contato_id": r.id}
    ctx["conversas_on"] = pode(u, "conversas", "ver") and consultar("conversas.ligado", empresa, padrao=False)
    ctx["historico"] = consultar("conversas.historico", empresa, padrao=[], usuario=u, **ids) \
        if ctx["conversas_on"] else []
    ctx["canais"] = consultar("conversas.canais", empresa, padrao=[], **ids) \
        if pode(u, "conversas", "responder") else []
    ctx["filtro_hist"] = "&".join(f"{k.split('_')[0]}={v}" for k, v in ids.items())
    ctx.update(naturezas=list(fg.NATUREZAS.items()), portes=list(fg.PORTES.items()),
               faixas=list(fg.FUNCIONARIOS.items()), situacoes_lead=list(fg.SITUACOES_LEAD.items()),
               natureza_conhecida=getattr(r, "natureza", None) in fg.NATUREZAS)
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
            if "situacao_lead" in dados and dados["situacao_lead"] != r.situacao_lead:
                r.situacao_em = timezone.now()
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


def _endereco(f) -> tuple[dict, str | None]:
    """Endereço opcional (só os campos que vieram no formulário)."""
    dados = {}
    uf = txt(f, "uf", 2).upper()
    if uf and not _UF.match(uf):
        return {}, "UF inválida."
    cep = servicos.so_digitos(txt(f, "cep", 9))
    if cep and len(cep) != 8:
        return {}, "CEP inválido."
    for campo, maximo in (("endereco", 200), ("numero", 20), ("complemento", 80), ("bairro", 80), ("cidade", 80)):
        if campo in f:
            dados[campo] = txt(f, campo, maximo) or None
    if "uf" in f:
        dados["uf"] = uf or None
    if "cep" in f:
        dados["cep"] = f"{cep[:5]}-{cep[5:]}" if cep else None
    return dados, None


def _aplicar_pessoa(request, p, f) -> str | None:
    nome = txt(f, "nome", 120)
    if not nome:
        return "Informe o nome da pessoa."
    endereco, problema = _endereco(f)
    if problema:
        return problema
    for k, v in endereco.items():
        setattr(p, k, v)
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
    if "linkedin" in f:
        p.linkedin = txt(f, "linkedin", 200) or None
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
    alvo = {"pessoa": r} if isinstance(r, Pessoa) else {"contato": r}
    nome = servicos.salvar_anexo(request.empresa, arq, request.usuario, **alvo).nome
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
