# Sugestões pendentes (auditoria de dezembro de 2026)

Levantadas na auditoria do sistema. Guardadas para retomar depois; a ordem é a de prioridade sugerida.

## Necessário antes de vender como SaaS

1. **"Esqueci minha senha"**: hoje só um administrador redefine a senha. Falta a recuperação pelo próprio
   usuário (link por e-mail com prazo curto e uso único).
2. **Verificação em duas etapas** (código no celular por app autenticador), obrigatória para staff e super
   administradores e opcional para os demais.
3. **Leads quentes lento com base grande**: a tela refaz o cálculo dos sinais da empresa inteira para cada um
   dos 30 primeiros (`marketing/views/crescimento.py` chama `pontuacao.explicar` em laço). Calcular os sinais
   uma vez e reaproveitar.
4. **Aviso quando algo quebra**: erros ficam só no log. Mandar e-mail para o staff em erro 500 e quando a fila
   de tarefas ficar parada (envios param em silêncio).
5. **Backup fora do servidor**: hoje vai para `C:\backup` no mesmo disco. Copiar para outro lugar (nuvem ou
   outro disco) e testar a restauração de tempos em tempos.
6. **LGPD, direitos do titular**: exportar e apagar/anonimizar os dados de uma pessoa a pedido.
7. **Limpeza de imagens órfãs**: imagens trocadas ou apagadas ficam no disco para sempre (`nucleo.Upload`).
8. **Homologação com contas reais**: roteiro de teste de e-mail (Gmail, Hostgator, Microsoft 365),
   calendários, WhatsApp e redes sociais antes do primeiro cliente.

## Melhorias de produto

1. **Agenda online pública** (estilo Calendly): o cliente escolhe um horário livre e o compromisso entra na
   agenda do vendedor.
2. ~~Assistente de primeiros passos para cliente novo~~ (feito: Configurações → Primeiros passos).
3. **App no celular (PWA) com notificações**: lead quente, proposta aberta, resposta no WhatsApp.
4. **Link de pagamento na proposta aceita** (Pix/boleto por Asaas ou Mercado Pago) com baixa no CRM.
5. **Avaliação no Google e pesquisa de satisfação (NPS)** depois da venda.
6. **Metas e comissão por vendedor**, com painel do quanto falta para a meta.
7. **Landing page com domínio próprio do cliente e modelos prontos** (adiado: não será usada agora).
8. **API com chave por cliente** para integrações.
9. **Ajuda dentro de cada tela** ("?" com explicação curta).
10. **Painel do dono** com CADDI, KOLP e FASE juntas.
