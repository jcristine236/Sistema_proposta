"""Entrada única de webhooks: /webhooks/<provedor>.

Cada integração registra um receptor:

    @receptor("ses")
    class Ses:
        def autenticar(self, request) -> Empresa | None | bool: ...   # False = recusar
        def processar(self, webhook): ...                              # roda na fila
        def desafio(self, request) -> HttpResponse | None: ...        # GET de verificação (Meta)

O aviso é guardado (tabela Webhook) e respondido na hora; o processamento roda na fila de
tarefas, com novas tentativas se falhar. Assim um erro nosso não faz o serviço externo desistir.
"""

import hmac
import logging

from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from fila.tarefas import enfileirar, tarefa
from nucleo.limite import ip_cliente, permitir

log = logging.getLogger("integracoes")
LIMITE_CORPO = 1_000_000
CABECALHOS_GUARDADOS = ("content-type", "user-agent", "x-hub-signature-256", "x-amz-sns-message-type",
                        "x-amz-sns-topic-arn", "x-twilio-signature", "x-signature", "x-webhook-signature")
_RECEPTORES: dict[str, object] = {}


def receptor(provedor: str):
    def registrar(cls):
        _RECEPTORES[provedor] = cls()
        return cls

    return registrar


def token_confere(recebido: str, esperado: str) -> bool:
    return bool(esperado) and hmac.compare_digest((recebido or "").encode(), esperado.encode())


@csrf_exempt
def receber(request, provedor):
    r = _RECEPTORES.get(provedor)
    if r is None:
        return JsonResponse({"erro": "não encontrado"}, status=404)
    if request.method == "GET":
        resposta = getattr(r, "desafio", lambda req: None)(request)
        return resposta or JsonResponse({"erro": "método não permitido"}, status=405)
    if request.method != "POST":
        return JsonResponse({"erro": "método não permitido"}, status=405)
    if len(request.body) > LIMITE_CORPO:
        return JsonResponse({"erro": "corpo grande demais"}, status=413)
    empresa = r.autenticar(request)
    if empresa is False:
        if not permitir(f"webhook-negado:{ip_cliente(request)}", 30, 60):
            return JsonResponse({"erro": "muitas tentativas"}, status=429)
        return JsonResponse({"erro": "não autorizado"}, status=401)
    from integracoes.models import Webhook

    cab = {k: request.headers.get(k) for k in CABECALHOS_GUARDADOS if request.headers.get(k)}
    w = Webhook.objects.create(provedor=provedor, empresa=empresa if empresa not in (None, True) else None,
                               corpo=request.body.decode("utf-8", "replace"), cabecalhos=cab)
    enfileirar("integracoes.webhook", webhook_id=w.id)
    return HttpResponse("ok")


@tarefa("integracoes.webhook", max_tentativas=6)
def processar(trabalho, webhook_id):
    from integracoes.models import Webhook

    w = Webhook.objects.filter(pk=webhook_id).first()
    if w is None or w.processado_em:
        return
    r = _RECEPTORES.get(w.provedor)
    try:
        if r is not None:
            r.processar(w)
    except Exception as e:
        w.erro = str(e)[:2000]
        w.save(update_fields=["erro"])
        raise
    w.processado_em, w.erro = timezone.now(), ""
    w.save(update_fields=["processado_em", "erro"])
