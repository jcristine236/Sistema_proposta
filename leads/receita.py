"""Importação dos dados abertos do CNPJ (Receita Federal).

Os arquivos vêm em ZIPs com CSV separado por ";", em latin-1 e sem cabeçalho:
Cnaes, Municipios, Qualificacoes, Simples, Empresas0..9, Estabelecimentos0..9 e Socios0..9.
A base inteira tem dezenas de milhões de linhas; por isso filtramos na leitura (UF, CNAE,
só ativas) e guardamos apenas o que interessa. Cada importação marca as linhas com a
competência (AAAA-MM) e, ao terminar, apaga o que ficou de importações anteriores.
"""

import csv
import io
import logging
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from leads.models import Cnae, EmpresaRF, EstabelecimentoRF, Importacao, Municipio, Qualificacao, SocioRF

log = logging.getLogger("leads")
LOTE = 5000
ATIVA = "02"
csv.field_size_limit(10_000_000)


@dataclass
class Filtro:
    ufs: set[str] = field(default_factory=set)
    cnaes: list[str] = field(default_factory=list)  # prefixos: "62" pega 6201501, 6202300...
    secundario: bool = False  # também pelo CNAE secundário
    so_ativas: bool = True

    def como_dict(self) -> dict:
        return {"ufs": sorted(self.ufs), "cnaes": self.cnaes, "secundario": self.secundario, "so_ativas": self.so_ativas}

    def aceita(self, situacao: str, uf: str, cnae: str, secundarios: str) -> bool:
        if self.so_ativas and situacao.zfill(2) != ATIVA:
            return False
        if self.ufs and uf not in self.ufs:
            return False
        if not self.cnaes:
            return True
        if cnae.startswith(tuple(self.cnaes)):
            return True
        return self.secundario and any(s.startswith(tuple(self.cnaes)) for s in secundarios.split(",") if s)


def arquivos(pasta: Path, prefixo: str) -> list[Path]:
    """Arquivos de um tipo na pasta (ex.: Estabelecimentos0.zip ... Estabelecimentos9.zip)."""
    padrao = re.compile(rf"^{prefixo}\d*\.zip$", re.I)
    return sorted(p for p in pasta.iterdir() if padrao.match(p.name))


def linhas(caminho: Path):
    with zipfile.ZipFile(caminho) as z:
        for nome in z.namelist():
            if nome.endswith("/"):
                continue
            with z.open(nome) as bruto:
                texto = io.TextIOWrapper(bruto, encoding="latin-1", newline="")
                yield from csv.reader(texto, delimiter=";", quotechar='"')


def _data(v: str) -> date | None:
    v = (v or "").strip()
    if len(v) != 8 or v == "00000000":
        return None
    try:
        return date(int(v[:4]), int(v[4:6]), int(v[6:]))
    except ValueError:
        return None


def _decimal(v: str) -> Decimal | None:
    try:
        return Decimal((v or "").strip().replace(".", "").replace(",", ".") or "x")
    except InvalidOperation:
        return None


def _telefone(ddd: str, numero: str) -> str:
    ddd, numero = re.sub(r"\D", "", ddd or ""), re.sub(r"\D", "", numero or "")
    return f"{ddd}{numero}"[:14] if numero else ""


def _limpo(v: str, n: int) -> str:
    return re.sub(r"\s+", " ", (v or "").strip())[:n]


def _gravar(modelo, objs: list, campos: list[str], unico: str) -> int:
    if not objs:
        return 0
    with transaction.atomic():
        modelo.objects.bulk_create(objs, update_conflicts=True, unique_fields=[unico], update_fields=campos)
    n = len(objs)
    objs.clear()
    return n


def _tabela_simples(pasta: Path, prefixo: str, modelo, campos=("descricao",)) -> int:
    objs, n = [], 0
    for caminho in arquivos(pasta, prefixo):
        for r in linhas(caminho):
            if len(r) < 2:
                continue
            objs.append(modelo(r[0].strip(), _limpo(r[1], 250 if modelo is Cnae else 120)))
            if len(objs) >= LOTE:
                n += _gravar(modelo, objs, list(campos), modelo._meta.pk.name)
    return n + _gravar(modelo, objs, list(campos), modelo._meta.pk.name)


CAMPOS_ESTAB = ["empresa", "matriz", "nome_fantasia", "situacao", "inicio", "cnae", "cnaes_secundarios",
                "tipo_logradouro", "logradouro", "numero", "complemento", "bairro", "cep", "uf", "municipio",
                "telefone1", "telefone2", "email", "competencia"]


def _estabelecimentos(pasta: Path, filtro: Filtro, competencia: str, basicos: set, ufs_municipio: dict) -> int:
    objs, n = [], 0
    for caminho in arquivos(pasta, "Estabelecimentos"):
        log.info("lendo %s", caminho.name)
        for r in linhas(caminho):
            if len(r) < 28:
                continue
            uf, cnae, sec = r[19].strip(), r[11].strip(), r[12].strip()
            if not filtro.aceita(r[5].strip(), uf, cnae, sec):
                continue
            basico = r[0].strip().zfill(8)
            basicos.add(basico)
            ufs_municipio.setdefault(r[20].strip(), uf)
            objs.append(EstabelecimentoRF(
                cnpj=f"{basico}{r[1].strip().zfill(4)}{r[2].strip().zfill(2)}", empresa_id=basico,
                matriz=r[3].strip() == "1", nome_fantasia=_limpo(r[4], 200), situacao=r[5].strip().zfill(2),
                inicio=_data(r[10]), cnae=cnae, cnaes_secundarios=sec[:4000], tipo_logradouro=_limpo(r[13], 40),
                logradouro=_limpo(r[14], 200), numero=_limpo(r[15], 20), complemento=_limpo(r[16], 160),
                bairro=_limpo(r[17], 80), cep=re.sub(r"\D", "", r[18])[:8], uf=uf, municipio=r[20].strip()[:4],
                telefone1=_telefone(r[21], r[22]), telefone2=_telefone(r[23], r[24]),
                email=_limpo(r[27], 160).lower(), competencia=competencia))
            if len(objs) >= LOTE:
                n += _gravar(EstabelecimentoRF, objs, CAMPOS_ESTAB, "cnpj")
    return n + _gravar(EstabelecimentoRF, objs, CAMPOS_ESTAB, "cnpj")


def _simples(pasta: Path, basicos: set) -> dict:
    """{basico: (simples, mei)} só das empresas que interessam."""
    saida = {}
    for caminho in arquivos(pasta, "Simples"):
        for r in linhas(caminho):
            if len(r) >= 5 and r[0].strip().zfill(8) in basicos:
                saida[r[0].strip().zfill(8)] = (r[1].strip().upper() == "S", r[4].strip().upper() == "S")
    return saida


CAMPOS_EMPRESA = ["razao_social", "natureza", "capital", "porte", "simples", "mei", "competencia"]


def _empresas(pasta: Path, basicos: set, simples: dict, competencia: str) -> int:
    objs, n = [], 0
    for caminho in arquivos(pasta, "Empresas"):
        log.info("lendo %s", caminho.name)
        for r in linhas(caminho):
            if len(r) < 6:
                continue
            basico = r[0].strip().zfill(8)
            if basico not in basicos:
                continue
            s, m = simples.get(basico, (None, None))
            porte = r[5].strip().zfill(2)
            # No MEI a razão social termina com o CPF do dono: não guardamos.
            razao = re.sub(r"\s*\d{11}$", "", _limpo(r[1], 200))
            objs.append(EmpresaRF(basico=basico, razao_social=razao, natureza=r[2].strip()[:4],
                                  capital=_decimal(r[4]), porte=porte if porte in ("00", "01", "03", "05") else "00",
                                  simples=s, mei=m, competencia=competencia))
            if len(objs) >= LOTE:
                n += _gravar(EmpresaRF, objs, CAMPOS_EMPRESA, "basico")
    return n + _gravar(EmpresaRF, objs, CAMPOS_EMPRESA, "basico")


def _socios(pasta: Path, basicos: set, competencia: str) -> int:
    objs, n = [], 0
    for caminho in arquivos(pasta, "Socios"):
        log.info("lendo %s", caminho.name)
        for r in linhas(caminho):
            if len(r) < 6 or r[0].strip().zfill(8) not in basicos:
                continue
            # O CPF vem mascarado pela Receita e não é guardado.
            objs.append(SocioRF(empresa_id=r[0].strip().zfill(8), tipo=r[1].strip()[:1], nome=_limpo(r[2], 200),
                                qualificacao=r[4].strip().zfill(2)[:2], entrada=_data(r[5]), competencia=competencia))
            if len(objs) >= LOTE:
                with transaction.atomic():
                    SocioRF.objects.bulk_create(objs)
                n += len(objs)
                objs.clear()
    if objs:
        SocioRF.objects.bulk_create(objs)
        n += len(objs)
    return n


def importar(pasta: Path | str, filtro: Filtro, competencia: str | None = None) -> Importacao:
    pasta = Path(pasta)
    if not pasta.is_dir():
        raise FileNotFoundError(f"Pasta não encontrada: {pasta}")
    if not arquivos(pasta, "Estabelecimentos"):
        raise FileNotFoundError("Nenhum arquivo Estabelecimentos*.zip na pasta.")
    competencia = competencia or timezone.localdate().strftime("%Y-%m")
    imp = Importacao.objects.create(competencia=competencia, filtros=filtro.como_dict())
    c = {}
    try:
        c["cnaes"] = _tabela_simples(pasta, "Cnaes", Cnae)
        c["municipios"] = _tabela_simples(pasta, "Municipios", Municipio, ("nome",))
        c["qualificacoes"] = _tabela_simples(pasta, "Qualificacoes", Qualificacao)
        basicos, ufs = set(), {}
        c["estabelecimentos"] = _estabelecimentos(pasta, filtro, competencia, basicos, ufs)
        for codigo, uf in ufs.items():
            Municipio.objects.filter(codigo=codigo).exclude(uf=uf).update(uf=uf)
        c["empresas"] = _empresas(pasta, basicos, _simples(pasta, basicos), competencia)
        SocioRF.objects.filter(competencia=competencia).delete()  # reimportação do mesmo mês
        c["socios"] = _socios(pasta, basicos, competencia)
        # O que não veio nesta importação (baixou, mudou de UF/CNAE, saiu do filtro) sai da base.
        c["removidos"] = EstabelecimentoRF.objects.exclude(competencia=competencia).delete()[0]
        EmpresaRF.objects.exclude(competencia=competencia).delete()
        SocioRF.objects.exclude(competencia=competencia).delete()
        from leads.contador import recalcular

        recalcular()
    except Exception as e:
        imp.estado, imp.erro, imp.contagens, imp.concluida_em = Importacao.Estado.FALHOU, str(e)[:2000], c, timezone.now()
        imp.save()
        raise
    imp.estado, imp.contagens, imp.concluida_em = Importacao.Estado.CONCLUIDA, c, timezone.now()
    imp.save()
    return imp
