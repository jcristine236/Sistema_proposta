# Portal CADDI

Portal interno da CADDI, em **Python + Django**, pronto para servidor **Windows**. O primeiro módulo é o
**Painel do cliente**: vencimentos (assinaturas, domínios, hospedagens…) e licenças com número de série,
dispositivos e histórico de ativação. **A CADDI também é um cliente**: o estoque de licenças compradas
para revenda fica no cliente CADDI.

## O que tem

**Painel do cliente** (menu *Clientes*): cada cliente tem abas
- **Resumo:** indicadores de todos os módulos, dados, contatos e anexos.
- **Vencimentos:** itens com data de renovação. Use **Dar baixa** para registrar a renovação; alterar a data
  na edição fica registrado como correção.
- **Licenças:** chaves e números de série do cliente (perpétuas, anuais, mensais…), em uso ou disponíveis.
- **Dispositivos:** computadores e servidores, com o histórico de ativações. **Trocar licença** troca a chave
  de um dispositivo e mantém a anterior no histórico.
- **Histórico:** tudo o que foi feito no cliente, em todos os módulos, com usuário e data.

**Regras importantes**
- Nada com histórico é apagado: vencimentos, licenças e dispositivos são **desativados/inutilizados**.
  Excluir só é possível em cadastros feitos por engano (sem histórico).
- Toda licença tem um **dono** (cliente). Ao ativar uma licença do estoque da CADDI no dispositivo de outro
  cliente, ela é **transferida** automaticamente, e isso fica registrado. Também dá para transferir manualmente.
- Avisos por e-mail: 30, 15, 7, 3 dias antes e no dia; depois de vencido, todo dia até a baixa. Itens com
  “não avisar” (ex.: renovação automática) ficam de fora.
- **Consulta automática do vencimento** (no cadastro do vencimento, bloco “Consulta automática”):
  - **Domínio:** busca a data de expiração no RDAP (sucessor oficial do WHOIS) — `.br` direto no Registro.br,
    as demais extensões pelo servidor oficial de cada uma (lista da IANA).
  - **Certificado SSL de um site:** lê a validade do certificado do endereço informado.
  - No cadastro, digite o domínio e clique em **Buscar**: data, registrador e item são preenchidos.
  - Todo dia, antes do e-mail (`notificar.bat`), o portal consulta tudo: se a data **avançou** (renovaram),
    registra a baixa sozinho e o aviso para; se for **diferente** por outro motivo, mostra o alerta para você decidir.
  - O servidor precisa acessar `rdap.registro.br`, `data.iana.org` e os servidores RDAP das extensões (internet comum).

**Portal**
- **Início:** visão geral de vencimentos e licenças, alertas (estoque baixo, falha no envio de e-mail).
- **Busca global** no topo (atalho `/`): clientes, vencimentos, licenças (até pelo nº de série) e dispositivos.
- **Configurações:** categorias, produtos, avisos por e-mail (destinatários, dias, prévia, envio de teste e
  histórico de envios), auditoria e usuários.
- **Permissões por grupo** (criados automaticamente):
  | Grupo | Pode |
  |---|---|
  | Administradores | tudo, inclusive usuários, configurações e auditoria |
  | Operação | consultar, cadastrar e alterar; não exclui nada |
  | Consulta | só visualizar |
  Em *Usuários*, crie a pessoa e marque o grupo dela.
- Anexos (nota fiscal, contrato…) em clientes, vencimentos, licenças e dispositivos — só quem tem acesso baixa.
- Login com bloqueio após 5 senhas erradas, sessão de 12h, tema claro/escuro, funciona no celular.

## Instalação no Windows (primeira vez)

Pré-requisito: **Python 3.11+** (python.org, marcar *Add Python to PATH*).

1. Extraia o ZIP em uma pasta fora do OneDrive, ex.: `C:\Sistemas\portal`.
2. Rode **`instalar.bat`**: cria o ambiente, o `.env` (com chave secreta e endereços da máquina), o banco e
   importa a base inicial.
3. Crie seu usuário: `.venv\Scripts\python manage.py createsuperuser`
4. Rode **`instalar_servico.bat` como administrador**: o portal passa a subir sozinho com o Windows,
   os avisos saem às 07:30, o backup roda às 23:00 e a porta 8000 é liberada no firewall.
   (Sem serviço: use `iniciar.bat` e deixe a janela aberta.)
5. Acesse `http://localhost:8000` (na rede: `http://NOME-DO-SERVIDOR:8000`).

## Atualizar para uma nova versão

1. Baixe o ZIP novo do GitHub (fica na pasta *Downloads*).
2. Na pasta do portal, rode **`atualizar.bat`**. Ele mostra a versão atual e a nova, faz **backup**, troca os
   arquivos (**sem mexer em `.env`, `data\` e `.venv\`**), atualiza o banco e reinicia o serviço.

> **Vindo da versão 1 (antes do Portal):** como a versão antiga ainda não tem o `atualizar.bat`, copie
> apenas o arquivo `atualizar.bat` e a pasta `scripts` do ZIP novo para a pasta do portal instalado e rode o
> `atualizar.bat` de lá. Daí em diante é só o passo 2.

## E-mail (Microsoft 365)

No `.env`: `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_REMETENTE`. Destinatários e dias de aviso ficam
na tela **Configurações › Avisos por e-mail**, que tem prévia, envio de teste e histórico (com o erro, se falhar).
A caixa precisa de **SMTP autenticado** habilitado (Admin do M365 › usuário › E-mail › Gerenciar aplicativos
de e-mail). Com MFA/Padrões de segurança, use uma conta de serviço liberada.

## Backup

`backup.bat` (agendado às 23:00) gera `data\backup\portal-AAAAMMDD-HHMM.zip` com o banco **e os anexos**,
mantém 30 dias (`BACKUP_DIAS`) e copia para outra pasta se `BACKUP_DESTINO` estiver no `.env`
(ex.: OneDrive ou `\\servidor\backup`). O `atualizar.bat` também faz um backup antes de mexer em qualquer coisa.

## Segurança e próximos passos de infraestrutura

- **HTTPS:** coloque IIS (com URL Rewrite/ARR) ou Caddy na frente com certificado e ligue `HTTPS=True` no `.env`.
- **PostgreSQL:** quando houver muitos usuários/módulos: `DB_TIPO=postgres` + dados de conexão no `.env`
  e `pip install "psycopg[binary]"`.
- `ALLOWED_HOSTS` é preenchido pelo instalador com o nome e os IPs da máquina; ajuste se usar outro endereço.

## Para desenvolvedores: como criar um módulo novo

Cada módulo é um app Django que **se registra** no portal (em `apps.py`, método `ready()`), sem alterar o núcleo:

```python
from core import registro
from core.registro import AbaCliente, BlocoInicio, FonteAviso, ItemMenu

registro.secao_menu("inventario", "Inventário", 20)
registro.item_menu("inventario", ItemMenu("Equipamentos", "inventario:lista", "bi-hdd-rack", perm="inventario.view_equipamento"))
registro.aba_cliente(AbaCliente("inventario", "Inventário", "bi-hdd-rack", 40, "inventario/aba.html", contexto))
registro.bloco_inicio(BlocoInicio("inventario", 30, "inventario/inicio.html", contexto_inicio))
registro.busca("inventario.view_equipamento")(buscar)        # f(q) -> [Resultado]
registro.fonte_aviso(FonteAviso("inventario", pendentes, registrar))   # entra no e-mail diário
```

Use `core.permissoes.exige(...)` nas views, `core.auditoria.registrar(...)` nas ações, `core.telas.formulario`
para cadastros (já audita), `core.forms.PortalForm` (blocos) e os componentes `{% kpi %}`, `{% paginacao %}`,
`{% anexos obj %}` e `{% historico obj %}` (`{% load portal %}`). Aponte `Cliente` para `cadastros.Cliente`.

```
config/      configurações (tudo que muda por máquina vem do .env)
core/        núcleo: layout, menu, busca, permissões, auditoria, avisos por e-mail, anexos, backup
cadastros/   clientes, contatos e categorias (compartilhados por todos os módulos)
licencas/    módulo Vencimentos
estoque/     módulo Licenças (chaves, produtos, dispositivos, ativações, transferências)
scripts/     atualizar.py, preparar_env.py
static/      CSS/JS do portal + Bootstrap, ícones e Chart.js locais (sem internet)
data/        banco, anexos, backups e logs (nunca sobrescritos pela atualização)
```

Testes: `.venv\Scripts\python manage.py test core cadastros licencas estoque` (também rodam no GitHub a cada envio).
Ao entregar uma versão, atualize `core/versao.py`.
