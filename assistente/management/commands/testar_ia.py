"""Testa a chamada real à IA (chave, rede, modelo e custo) sem gravar nada.

    python manage.py testar_ia                         # conversa de exemplo, empresa caddi
    python manage.py testar_ia --empresa kolp          # usa o playbook, as regras e o plano da KOLP
    python manage.py testar_ia --conversa <id>         # lê uma conversa de verdade (não grava a sugestão)
    python manage.py testar_ia --modelo leve           # força o modelo: padrao, intermediario ou leve
"""

import time
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from assistente import ia, servicos
from nucleo.models import Empresa

EXEMPLO = """Agora: {agora} (horário de Brasília).
Situação: RETOMADA. Mandamos a última mensagem há 4 dia(s) e o lead não respondeu. Este é o toque 1 de 3 da \
sequência de retomada. Sugira como retomar a conversa.

## Nossa empresa
Nome: {empresa}
Tom de voz: {tom}
Horário comercial: {inicio}h às {fim}h, segunda a sexta.

## Vendedor
Nome: Vendedor de teste

## Lead
Nome: Marina (exemplo)
Cargo: Sócia
Empresa do lead: Escritório Contábil Exemplo
Costuma responder por volta de: 11h, 17h (mais em: terça, quinta).

## Canais disponíveis (use a chave entre parênteses)
- WhatsApp (whatsapp)
- E-mail (email)

## Histórico (últimas 4 mensagens, da mais antiga para a mais nova)
<historico>
[{d1} · WhatsApp · LEAD]
Oi! Vi o site de vocês. Hoje a gente tem um servidor aqui no escritório e vive dando problema. Quanto fica?
[{d1b} · WhatsApp · NÓS (Vendedor de teste)]
Oi Marina! Consigo te mandar uma proposta hoje. Quantas pessoas usam o servidor?
[{d2} · WhatsApp · LEAD]
12 pessoas. Manda sim, mas achei que ia ser mais barato rs
[{d3} · WhatsApp · NÓS (Vendedor de teste)]
Proposta enviada! Qualquer dúvida me chama.
</historico>"""


class Command(BaseCommand):
    help = "Faz uma chamada real à IA e mostra a sugestão, os tokens e o custo (não grava nada)."

    def add_arguments(self, parser):
        parser.add_argument("--empresa", default="caddi")
        parser.add_argument("--conversa", default="")
        parser.add_argument("--modelo", choices=["padrao", "intermediario", "leve"], default="")

    def handle(self, *args, **opts):
        if not ia.configurada():
            raise CommandError("ANTHROPIC_API_KEY não está no .env. Crie a chave em console.anthropic.com e reinicie.")
        empresa = Empresa.objects.filter(slug=opts["empresa"]).first()
        if empresa is None:
            raise CommandError(f"Empresa '{opts['empresa']}' não encontrada.")
        cfg = servicos.config(empresa)
        etapa = ""
        if opts["conversa"]:
            from conversas.models import Conversa

            c = Conversa.objects.filter(empresa=empresa, id=opts["conversa"]).first()
            if c is None:
                raise CommandError("Conversa não encontrada nesta empresa.")
            tipo = "resposta" if c.ultima_direcao == "entrada" else "retomada"
            pedido, canais, _, _ = servicos.montar_pedido(c, tipo, c.responsavel)
            negocio = servicos._negocio_aberto(c)
            etapa = negocio.etapa.nome if negocio else ""
        else:
            agora = timezone.localtime()
            fmt = "%Y-%m-%d %H:%M"
            d = lambda dias, horas=0: (agora - timedelta(days=dias, hours=horas)).strftime(fmt)  # noqa: E731
            pedido = EXEMPLO.format(agora=agora.strftime(fmt), empresa=empresa.nome, tom=cfg.tom or "profissional",
                                    inicio=cfg.hora_inicio, fim=cfg.hora_fim, d1=d(6, 3), d1b=d(6, 2), d2=d(5, 1),
                                    d3=d(4))
            canais = ["whatsapp", "email"]
        materiais, _ = servicos.texto_playbook(empresa, etapa)
        playbook = ia.bloco_playbook(materiais, cfg.modo_estrito, cfg.metodo, servicos.regras_time(cfg))
        modelo = ia.modelo_do_plano(opts["modelo"]) if opts["modelo"] else servicos.modelo_da_empresa(empresa)
        self.stdout.write(f"Chamando {modelo} para {empresa.nome} (playbook com {len(materiais)} caracteres)...")
        inicio = time.monotonic()
        try:
            dados, uso = ia.gerar(pedido, canais, playbook, modelo)
        except ia.ErroIA as e:
            if e.uso:
                self.stdout.write(f"Tokens gastos mesmo assim: {e.uso}")
            raise CommandError(f"Falhou: {e}. Veja o log do painel para o detalhe do erro da API.")
        segundos = time.monotonic() - inicio
        self.stdout.write(self.style.SUCCESS(f"\nOK em {segundos:.1f}s · modelo que respondeu: {uso['modelo']}"))
        self.stdout.write(f"Leitura: {dados.get('leitura')}\nTemperatura: {dados.get('temperatura')}\n"
                          f"Próximo passo: {dados.get('proximo_passo')}\nCanal: {dados.get('canal')} · "
                          f"enviar em: {dados.get('enviar_em') or '(agora)'} · {dados.get('motivo_horario')}")
        for i, o in enumerate(dados.get("opcoes") or [], 1):
            fontes = ", ".join(f"nº {n}" for n in o.get("fontes") or []) or "nenhuma"
            self.stdout.write(f"\n--- Opção {i}: {o.get('titulo')} (fontes: {fontes})\n{o.get('texto')}")
        if dados.get("sem_material"):
            self.stdout.write(f"\nFaltou no playbook: {dados['sem_material']}")
        custo = ia.custo_usd(uso)
        self.stdout.write(f"\nTokens: entrada {uso['entrada']}, saída {uso['saida']}, cache lido "
                          f"{uso['cache_leitura']}, cache gravado {uso['cache_escrita']}")
        self.stdout.write(f"Custo desta chamada: US$ {custo} (≈ R$ {custo * servicos.cotacao():.2f})")
        self.stdout.write("Rode de novo em seguida: o playbook fica em cache e a segunda chamada sai mais barata.")
