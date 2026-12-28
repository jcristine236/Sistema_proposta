"""Playbook comercial de partida de cada empresa.

Tudo aqui saiu do material que as empresas já aprovaram nos modelos de proposta
(seed/modelos/*.json): textos de abertura, "quem somos", diferenciais, FAQ, planos,
condições e o limite de desconto (15%). Nada de case ou número que não esteja lá.
O time revisa e completa em Comercial → Playbook comercial; `semear_playbook`
só acrescenta itens que ainda não existem (pelo título) e nunca altera os editados.

Cada item: (tipo, título, quando usar, etapa do funil ou "", conteúdo).
"""

PROPOSTA = "Proposta enviada"
NEGOCIACAO = "Negociação"
REUNIAO = "Reunião / diagnóstico"

REGRA_DESCONTO = ("regra", "Desconto", "sempre", "",
                  "Desconto de até 15% pode ser oferecido pelo vendedor; acima de 15% só com aprovação do gestor. "
                  "Não abrir a conversa oferecendo desconto: primeiro entender a objeção e mostrar o valor.")

ROTEIRO_PROPOSTA = ("etapa", "Depois de enviar a proposta", "o lead recebeu a proposta e ainda não decidiu", PROPOSTA,
                    "1) Confirmar se conseguiu abrir o link e se ficou alguma dúvida. "
                    "2) Perguntar quem mais participa da decisão e para quando precisam resolver. "
                    "3) Se a dúvida for preço, voltar ao que está incluso e ao que deixa de custar (ver objeções). "
                    "4) Propor um próximo passo concreto: uma conversa de 15 minutos ou o aceite pelo botão "
                    "\"Quero seguir com esta proposta\" no próprio link.")

FOLLOWUP_SEM_RESPOSTA = ("followup", "Lead parou de responder", "o lead parou de responder (proposta, reunião ou conversa)", "",
                         "Sequência de 3 toques, contando as mensagens nossas sem resposta no histórico. Nunca cobrar "
                         "(\"conseguiu ver?\", \"e aí?\") nem repetir a mensagem anterior; uma pergunta só, fácil de responder.\n"
                         "Toque 1 (2 a 3 dias): retomar o ponto que ficou em aberto na última conversa e fazer uma "
                         "pergunta simples, de sim ou não ou de escolha (\"prefere que eu te ligue ou te mande por aqui?\").\n"
                         "Toque 2 (uns 5 dias depois): trazer algo novo e útil ligado à dor que o lead contou (um item do "
                         "pitch, uma prova ou uma resposta do FAQ), se possível por outro canal que ele usa.\n"
                         "Toque 3 (uns 7 dias depois): mensagem de encerramento, leve e sem culpa: \"vou encerrar por aqui "
                         "para não ficar te enchendo; se fizer sentido mais pra frente, é só me chamar\". Costuma ser a que "
                         "mais gera resposta. Depois disso, mover o negócio para o funil de Follow-up e só voltar com "
                         "novidade real.")

FOLLOWUP_NEGOCIACAO = ("followup", "Retomada na negociação", "o lead pediu ajuste de valor ou condição e sumiu", NEGOCIACAO,
                       "Retomar com a condição que pode ser feita (dentro da regra de desconto), lembrar o que está "
                       "incluso no valor e perguntar se, com esse ajuste, conseguem seguir. Se pediu mais do que a "
                       "regra permite, avisar que vai levar ao gestor, em vez de negar ou prometer.")

def ta_caro(alternativa: str, valor: str) -> tuple:
    return ("objecao", "Está caro", "lead diz que está caro, acima do orçamento ou pede desconto", "",
            "Nunca responder com desconto na primeira mensagem.\n"
            "1) Entender o \"caro\": comparado com o quê? É o valor total, a mensalidade ou o momento do caixa? "
            "Uma pergunta só.\n"
            f"2) Se compara com outra opção: mostrar o que está incluso e o que deixa de custar: {valor}\n"
            f"3) Se é orçamento: oferecer um ponto de partida menor antes de mexer no preço: {alternativa}\n"
            "4) Só então, se ainda travar, condição dentro da regra de desconto (até 15%; acima disso, levar ao "
            "gestor sem prometer).")


def depois(motivo: str) -> tuple:
    return ("objecao", "Vai ficar para depois", "lead diz que vai deixar para depois, agora não é o momento ou vai pensar", "",
            "Respeitar, sem pressionar, e não aceitar um \"depois\" sem data.\n"
            "1) Perguntar com leveza o que faz ficar para depois: prioridade, orçamento, outra pessoa que decide ou "
            "alguma dúvida que ficou. Se for dúvida ou preço, tratar pelo material dessa objeção.\n"
            "2) Combinar uma data concreta para retomar (\"posso te chamar na primeira semana de março?\") e "
            f"agendar o lembrete.\n3) Deixar a porta aberta com um motivo para não esperar demais: {motivo}\n"
            "4) Na data, retomar pelo que o lead disse que estava travando, não com \"e aí, decidiu?\".")


PLAYBOOK = {
    "caddi": [
        # Apresentação
        ("pitch", "Quem é a CADDI", "apresentação inicial ou lead que não conhece a empresa", "",
         "Desde 2015 cuidamos da infraestrutura de TI de empresas de diversos segmentos, com foco especial em "
         "escritórios de contabilidade e empresas de serviços. Atendimento humanizado, infraestrutura confiável e um "
         "time que conhece de perto a operação de cada cliente. Valores: compromisso, agilidade, dedicação, "
         "disciplina e integridade (\"falamos a verdade, mesmo quando não é o que se quer ouvir\")."),
        ("pitch", "Servidor em nuvem", "lead com servidor físico, problema de acesso remoto ou equipamento antigo", "",
         "Hospedamos o servidor na nuvem CADDI, sem equipamento local; gerimos acessos e configurações (usuários do "
         "AD, permissões, patches) e monitoramos pelo NOC. Inclui Windows Server, licença EDR, agente de backup com "
         "backup 2x por dia e recuperação dos últimos 30 dias. Planos: Básico (12 vCPUs, 32 GB, 500 GB), "
         "Intermediário (12 vCPUs, 64 GB, 500 GB), Avançado (16 vCPUs, 92 GB, 1 TB) e Auge (20 vCPUs, 128 GB, 1,5 TB). "
         "Benefícios: sem servidor físico, acesso de qualquer lugar, sem gasto com hardware e nobreak, menos energia e "
         "climatização, valor fixo mensal em reais."),
        ("pitch", "Gestão e Suporte de TI", "lead sem equipe de TI ou insatisfeito com o suporte atual", "",
         "Gestão, suporte e assessoria em mensalidade fixa, cobrindo servidores e estações. Gestão: acessos, senhas, "
         "rotinas de backup verificadas, patches, licenças, inventário e monitoramento com alertas proativos. Suporte: "
         "chamados remotos ilimitados, sem burocracia, atendimento humano e orientação em cibersegurança. Assessoria: "
         "avaliação periódica da infraestrutura, recomendações de upgrade e visão técnica antes de qualquer "
         "investimento em TI."),
        ("pitch", "Consultoria de TI dedicada", "lead que quer automatizar ou otimizar a rotina, não só suporte", "",
         "Um profissional da CADDI acompanha a rotina do cliente (presencial ou online) num pacote de horas mensais: "
         "identifica pontos de automação, valida e testa ideias antes de investir, indica ferramentas de mercado e, "
         "quando não houver, desenvolve sob medida (orçado à parte). Resumo a cada ciclo mensal. O papel é "
         "consultivo: gerar, validar e projetar melhorias, não executar a parte operacional do escritório."),
        ("pitch", "Suporte e TI gerenciada", "lead que precisa de helpdesk com prazo de atendimento", "",
         "Helpdesk humano com SLA combinado em contrato, monitoramento proativo pelo NOC, gestão e padronização de "
         "estações e servidores, patches de segurança e relatórios de atendimento. Resultado: menos paradas, "
         "atendimento por pessoas e não bots, equipe focada no que importa, valor fixo mensal."),
        ("pitch", "Backup e segurança de dados", "lead preocupado com ransomware, perda de dados ou backup manual", "",
         "Backup diário e automatizado em nuvem, com cópias isoladas (imutáveis) fora do alcance de ataques, "
         "monitoramento das rotinas com alerta de falha e testes periódicos de recuperação. Retenção conforme a "
         "necessidade do cliente. \"Imagine perder tudo e, mesmo assim, voltar a operar em pouco tempo.\""),
        ("pitch", "Projeto pontual", "lead com demanda única (estrutura, instalação, implantação)", "",
         "Projeto com objetivo, escopo, materiais, prazo e valor fechados caso a caso, entregue com organização "
         "técnica, identificação dos pontos e testes de validação. Valor único em até N parcelas no boleto; o prazo "
         "pode variar conforme as condições estruturais do local."),
        # Provas
        ("prova", "Infraestrutura certificada", "lead pergunta sobre segurança, disponibilidade ou onde ficam os dados", "",
         "Infraestrutura própria em data centers Tier III (Uptime Institute), com certificações ISO 9001, 20000, "
         "27001 e 27701, PCI DSS, SOC e ANSI/TIA-942. Operação com energia 100% renovável e padrão Carbono Neutro."),
        ("prova", "Ecossistema de parceiros", "lead pergunta que tecnologia usamos", "",
         "Trabalhamos com Fortinet, Huawei, SolarWinds, Microsoft, SentinelOne, VMware, Dell, Cisco, Bitdefender e "
         "Veeam."),
        # Objeções
        ("objecao", "Tem fidelidade ou multa?", "lead pergunta sobre contrato, fidelidade ou multa", "",
         "Sem multa contratual. \"Nossa retenção é relacionamento e resultado, não contrato engessado.\""),
        ("objecao", "Está caro (nuvem)", "lead acha caro o servidor em nuvem ou compara com manter o servidor local", PROPOSTA,
         "Comparar com o custo real do servidor local: compra e renovação do hardware, nobreak, energia, "
         "climatização, manutenção e o risco de parar. Na nuvem CADDI o valor é fixo e mensal, em reais, com backup, "
         "EDR, licenciamento e gestão inclusos. Só depois disso falar de condição (ver regra de desconto)."),
        ("objecao", "Já temos um técnico ou empresa de TI", "lead diz que já tem quem cuide da TI", "",
         "Não desmerecer o fornecedor atual. Perguntar como funcionam prazo de atendimento e monitoramento hoje. "
         "Diferenciais CADDI: SLA prioritário conforme a criticidade, time certificado, suporte 100% humano e "
         "monitoramento proativo (\"agimos antes do problema afetar você\"), sem multa contratual."),
        ("objecao", "Já fazemos backup", "lead diz que o backup já está resolvido", "",
         "Perguntar quando foi a última vez que testaram restaurar. Diferenças: backup automatizado e monitorado "
         "(sem depender de alguém lembrar), cópias isoladas e imutáveis contra ransomware (backup no mesmo ambiente é "
         "vulnerável) e testes periódicos de recuperação (recuperação nunca testada é incerta)."),
        ("objecao", "O que não está incluso", "lead pergunta se peças, licenças, visitas ou treinamento estão inclusos", "",
         "Gestão e suporte não incluem peças e componentes, compra de equipamentos e licenças, treinamentos nem "
         "visitas presenciais. Se precisar, apresentamos uma proposta complementar para aprovação antes. "
         "Na consultoria, ferramentas de terceiros são do cliente e ferramentas sob medida são orçadas à parte."),
        ta_caro("começar por uma frente só (por exemplo, backup ou suporte gerenciado) ou por um plano de nuvem "
                "menor, e crescer depois.",
                "no servidor em nuvem, hardware, nobreak, energia, climatização e manutenção; na gestão de TI, o custo "
                "de manter alguém interno e das paradas. Tudo por valor fixo mensal, em reais, sem multa contratual."),
        depois("cada mês com servidor local ou backup não testado é um mês de risco de parada ou perda de dados; e "
               "não há multa contratual, então começar não prende ninguém."),
        # Condições
        ("condicao", "Mensalidade e implantação", "lead pergunta como é cobrado", "",
         "Mensalidade fixa, em reais. Servidor em nuvem, suporte gerenciado e backup têm taxa única de implantação "
         "(migração dos dados, criação de usuários e acessos, instalação dos agentes, primeiro backup e validação). "
         "Consultoria: pacote de horas mensais; horas não usadas não acumulam; hora adicional sempre aprovada antes. "
         "Projetos: valor único parcelado no boleto."),
        ("condicao", "Como é a implantação", "lead pergunta prazo ou como funciona a migração", "",
         "Assinatura digital do contrato, kickoff técnico, configuração do ambiente e dos acessos, migração segura dos "
         "dados, validação e entrega com a equipe já operando."),
        # Regras
        REGRA_DESCONTO,
        ("regra", "Escopo e números", "sempre", "",
         "Não prometer o que não está no escopo da proposta (peças, licenças, visitas, treinamentos, SLA diferente do "
         "combinado). Não citar quantidade de clientes, usuários ou casos sem que estejam no playbook."),
        # Roteiros e follow-ups
        ROTEIRO_PROPOSTA,
        ("etapa", "Diagnóstico", "primeira reunião com o lead", REUNIAO,
         "Entender: quantas estações e servidores, onde estão os dados hoje, como é o backup, quem atende a TI e em "
         "quanto tempo, o que já parou a operação. Com isso escolher entre servidor em nuvem, gestão de TI, suporte "
         "gerenciado, backup ou consultoria."),
        FOLLOWUP_SEM_RESPOSTA,
        FOLLOWUP_NEGOCIACAO,
    ],
    "kolp": [
        ("pitch", "Quem é a KOLP", "apresentação inicial ou lead que não conhece a empresa", "",
         "Estúdio de tecnologia com datacenter próprio: unimos design, código e infraestrutura para colocar e manter "
         "sites e plataformas no ar com segurança. Cada atualização é feita por quem construiu, preservando padrão "
         "técnico, performance e segurança."),
        ("pitch", "Site como projeto", "empresa B2B com públicos diferentes ou que precisa captar contatos qualificados", "",
         "Não é um modelo pronto de 5 páginas: entendimento do negócio e dos públicos, arquitetura de conteúdo, "
         "comunicação segmentada por público, captação que identifica e roteia cada lead, design sob medida e "
         "responsivo, SEO técnico, hospedagem própria com SSL. Criação em valor único + manutenção mensal pela KOLP."),
        ("pitch", "Site por assinatura", "lead quer site profissional sem pagar criação à vista", "",
         "Site no ar por mensalidade fixa, sem taxa de criação, com hospedagem, SSL, manutenção e evolução inclusas. "
         "Básico R$ 159: landing page, formulário e WhatsApp, SEO básico e Google Meu Negócio. Intermediário R$ 259 "
         "(mais escolhido): até 4 páginas, e-mail profissional, redes sociais, Google Analytics. Avançado R$ 359: até "
         "10 páginas, blog, relatório mensal de acessos, otimização de performance e prioridade no suporte."),
        ("pitch", "Plataforma SaaS", "lead quer sistema pronto pelo navegador", "",
         "Plataforma na nuvem, pelo navegador, sem instalação, cobrada por usuário, com atualizações, segurança e "
         "suporte humano na assinatura. Starter a partir de R$ 490/mês (até 5 usuários), Pro a partir de R$ 990/mês "
         "(todos os módulos, integrações, suporte prioritário), Enterprise sob consulta."),
        ("pitch", "Projeto sob medida", "lead com um problema específico que pede software próprio", "",
         "Produto digital construído do zero, com escopo definido e preço fechado antes de começar, valor único "
         "parcelável, design aprovado com o cliente, testes antes de publicar e manutenção mensal opcional depois da "
         "entrega. Etapas: descoberta, design, desenvolvimento, testes e entrega."),
        ("prova", "Datacenter e hospedagem próprios", "lead pergunta onde o site fica hospedado ou sobre segurança", "",
         "A KOLP tem datacenter e hospedagem próprios, com SSL, backup e monitoramento contínuos."),
        ("objecao", "Por que custa mais que um site pronto?", "lead compara com site barato ou modelo pronto", PROPOSTA,
         "Porque não é uma vitrine genérica: é um projeto com arquitetura de conteúdo, comunicação segmentada por "
         "público e captação qualificada, desenhado para o problema de fundo do negócio. Se o orçamento não "
         "comporta, apresentar o site por assinatura (sem taxa de criação)."),
        ta_caro("o site por assinatura (a partir de R$ 159/mês, sem taxa de criação), o plano Starter da "
                "plataforma ou um escopo menor no projeto, com a manutenção opcional.",
                "design sob medida, hospedagem própria com SSL, backup e monitoramento, SEO técnico e cada atualização "
                "feita por quem construiu o site, sem risco de quebrar layout ou performance."),
        depois("no site por assinatura dá para começar sem investimento de criação e evoluir depois, sem refazer "
               "nada; e enquanto o site não está no ar, os contatos continuam indo para quem aparece no Google."),
        ("objecao", "Consigo editar o site sozinho?", "lead quer autonomia para editar", "",
         "O site é mantido pela KOLP justamente para preservar o padrão da entrega. Todo pedido de alteração entra "
         "por um canal direto e é atendido dentro do plano contratado, por quem já conhece o projeto."),
        ("objecao", "Por que existe manutenção mensal?", "lead questiona a mensalidade depois da criação", "",
         "As atualizações pós-lançamento (textos, novos conteúdos, ajustes) são feitas pela KOLP dentro do plano de "
         "manutenção e hospedagem, o que mantém padrão técnico, performance e segurança a cada alteração. "
         "Hospedagem, domínio configurado, backup e monitoramento estão inclusos."),
        ("objecao", "Tem fidelidade?", "lead pergunta sobre fidelidade ou multa", "",
         "Site por assinatura: mensal sem fidelidade ou contrato anual, o cliente escolhe. Plataforma SaaS: sem "
         "fidelidade engessada, o cliente permanece pela qualidade da plataforma."),
        ("objecao", "Medo de custo surpresa", "lead já teve projeto que estourou prazo ou orçamento", "",
         "No projeto sob medida o escopo é definido e acordado antes de começar e o preço é fechado (não é cobrado "
         "por hora sem teto). Entrega testada no prazo combinado, com manutenção opcional por quem fez o projeto."),
        ("condicao", "Pacotes e valores de partida", "lead pergunta preço de site como projeto", "",
         "Institucional a partir de R$ 4.500 (até 6 páginas, público único). Profissional a partir de R$ 7.900 (10+ "
         "páginas, comunicação segmentada, formulários roteados, SEO técnico completo). Loja & sistema sob consulta. "
         "São pontos de partida: o valor que vale é o da proposta."),
        ("condicao", "Domínio, usuários e setup", "lead pergunta sobre domínio, usuário adicional ou setup", "",
         "O registro do domínio (.com.br) é contratado à parte (ex.: Hostgator) e a KOLP configura sem custo. Na "
         "plataforma SaaS a assinatura inclui 5 usuários; cada adicional custa R$ 29/mês. O setup é cobrado uma vez, "
         "no início. Projeto sob medida: valor único parcelável."),
        REGRA_DESCONTO,
        ("regra", "Valores ilustrativos e escopo", "sempre", "",
         "Os pacotes e planos são pontos de partida; o valor final é sempre o da proposta. Não prometer que o "
         "cliente vai editar o site sozinho nem funcionalidades fora do escopo combinado."),
        ROTEIRO_PROPOSTA,
        ("etapa", "Diagnóstico", "primeira reunião com o lead", REUNIAO,
         "Entender: quem são os públicos do site, o que cada um precisa ver para decidir, como os contatos chegam "
         "hoje, quantas páginas e funcionalidades, e se o cliente prefere investir na criação ou pagar por mês. Com "
         "isso escolher entre site como projeto, site por assinatura, plataforma SaaS ou projeto sob medida."),
        FOLLOWUP_SEM_RESPOSTA,
        FOLLOWUP_NEGOCIACAO,
    ],
    "fase": [
        ("pitch", "Quem é a Fase Sistemas", "apresentação inicial ou lead que não conhece a empresa", "",
         "A Fase Sistemas entrega soluções modulares de gestão, de A a Z, para cada tipo de operação. O cliente "
         "contrata só o plano que precisa e sobe de plano conforme cresce, sem trocar de sistema e sem perder "
         "histórico. Há mais de 11 anos atendendo escritórios de contabilidade, com suporte humano de time próprio."),
        ("pitch", "Fase Web (empresas em geral)", "comércio, serviços, indústria ou transporte", "",
         "Cadastros, estoque, financeiro e fiscal (NF-e, NFS-e, NFC-e) no mesmo sistema. Planos: MEI R$ 159,90 (até 15 "
         "documentos/mês), Básico R$ 199,90, Intermediário R$ 249,90 (mais escolhido: CT-e, MDF-e, OS, pedido de "
         "venda), Avançado R$ 309,90 (produção, Sped Fiscal, compras), Premium R$ 549,90 (Sped Contribuições, painel "
         "do contador, suporte prioritário com SLA)."),
        ("pitch", "Fase Food (restaurantes e delivery)", "restaurante, bar, lanchonete ou delivery", "",
         "Do salão ao delivery num só sistema: frente de caixa, mesas e comandas, delivery e entregador, estoque, "
         "financeiro e fiscal. Planos: Básico R$ 199,90, Intermediário R$ 249,90 (mais escolhido: mesas e comandas), "
         "Avançado R$ 309,90 (entregador, produção), Premium R$ 549,90."),
        ("pitch", "Fase Pet (pet shops e veterinárias)", "pet shop ou clínica veterinária", "",
         "Ficha do pet com prontuário e anamnese, agenda, banho e tosa, combos de serviços, estoque e fiscal. Planos "
         "por faixa de profissionais: Básico R$ 199,90 (até 10), Intermediário R$ 249,90 (11 a 20, mais escolhido), "
         "Avançado R$ 309,90 (21 a 30), Premium R$ 549,90 (mais de 30)."),
        ("pitch", "Fase Agro (produtor rural)", "produtor rural, fazenda ou agronegócio", "",
         "Insumos, produção, frota, financeiro e fiscal (NF-e, CT-e, MDF-e). Planos: Light R$ 129,90 (até 40 "
         "documentos/mês), Básico R$ 199,90 (mais escolhido, com LCDPR), Intermediário R$ 249,90 (mapeamento KML, "
         "romaneio), Avançado R$ 409,90 (painel do contador)."),
        ("pitch", "Fase Clínicas (clínicas e consultórios)", "clínica médica, consultório ou profissional de saúde", "",
         "Agenda e recepção integradas ao médico, prontuário eletrônico, receitas e atestados, fiscal. Planos por "
         "número de profissionais: Light R$ 149,90 (até 2), Básico R$ 199,90 (até 4, mais escolhido), Intermediário "
         "R$ 309,90 (até 6), Avançado R$ 499,90 (até 8, Prescrição Digital Memed), Premium R$ 579,90 (ilimitados)."),
        ("pitch", "Fase Agenda (salões, barbearias e estúdios)", "salão de beleza, barbearia ou estúdio", "",
         "Link de agendamento online 24h, OS e comissões, financeiro e fiscal. Planos: MEI R$ 159,90 (2 agendas, até "
         "15 emissões/mês), Intermediário R$ 259,90 (mais escolhido, até 6 agendas), Avançado R$ 329,90 (comissões, "
         "estoque, até 8 agendas)."),
        ("pitch", "Fase X (captura de XML para contabilidade)", "escritório contábil que baixa XML manualmente", "",
         "Captura automática dos documentos fiscais dos CNPJs monitorados: SEFAZ consultada 24/7, NF-e, NFS-e, CT-e, "
         "MDF-e e eventos de entrada e saída, entregues em XML e PDF organizados por CNPJ, tipo e período. A "
         "configuração e o gerenciamento ficam com a equipe Fase. Cobrança por volume de CNPJs + implantação única."),
        ("pitch", "Ecossistema Contábil Fase", "escritório contábil que quer automatizar a rotina", "",
         "Sete fases que conversam entre si e automatizam o que mais consome a equipe do escritório: consultar, "
         "transmitir, emitir, conciliar e organizar. Contrata-se o pacote completo ou só as fases necessárias, com "
         "desconto progressivo conforme o pacote. A implantação é feita pelo time da Fase."),
        ("prova", "Experiência com escritórios contábeis", "lead contador ou que pergunta sobre a experiência da empresa", "",
         "Mais de 11 anos atendendo escritórios de contabilidade e mais de 3.000 clientes atendidos, com suporte "
         "humano de time próprio. Painel do contador integrado a Domínio e Questor nos planos indicados."),
        ta_caro("o plano de entrada do segmento (MEI ou Light, por exemplo) e subir de plano depois, sem trocar "
                "de sistema e sem perder dados.",
                "cadastros, estoque, financeiro e fiscal no mesmo sistema, atualizações e suporte humano inclusos, "
                "mensalidade fixa sem fidelidade obrigatória."),
        depois("pode começar no plano mensal, sem fidelidade, e subir conforme a necessidade; quanto antes a "
               "emissão fiscal e o financeiro estiverem num só lugar, menos retrabalho no fechamento do mês."),
        ("objecao", "Tem fidelidade?", "lead pergunta sobre fidelidade ou multa", "",
         "A contratação pode ser mensal, sem fidelidade, ou em contrato de 12 meses, e o cliente escolhe."),
        ("objecao", "É licença ou assinatura?", "lead pergunta como funciona a cobrança", "",
         "É assinatura (SaaS): paga-se pelo uso do software, com atualizações e suporte inclusos."),
        ("objecao", "E se eu precisar mudar de plano?", "lead tem receio de crescer ou de pagar por algo que não usa", "",
         "Sobe ou desce de plano conforme a necessidade, sem trocar de sistema e sem perder dados. Os recursos são "
         "cumulativos: cada plano inclui tudo do anterior."),
        ("objecao", "Os adicionais estão inclusos?", "lead pergunta sobre iFood, PIX, WhatsApp, Mercado Livre, vacinas etc.", "",
         "Alguns recursos já vêm no plano; integrações e módulos específicos são contratados à parte, com valores "
         "sob consulta. Anotar quais adicionais o lead precisa e confirmar o valor antes de responder."),
        ("objecao", "Meus dados e certificados ficam seguros? (Fase X)", "escritório pergunta sobre certificado digital ou LGPD", "",
         "Para ativar é preciso o Certificado Digital A1 de cada CNPJ, com a senha, condição técnica para autenticar "
         "na SEFAZ. Dados e certificados são tratados com sigilo pela Fase Sistemas, nos termos da LGPD."),
        ("condicao", "Mensalidade e reajuste", "lead pergunta sobre preço, reajuste ou forma de contratação", "",
         "Mensalidade fixa por plano, sem fidelidade obrigatória, com reajuste anual pelo IPCA do período de uso. "
         "Fase X: mensalidade por volume de CNPJs + implantação única. Ecossistema: preço por faixa de CNPJ, "
         "implantação e treinamento em cobrança única."),
        REGRA_DESCONTO,
        ("regra", "Adicionais e SEFAZ", "sempre", "",
         "Não informar valor de adicional sem confirmar (são sob consulta). No Fase X não garantir captura de "
         "documentos fora do escopo nem download retroativo: dependem da disponibilidade da SEFAZ e dos portais "
         "oficiais."),
        ROTEIRO_PROPOSTA,
        ("etapa", "Diagnóstico", "primeira reunião com o lead", REUNIAO,
         "Entender: o segmento (para escolher Web, Food, Pet, Agro, Clínicas, Agenda ou Fase X), quantos documentos "
         "fiscais emite por mês, quantos profissionais ou agendas, quais integrações precisa e qual sistema usa hoje. "
         "Indicar o plano mais escolhido do segmento como ponto de partida."),
        FOLLOWUP_SEM_RESPOSTA,
        FOLLOWUP_NEGOCIACAO,
    ],
}
