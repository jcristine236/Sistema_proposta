"""Entrada única de leads, usada por todas as fontes (planilha, formulário, Google Maps, extensão do
navegador, LinkedIn...). Evita duplicados, completa a empresa pela base do CNPJ quando há CNPJ,
registra a origem e a base legal (LGPD) e deixa uma nota na linha do tempo."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from django.db.models import Q
from django.utils import timezone

from contatos.firmografia import FUNCIONARIOS, porte_da_receita
from contatos.models import Contato, Pessoa
from contatos.servicos import registrar_atividade, so_digitos
from propostas.regras.documentos import cnpj_valido, email_valido, formatar_cnpj


@dataclass
class Dados:
    origem: str
    # empresa
    organizacao: str = ""
    cnpj: str = ""
    email_empresa: str = ""
    telefone: str = ""
    site: str = ""
    cidade: str = ""
    uf: str = ""
    segmento: str = ""
    linkedin_empresa: str = ""
    funcionarios: str = ""
    # pessoa
    nome: str = ""
    email: str = ""
    celular: str = ""
    cargo: str = ""
    linkedin: str = ""
    # outros
    nota: str = ""
    aceita_marketing: bool = False
    extras: dict = field(default_factory=dict)


@dataclass
class Resultado:
    contato: Contato | None = None
    pessoa: Pessoa | None = None
    novo_contato: bool = False
    nova_pessoa: bool = False
    avisos: list = field(default_factory=list)

    @property
    def novo(self) -> bool:
        return self.novo_contato or self.nova_pessoa


def _limpo(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def dominio(url: str) -> str:
    u = (url or "").strip().lower()
    if not u:
        return ""
    if "://" not in u:
        u = "http://" + u
    host = urlsplit(u).hostname or ""
    return host[4:] if host.startswith("www.") else host


def normalizar_linkedin(url: str) -> str:
    """https://www.linkedin.com/in/fulano/?x=1 → https://www.linkedin.com/in/fulano"""
    u = _limpo(url, 300)
    m = re.search(r"linkedin\.com/(in|company|school)/([^/?#\s]+)", u, re.I)
    return f"https://www.linkedin.com/{m.group(1).lower()}/{m.group(2)}" if m else ""


def faixa_funcionarios(texto: str) -> str:
    """'11-50 funcionários', '51 a 200', '1.001-5.000' → chave de FUNCIONARIOS."""
    t = (texto or "").replace(".", "").replace(" ", "").lower()
    if not t:
        return ""
    if t in FUNCIONARIOS:
        return t
    nums = [int(x) for x in re.findall(r"\d+", t)]
    if not nums:
        return ""
    n = nums[0]
    for chave in FUNCIONARIOS:
        a, _, b = chave.partition("-")
        lo = int(a.rstrip("+"))
        hi = int(b) if b else (lo if not a.endswith("+") else 10**9)
        if lo <= n <= hi:
            return chave
    return ""


def dados_cnpj(cnpj: str) -> dict:
    """Perfil da empresa pela base local do CNPJ (se ela foi importada)."""
    from leads.models import Cnae, EstabelecimentoRF, Municipio

    d = so_digitos(cnpj)
    e = EstabelecimentoRF.objects.filter(cnpj=d).select_related("empresa").first() if len(d) == 14 else None
    if e is None:
        return {}
    try:
        rf = e.empresa
    except Exception:  # noqa: BLE001 — importação parcial sem a linha da empresa
        rf = None
    from leads.contador import tipo

    cidade = Municipio.objects.filter(codigo=e.municipio).values_list("nome", flat=True).first() or ""
    return {
        "razao_social": (rf.razao_social if rf else "")[:200] or None,
        "nome_fantasia": e.nome_fantasia,
        "cnae": e.cnae or None,
        "segmento": (Cnae.objects.filter(codigo=e.cnae).values_list("descricao", flat=True).first() or "")[:80] or None,
        "natureza": (rf.natureza or None) if rf else None,
        "capital_social": rf.capital if rf else None,
        "porte": porte_da_receita(rf.porte, bool(rf.mei)) if rf else None,
        "abertura": e.inicio,
        "cidade": cidade.title()[:80] or None,
        "uf": e.uf or None,
        "email": e.email.lower() if e.email and tipo(e) != "contador" else None,
    }


def completar_pela_receita(c: Contato) -> bool:
    """Preenche o que falta no contato com a base do CNPJ. Devolve True se mudou algo."""
    d = dados_cnpj(c.cnpj or "")
    if not d:
        return False
    mudou = False
    for campo in ("razao_social", "cnae", "segmento", "natureza", "capital_social", "porte", "abertura", "cidade", "uf",
                  "email"):
        if d.get(campo) not in (None, "") and getattr(c, campo) in (None, ""):
            setattr(c, campo, d[campo])
            mudou = True
    if mudou:
        c.save()
    return mudou


def _achar_contato(empresa, d: Dados, cnpj_fmt: str, li_emp: str, dom: str):
    base = Contato.objects.filter(empresa=empresa, excluido_em__isnull=True)
    if cnpj_fmt:
        c = base.filter(Q(cnpj=cnpj_fmt) | Q(cnpj=so_digitos(cnpj_fmt))).first()
        if c:
            return c
    if li_emp:
        c = base.filter(linkedin__iexact=li_emp).first()
        if c:
            return c
    if dom and dom not in _PROVEDORES:
        c = base.filter(Q(site__icontains=dom) | Q(email__iendswith="@" + dom)).first()
        if c:
            return c
    if d.organizacao:
        return base.filter(organizacao__iexact=_limpo(d.organizacao, 200)).first()
    return None


_PROVEDORES = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "live.com", "icloud.com",
               "uol.com.br", "bol.com.br", "terra.com.br", "linkedin.com", "facebook.com", "instagram.com",
               "google.com", "wa.me", "linktr.ee"}


def _achar_pessoa(empresa, d: Dados, email: str, li: str, contato):
    base = Pessoa.objects.filter(empresa=empresa, excluido_em__isnull=True)
    if email:
        p = base.filter(email__iexact=email).first()
        if p:
            return p
    if li:
        p = base.filter(linkedin__iexact=li).first()
        if p:
            return p
    if d.nome and contato:
        return base.filter(nome__iexact=_limpo(d.nome, 120), organizacao=contato).first()
    return None


def registrar(empresa, d: Dados, usuario=None, etiqueta=None, situacao: str = "novo") -> Resultado:
    """Cria (ou encontra) a empresa e a pessoa do lead. Não sobrescreve o que já existe:
    só completa campos vazios."""
    r = Resultado()
    agora = timezone.now()
    base_legal = "consentimento" if d.aceita_marketing else "legitimo_interesse"

    cnpj = so_digitos(d.cnpj)
    cnpj_fmt = formatar_cnpj(cnpj) if len(cnpj) == 14 and cnpj_valido(cnpj) else ""
    if d.cnpj and not cnpj_fmt:
        r.avisos.append("CNPJ inválido ignorado.")
    email_emp = _limpo(d.email_empresa, 160).lower()
    email_emp = email_emp if email_valido(email_emp) else ""
    email = _limpo(d.email, 160).lower()
    if email and not email_valido(email):
        r.avisos.append(f"E-mail inválido ignorado: {email}.")
        email = ""
    li_emp, li = normalizar_linkedin(d.linkedin_empresa), normalizar_linkedin(d.linkedin)
    site = _limpo(d.site, 200)
    uf = _limpo(d.uf, 2).upper()
    receita = dados_cnpj(cnpj_fmt) if cnpj_fmt else {}

    if not (d.organizacao or cnpj_fmt or li_emp) and (d.nome or email):
        # Sem empresa: o lead fica no nome da própria pessoa, para aparecer na lista de leads
        d.organizacao = _limpo(d.nome, 200) or email
    tem_empresa = bool(d.organizacao or cnpj_fmt or li_emp)
    contato = _achar_contato(empresa, d, cnpj_fmt, li_emp, dominio(site)) if tem_empresa else None
    if contato is None and tem_empresa:
        nome_emp = _limpo(d.organizacao, 200) or (receita.get("nome_fantasia") or receita.get("razao_social") or
                                                  cnpj_fmt).title()
        contato = Contato.objects.create(
            empresa=empresa, organizacao=nome_emp[:200], cnpj=cnpj_fmt or None,
            razao_social=receita.get("razao_social"), email=email_emp or receita.get("email") or None,
            telefone=_limpo(d.telefone, 20) or None, site=site or None,
            segmento=_limpo(d.segmento, 80) or receita.get("segmento"), cnae=receita.get("cnae"),
            natureza=receita.get("natureza"), capital_social=receita.get("capital_social"),
            porte=receita.get("porte"), abertura=receita.get("abertura"),
            funcionarios=faixa_funcionarios(d.funcionarios) or None, linkedin=li_emp or None,
            cidade=_limpo(d.cidade, 80) or receita.get("cidade"), uf=(uf if len(uf) == 2 else None) or receita.get("uf"),
            origem=_limpo(d.origem, 60), base_legal=base_legal, aceita_marketing=False, situacao_lead=situacao or None, situacao_em=agora,
            dono=usuario)
        r.novo_contato = True
    elif contato is not None:
        mudou = False
        for campo, valor in (("site", site), ("linkedin", li_emp), ("telefone", _limpo(d.telefone, 20)),
                             ("email", email_emp), ("funcionarios", faixa_funcionarios(d.funcionarios)),
                             ("cnpj", cnpj_fmt), ("cidade", _limpo(d.cidade, 80))):
            if valor and not getattr(contato, campo):
                setattr(contato, campo, valor)
                mudou = True
        if mudou:
            contato.save()
    r.contato = contato

    if d.nome or email or li:
        pessoa = _achar_pessoa(empresa, d, email, li, contato)
        if pessoa is None:
            pessoa = Pessoa.objects.create(
                empresa=empresa, organizacao=contato, nome=(_limpo(d.nome, 120) or email.split("@")[0] or "Sem nome"),
                email=email or None, celular=_limpo(d.celular, 20) or None, cargo=_limpo(d.cargo, 80) or None,
                linkedin=li or None, origem=_limpo(d.origem, 60), base_legal=base_legal,
                aceita_marketing=d.aceita_marketing, consentimento_em=agora if d.aceita_marketing else None, dono=usuario)
            r.nova_pessoa = True
        else:
            mudou = False
            for campo, valor in (("email", email), ("celular", _limpo(d.celular, 20)), ("cargo", _limpo(d.cargo, 80)),
                                 ("linkedin", li)):
                if valor and not getattr(pessoa, campo):
                    setattr(pessoa, campo, valor)
                    mudou = True
            if contato and not pessoa.organizacao_id:
                pessoa.organizacao = contato
                mudou = True
            if d.aceita_marketing and not pessoa.aceita_marketing:
                pessoa.aceita_marketing, pessoa.consentimento_em, pessoa.base_legal = True, agora, "consentimento"
                mudou = True
            if mudou:
                pessoa.save()
        r.pessoa = pessoa
        if contato and not contato.responsavel and r.novo_contato:
            contato.responsavel = pessoa.nome[:120]
            contato.save(update_fields=["responsavel"])

    if etiqueta is not None:
        if r.contato:
            r.contato.etiquetas.add(etiqueta)
        if r.pessoa:
            r.pessoa.etiquetas.add(etiqueta)
    if r.contato or r.pessoa:
        titulo = (f"Novo lead: {d.origem}" if r.novo else f"Lead capturado de novo: {d.origem}")[:200]
        texto = " ".join(x for x in (_limpo(d.nota, 900), " ".join(r.avisos)) if x)
        registrar_atividade(empresa, titulo=titulo, texto=texto, tipo="contato", modulo="leads",
                            contato_id=r.contato.id if r.contato else None,
                            pessoa_id=r.pessoa.id if r.pessoa else None, autor=usuario)
    return r
