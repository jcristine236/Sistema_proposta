"""Consulta à base do CNPJ e conversão de resultados em contatos."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.utils import timezone

from contatos.models import Contato, Etiqueta, Pessoa
from contatos.servicos import registrar_atividade, so_digitos
from leads.models import Cnae, EstabelecimentoRF, Municipio, Porte, Qualificacao, SocioRF

UFS = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
POR_PAGINA = 50
LIMITE_CONTAGEM = 10_000
MAX_ADICIONAR = 200
ORDENS = {"recentes": ("-inicio", "cnpj"), "antigas": ("inicio", "cnpj"), "nome": ("empresa__razao_social", "cnpj")}


@dataclass
class Busca:
    uf: str = ""
    cidade: str = ""
    cnae: str = ""
    secundario: bool = False
    porte: str = ""
    sem_mei: bool = False
    so_matriz: bool = False
    aberta_de: date | None = None
    aberta_ate: date | None = None
    capital_min: Decimal | None = None
    com_email: bool = False
    email: str = ""  # "" qualquer | sem_contador | proprio
    com_telefone: bool = False
    texto: str = ""
    ordem: str = "recentes"

    @property
    def vazia(self) -> bool:
        return not (self.uf or self.cnae or self.cidade or self.texto)


def _data(v):
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def ler(dados) -> Busca:
    capital = None
    try:
        capital = Decimal(str(dados.get("capital_min") or "").replace(".", "").replace(",", ".")) \
            if dados.get("capital_min") else None
    except InvalidOperation:
        pass
    uf = (dados.get("uf") or "").upper()
    return Busca(
        uf=uf if uf in UFS else "", cidade=(dados.get("cidade") or "").strip()[:80], cnae=(dados.get("cnae") or "").strip()[:200],
        secundario=bool(dados.get("secundario")), porte=dados.get("porte") if dados.get("porte") in Porte.values else "",
        sem_mei=bool(dados.get("sem_mei")), so_matriz=bool(dados.get("so_matriz")),
        aberta_de=_data(dados.get("aberta_de")), aberta_ate=_data(dados.get("aberta_ate")), capital_min=capital,
        com_email=bool(dados.get("com_email")), com_telefone=bool(dados.get("com_telefone")),
        email=dados.get("email") if dados.get("email") in ("sem_contador", "proprio") else "",
        texto=(dados.get("q") or "").strip()[:100], ordem=dados.get("ordem") if dados.get("ordem") in ORDENS else "recentes")


def codigos_cnae(texto: str) -> list[str]:
    """'62, 6311900' ou 'desenvolvimento de software' → códigos (ou começos de código)."""
    numeros = [re.sub(r"\D", "", p) for p in re.split(r"[,;]", texto) if re.sub(r"\D", "", p)]
    if numeros:
        return numeros[:30]
    if len(texto) < 3:
        return []
    return list(Cnae.objects.filter(descricao__icontains=texto).values_list("codigo", flat=True)[:100])


def consulta(b: Busca):
    qs = EstabelecimentoRF.objects.select_related("empresa")
    if b.uf:
        qs = qs.filter(uf=b.uf)
    if b.cidade:
        cidades = Municipio.objects.filter(nome__iexact=b.cidade)
        if b.uf:
            cidades = cidades.filter(Q(uf=b.uf) | Q(uf=""))
        qs = qs.filter(municipio__in=list(cidades.values_list("codigo", flat=True)))
    if b.cnae:
        codigos = codigos_cnae(b.cnae)
        filtro = Q()
        for c in codigos:
            filtro |= Q(cnae__startswith=c)
            if b.secundario:
                filtro |= Q(cnaes_secundarios__contains=c)
        qs = qs.filter(filtro) if codigos else qs.none()
    if b.porte:
        qs = qs.filter(empresa__porte=b.porte)
    if b.sem_mei:
        qs = qs.exclude(empresa__mei=True)
    if b.so_matriz:
        qs = qs.filter(matriz=True)
    if b.aberta_de:
        qs = qs.filter(inicio__gte=b.aberta_de)
    if b.aberta_ate:
        qs = qs.filter(inicio__lte=b.aberta_ate)
    if b.capital_min is not None:
        qs = qs.filter(empresa__capital__gte=b.capital_min)
    if b.com_email or b.email:
        qs = qs.exclude(email="")
    if b.email:
        from leads.contador import q_contador

        qs = qs.exclude(q_contador())
        if b.email == "proprio":
            from marketing.verificacao import SETOR

            qs = qs.exclude(email__iregex=r"^(" + "|".join(re.escape(s) for s in sorted(SETOR)) + r")(\.[^@]*)?@")
    if b.com_telefone:
        qs = qs.exclude(telefone1="")
    if b.texto:
        digitos = so_digitos(b.texto)
        if len(digitos) >= 8:
            qs = qs.filter(cnpj__startswith=digitos)
        else:
            qs = qs.filter(Q(empresa__razao_social__icontains=b.texto) | Q(nome_fantasia__icontains=b.texto))
    return qs.order_by(*ORDENS[b.ordem])


def formatar_cnpj(c: str) -> str:
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 else c


def formatar_telefone(t: str) -> str:
    if len(t) == 10:
        return f"({t[:2]}) {t[2:6]}-{t[6:]}"
    if len(t) == 11:
        return f"({t[:2]}) {t[2:7]}-{t[7:]}"
    return t


def cnpjs_nos_contatos(empresa, cnpjs: list[str]) -> set[str]:
    """Quais desses CNPJs (14 dígitos) a empresa já tem nos contatos (com ou sem pontuação)."""
    formas = set(cnpjs) | {formatar_cnpj(c) for c in cnpjs}
    achados = Contato.objects.filter(empresa=empresa, cnpj__in=formas, excluido_em__isnull=True).values_list("cnpj", flat=True)
    return {so_digitos(c) for c in achados}


def enriquecer(lista: list[EstabelecimentoRF], empresa) -> None:
    """Prepara o que a tela mostra: textos formatados, CNAE, cidade, sócios e se já é contato."""
    cnaes = dict(Cnae.objects.filter(codigo__in={e.cnae for e in lista}).values_list("codigo", "descricao"))
    cidades = dict(Municipio.objects.filter(codigo__in={e.municipio for e in lista}).values_list("codigo", "nome"))
    quals = dict(Qualificacao.objects.values_list("codigo", "descricao"))
    socios = {}
    for s in SocioRF.objects.filter(empresa_id__in={e.empresa_id for e in lista}).order_by("entrada"):
        socios.setdefault(s.empresa_id, []).append((s.nome, quals.get(s.qualificacao, ""), s.tipo))
    ja = cnpjs_nos_contatos(empresa, [e.cnpj for e in lista])
    for e in lista:
        e.cnpj_fmt = formatar_cnpj(e.cnpj)
        e.cnae_desc = cnaes.get(e.cnae, "")
        e.cidade = (cidades.get(e.municipio) or "").title()
        e.telefone_fmt = formatar_telefone(e.telefone1)
        e.socios = socios.get(e.empresa_id, [])
        e.ja_contato = e.cnpj in ja
        e.razao = e.empresa.razao_social if e.empresa_id and _tem_empresa(e) else ""
        e.nome = e.nome_fantasia or e.razao or e.cnpj_fmt
        from leads.contador import tipo

        e.tipo_email = tipo(e)


def _tem_empresa(e) -> bool:
    try:
        return e.empresa is not None
    except Exception:  # noqa: BLE001 — sem a linha da empresa (importação parcial)
        return False


def adicionar(empresa, usuario, cnpjs: list[str], etiqueta: Etiqueta | None = None, com_socios: bool = False,
              sem_contador: bool = True) -> tuple[int, int]:
    """Cria contatos a partir dos CNPJs. Devolve (criados, já existentes)."""
    cnpjs = [c for c in dict.fromkeys(so_digitos(c) for c in cnpjs) if len(c) == 14][:MAX_ADICIONAR]
    lista = list(EstabelecimentoRF.objects.filter(cnpj__in=cnpjs).select_related("empresa"))
    enriquecer(lista, empresa)
    quals = dict(Qualificacao.objects.values_list("codigo", "descricao"))
    criados = existentes = 0
    for e in lista:
        if e.ja_contato:
            existentes += 1
            continue
        endereco = " ".join(p for p in (e.tipo_logradouro.title(), e.logradouro.title()) if p)
        email, nota = e.email or None, ""
        if sem_contador and e.tipo_email == "contador":
            email, nota = None, f" E-mail da Receita ({e.email.lower()}) parece ser do contador e não foi trazido."
        rf = e.empresa if _tem_empresa(e) else None
        from contatos.firmografia import porte_da_receita

        c = Contato.objects.create(
            empresa=empresa, organizacao=(e.nome_fantasia or e.razao or e.cnpj_fmt).title()[:200],
            razao_social=e.razao[:200] or None, cnpj=e.cnpj_fmt, email=email,
            cnae=e.cnae or None, natureza=(rf.natureza or None) if rf else None,
            capital_social=rf.capital if rf else None, porte=porte_da_receita(rf.porte, bool(rf.mei)) if rf else None,
            abertura=e.inicio, situacao_lead="novo", situacao_em=timezone.now(),
            telefone=e.telefone_fmt or None, segmento=e.cnae_desc[:80] or None,
            cep=f"{e.cep[:5]}-{e.cep[5:]}" if len(e.cep) == 8 else None, endereco=endereco[:200] or None,
            numero=e.numero or None, complemento=e.complemento.title()[:80] or None, bairro=e.bairro.title()[:80] or None,
            cidade=e.cidade[:80] or None, uf=e.uf, origem="Busca de leads (CNPJ)", base_legal="legitimo_interesse",
            aceita_marketing=False, dono=usuario)
        if etiqueta:
            c.etiquetas.add(etiqueta)
        if com_socios:
            for s in SocioRF.objects.filter(empresa_id=e.empresa_id, tipo=SocioRF.Tipo.PF)[:10]:
                p = Pessoa.objects.create(empresa=empresa, organizacao=c, nome=s.nome.title()[:120],
                                          cargo=quals.get(s.qualificacao, "")[:80] or None,
                                          origem="Busca de leads (CNPJ)", base_legal="legitimo_interesse", dono=usuario)
                if etiqueta:
                    p.etiquetas.add(etiqueta)
        registrar_atividade(empresa, titulo="Adicionado pela busca de leads", texto=f"CNPJ {e.cnpj_fmt} · {e.cnae_desc}.{nota}",
                            tipo="contato", modulo="leads", contato_id=c.id, autor=usuario)
        criados += 1
    return criados, existentes
