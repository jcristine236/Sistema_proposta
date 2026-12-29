"""Autopreenchimento: dados públicos de CNPJ e CEP (BrasilAPI), com cache de 1 dia."""

import json
import logging
import urllib.error
import urllib.request

from django.core.cache import cache
from django.http import JsonResponse

from contatos.firmografia import porte_da_receita
from contatos.servicos import so_digitos
from nucleo.auth import exige_acao
from nucleo.limite import permitir
from propostas.regras.documentos import cnpj_valido, formatar_cnpj

log = logging.getLogger(__name__)
BASE = "https://brasilapi.com.br/api"


def _buscar(caminho: str) -> dict | None:
    req = urllib.request.Request(f"{BASE}/{caminho}", headers={"User-Agent": "crm-propostas/1.0",
                                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read(500_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        log.warning("Consulta %s falhou: HTTP %s", caminho, e.code)
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        log.warning("Consulta %s falhou: %s", caminho, e)
    return None


def _consultar(chave: str, caminho: str, montar):
    dados = cache.get(chave)
    if dados is None:
        bruto = _buscar(caminho)
        if bruto is None:
            return JsonResponse({"erro": "Consulta indisponível agora. Preencha manualmente."}, status=502)
        dados = montar(bruto) if bruto else {}
        cache.set(chave, dados, 60 * 60 * 24)
    if not dados:
        return JsonResponse({"erro": "Não encontrado."}, status=404)
    return JsonResponse(dados)


def _limite(request):
    return permitir(f"consulta:{request.usuario.id}", 60, 60 * 60)


@exige_acao("clientes", "ver")
def cnpj(request):
    numero = so_digitos(request.GET.get("cnpj"))
    if not cnpj_valido(numero):
        return JsonResponse({"erro": "CNPJ inválido."}, status=400)
    if not _limite(request):
        return JsonResponse({"erro": "Muitas consultas. Tente mais tarde."}, status=429)

    def montar(d):
        cep = so_digitos(d.get("cep"))
        tel = so_digitos(d.get("ddd_telefone_1"))
        return {
            "cnpj": formatar_cnpj(numero),
            "razaoSocial": (d.get("razao_social") or "").title()[:200],
            "organizacao": (d.get("nome_fantasia") or d.get("razao_social") or "").title()[:160],
            "segmento": (d.get("cnae_fiscal_descricao") or "")[:80],
            "telefone": tel[:20],
            "email": (d.get("email") or "").lower()[:160],
            "cep": f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else "",
            "endereco": " ".join(x for x in (d.get("descricao_tipo_de_logradouro"), d.get("logradouro")) if x).title()[:200],
            "numero": (d.get("numero") or "")[:20],
            "complemento": (d.get("complemento") or "").title()[:80],
            "bairro": (d.get("bairro") or "").title()[:80],
            "cidade": (d.get("municipio") or "").title()[:80],
            "uf": (d.get("uf") or "").upper()[:2],
            "situacao": d.get("descricao_situacao_cadastral") or "",
            # perfil para segmentar (campos escondidos do cadastro)
            "cnae": str(d.get("cnae_fiscal") or "")[:7],
            "natureza": so_digitos(str(d.get("codigo_natureza_juridica") or ""))[:4],
            "porte": porte_da_receita(str(d.get("codigo_porte") or "").zfill(2), bool(d.get("opcao_pelo_mei"))) or "",
            "capital_social": f"{float(d.get('capital_social') or 0):.2f}" if d.get("capital_social") else "",
            "abertura": (d.get("data_inicio_atividade") or "")[:10],
            "porteNome": (d.get("porte") or "").title(),
            "telefone2": so_digitos(d.get("ddd_telefone_2"))[:20],
            "socios": [{"nome": (s.get("nome_socio") or "").title()[:120],
                        "cargo": (s.get("qualificacao_socio") or "").title()[:80]}
                       for s in (d.get("qsa") or [])[:15] if s.get("nome_socio")],
        }

    return _consultar(f"cnpj:{numero}", f"cnpj/v1/{numero}", montar)


@exige_acao("clientes", "ver")
def cep(request):
    numero = so_digitos(request.GET.get("cep"))
    if len(numero) != 8:
        return JsonResponse({"erro": "CEP inválido."}, status=400)
    if not _limite(request):
        return JsonResponse({"erro": "Muitas consultas. Tente mais tarde."}, status=429)

    def montar(d):
        return {"cep": f"{numero[:5]}-{numero[5:]}", "endereco": (d.get("street") or "")[:200],
                "bairro": (d.get("neighborhood") or "")[:80], "cidade": (d.get("city") or "")[:80],
                "uf": (d.get("state") or "").upper()[:2]}

    return _consultar(f"cep:{numero}", f"cep/v1/{numero}", montar)
