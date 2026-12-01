# Changelog

Todas as mudanças relevantes do sesuite-mcp. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/)
e as versões seguem o [Versionamento Semântico](https://semver.org/lang/pt-BR/). Antes da 1.0, uma versão menor
(0.x.0) pode mudar parâmetros de ferramentas.

## [0.14.0] - 2026-12-01

### Adicionado

- `se_patch_form(changes, identifier=...)` altera um formulário existente NO LUGAR, na revisão em edição, como o
  designer do SE: incluir campo (criando a coluna), renomear, obrigatório, só leitura, oculto, dica (gravada na
  coluna, o que o import não fazia), opções, remover item, posição e tamanho. Nada é esvaziado: layout, regras,
  colunas de grade, consultas e relacionamentos ficam. Guarda backup antes e confere pelo export depois
  (`differences`). Incluir lista ou grade ainda é pelo import.

### Corrigido

- O documento do processo mostra o executor "Gestor do iniciador" (antes "tipo 13").
- Login numa licença sem modelagem dá erro claro em vez de só "HTTP 401".
- Avisos repetidos do `se_patch_form` saem uma vez só.

## [0.13.0] - 2026-12-01

### Adicionado

- Confirmação antes de gravar no SE: importar, salvar regras ou layout, abrir ou liberar revisão, segurança, iniciar
  ou executar etapa, reatribuir, cadastrar fonte REST e excluir perguntam ao usuário antes. Clientes MCP com
  elicitation mostram a pergunta; nos outros a ferramenta devolve a pergunta ao agente e só segue com
  `confirmed=true` depois do "sim" do usuário. `SESUITE_CONFIRM=0` desliga (automação).

## [0.12.0] - 2026-12-01

### Adicionado

- Área auxiliar restrita: `se_build_form(auxiliary={"visible_to": {"area": "<ID da área>"}})` faz a seção
  auxiliar (campos e botões usados pelas regras) aparecer na execução só para quem é de uma dessas áreas, como a TI
  que mantém o formulário. O formulário leva uma consulta que confere a área do usuário logado, e o `se_form_rules`
  põe a regra no "carregar" sozinho. Botões auxiliares executam regra pelo clique.
- `se_form_rules` avisa campo ou botão auxiliar que nenhuma regra usa.

### Alterado

- Campo auxiliar com o mesmo rótulo de um campo visível é recusado (`se_build_form` e `se_patch_form`).

## [0.11.0] - 2026-12-01

### Adicionado

- `se_reassign_step`: troca o executor de uma etapa habilitada como o gestor do workflow (para o usuário logado, uma
  matrícula ou uma equipe) e confere a troca. Serve para seguir um teste quando a etapa cai para outra pessoa, como
  no executor "gestor do iniciador".

## [0.10.0] - 2026-12-01

### Adicionado

- Grade no formulário (`type: "grid"`, `table`, `columns`, `height`): tabela filha com várias linhas, ligada a um
  subformulário que já existe sobre a tabela filha. O import cria o relacionamento se faltar, liga o subformulário
  e grava as colunas depois (o import do SE não grava as colunas da grade). Vale também no `add` do
  `se_patch_form`.
- `se_execute_step` preenche linhas de grade (`{"<título da grade>": [{...}, ...]}`) e confirma em `grid_rows`.
- Receita de design de grade na skill de design e em `docs/DESIGN.md` (colunas, larguras, títulos, altura, o que
  evitar).

## [0.9.1] - 2026-12-01

### Adicionado

- `se_delete(kind="rest_source")` exclui uma fonte de dados REST pelo identificador, como a tela do SE, e recusa
  se o SE disser que ela está em uso.

## [0.9.0] - 2026-12-01

### Adicionado

- Atividade de sistema no processo (`"system": {"source", "send", "receive"}`, `"on_error"`): a etapa chama uma
  fonte de dados REST do SE, envia campos do formulário (ou valores fixos) e grava o retorno, com caminho de erro.
  O `se_build_process` lê o esquema da fonte no SE. Como o import do SE descarta a integração do arquivo, o
  `se_import_process` a configura na revisão em andamento, pelas mesmas chamadas do assistente da tela, e devolve
  o que fez em `systems`. Testado com um webhook do N8N: sucesso grava o retorno; erro (HTTP 500) segue o caminho
  de erro.

### Corrigido

- `se_execute_step` acusava "a etapa continua habilitada" quando a instância voltava para a mesma etapa (por
  exemplo, erro de integração indo para a etapa anterior).

## [0.8.0] - 2026-12-01

### Adicionado

- Fontes de dados REST do SE (menu DI001): `se_rest_sources` lista as fontes ou lê os parâmetros de envio e de
  retorno de uma; `se_create_rest_source` cadastra uma fonte a partir de exemplos JSON do envio e da resposta,
  sem credencial. Testado com um webhook do N8N criado pelo MCP do N8N.
- A documentação do processo mostra as atividades de sistema (fonte REST, o que envia, o que grava de volta e o
  caminho de erro), com valores fixos de senha ou token mascarados.
- README em inglês e espanhol, e seção sobre integração REST (N8N e outros serviços).

### Alterado

- `se_patch_process` recusa alterar uma atividade de sistema (integração) de um processo existente.

### Conhecido

- Gerar atividade de sistema no processo ainda não funciona: o import do SE aceita o arquivo, mas descarta a
  integração da etapa. Por isso o `se_build_process` ainda não oferece essa etapa.

## [0.7.0] - 2026-12-01

### Adicionado

- Campo de lista no formulário (`type: "list"`, `table`, `show`), ligado a uma tabela que já existe no SE, no
  `se_build_form` e no `add` do `se_patch_form`. O import do SE não cria o relacionamento da lista: o MCP o cria
  (`rel<id do campo>`) na tabela do formulário antes de importar e reaproveita o que já existe. Tabela ou coluna
  inexistente dá erro antes de mexer na revisão.
- `se_execute_step` escolhe a opção de uma lista pelo texto e, se a opção não existe, diz quais existem.

## [0.6.0] - 2026-11-30

### Adicionado

- Subprocesso: etapa que inicia outro processo do SE (`{"subprocess": "<identificador>", "wait": true}`), esperando
  ou não o fim do filho, com os dados do formulário compartilhados e o mesmo iniciador. O `se_build_process` recebe
  o export do filho (`children_procx`) e o embute no arquivo, como o SE exporta; sem ele o SE descartaria a etapa
  sem avisar, e o import recusa esse caso antes de enviar.
- `se_import_process` libera a revisão que o import abre em cada processo filho e devolve o resultado em
  `children`.

### Alterado

- Exports de processo com subprocesso (filho antes do pai) passam a ser lidos pelo processo principal em
  `se_patch_process`, `se_document_process`, `se_preview_process` e `se_delete`; antes eles pegavam o filho.
- `se_patch_process` recusa alterar a própria etapa de subprocesso (renomear, tirar, botões).
- A documentação do processo usa o nome da revisão, que é o que o SE mostra.

## [0.5.1] - 2026-11-30

### Corrigido

- O processo gerado levava, sem uso, um subprocesso embutido no processo-modelo; agora sai sem ele.

## [0.5.0] - 2026-11-30

### Adicionado

- Escalonamento por prazo nas etapas (`escalate`): depois de um tempo na etapa, avisa e/ou passa a tarefa para o
  iniciador, o gestor do iniciador, o gestor do executor, uma equipe ou um usuário (pela matrícula). Vale no
  gerador e no `se_patch_process`, e aparece na documentação do processo. A troca automática de executor foi
  conferida no SE (disparo no minuto do vencimento).

### Alterado

- O processo gerado mantém o servidor de e-mail do modelo sempre que houver algum aviso por e-mail (etapa de
  mensagem, `notify`, `escalate` ou `process_mail`), como os processos feitos no SE.

### Conhecido

- O e-mail do aviso de escalonamento (e o aviso de início de etapa) não apareceu no histórico de e-mails do SE
  nos testes; a troca de executor funciona.

## [0.4.0] - 2026-11-30

### Adicionado

- Segurança do processo por área (unidade organizacional), função e área/função, pelo identificador ou nome.
- `exportable_by_me` e aviso quando a gravação de segurança tira do usuário o direito de exportar.

### Alterado

- Gerador de processo reorganizado (`process_spec`, `process_draw`, `formulas`): o gerador e o `se_patch_process`
  passam a usar a mesma validação, geometria e linguagem de condição. Os processos gerados saem idênticos aos da
  0.3.1 (conferido em 947 casos).
- Linguagem de condição única para regras de formulário e decisões do processo: opção inexistente e rótulo
  ambíguo viram erro, listas vazias são recusadas, `before`/`after`/`step` são recusados em decisão com explicação,
  e `equals: true` grava `'true'`. Tabela "operador | regra | decisão" em `docs/REGRAS.md`.
- O processo gerado não leva mais do modelo integrações (inclusive segredos de fontes REST), prazos, rotas de
  aprovação, checklists, cargos e usuários que não são usados.

### Corrigido

- `se_export_process` dizia só "terminou em ERROR": agora confere antes, como a tela do SE, e devolve o motivo
  (falta do controle "salvar_localmente" na lista de segurança).

## [0.3.1] - 2026-11-30

### Adicionado

- `se_find_instances`: busca instâncias de workflow, em andamento ou encerradas, por processo, situação, título,
  identificador ou data de início (a consulta da tela Workflow do SE), com a record_key para `se_delete`.

### Corrigido

- O navegador do MCP que ficava aberto depois que o servidor morria bloqueava o próximo início ("perfil já está
  aberto"): agora o MCP fecha essa sobra e segue; um servidor ainda ativo continua protegido.

## [0.3.0] - 2026-11-30

### Adicionado

- `se_patch_process`: altera um processo existente (inclusive feito à mão no SE) sem refazer o desenho: incluir,
  tirar e renomear etapa, botão e ramo de decisão; trocar executor, prazo e avisos. Importa como revisão nova.
- Decisões do processo com "maior que" e "menor que" (`gt`/`lt`), convertendo o valor do campo ("1.500,00").
- Ferramentas anotadas (as que gravam ou excluem e as que só leem) e saída estruturada em todas.
- Recomendação de usuário técnico para o MCP e recuperação da sessão pelo `se_login`, sem reiniciar o servidor.

### Alterado

- Processo gerado sem os dados do processo-modelo: recursos (pessoas), atributos, SLA, entradas e saídas, e o
  servidor de e-mail só quando há etapa de mensagem. Cada processo tem a própria numeração de instâncias
  (`<identificador>-00001`) em vez de dividir a do modelo.
- Validação do fluxo antes de gerar: etapa inalcançável, laço sem etapa de pessoa, condição com lista vazia, ação
  sem destino.
- `se_form_rules` compila todas as regras antes de gravar qualquer uma e exporta o formulário uma vez só;
  "alterar" e "clique" no mesmo campo viram uma fórmula só.
- `se_set_process_security` recusa deixar a lista do processo sem ninguém com "alterar" (`allow_lockout` para
  forçar) e preserva as linhas que não regrava (área, cargo), devolvidas em `untouched`.
- `se_release_process` confere que a revisão foi mesmo liberada e devolve o motivo da recusa.
- Exports validados antes de gravar em disco; `se_update_form_layout` devolve as chaves repetidas.

### Corrigido

- Queda de sessão: detectada de forma uniforme (o SE responde 403 vazio, telas legadas "php-gen-error") e o
  keepalive se ajusta ao tempo de inatividade do SE (que pode ser de poucos minutos) e não para quando a aba do
  workspace fecha.
- Decisão numérica seguia sempre o caminho padrão.
- Equipe com identificador "iniciador", "gestor" ou "cancelamento" se misturava com as raias especiais.

### Conhecido

- O export (`se_export_process`) do processo de teste passou a falhar no SE sem detalhe; outros processos
  exportam normalmente. Em investigação.

## [0.2.1] - 2026-11-30

### Corrigido

- Erros inesperados (arquivo errado, chave faltando, timeout) chegavam ao agente só como "Error executing tool":
  agora vêm com o tipo e a mensagem.
- `se_import_form(into_form=...)` guarda o export da revisão antes de esvaziá-la e, se o import falhar, diz onde
  ficou o conteúdo anterior.
- `se_delete`: só um número de instância por vez e conferência de que a instância ou o processo sumiu de fato;
  falha na conferência não conta mais como exclusão.
- Telas legadas no iframe invisível rodam uma por vez e só com a sessão ativa (com a sessão caída, algumas chamavam
  o logout do workspace).
- HTTP 403 passa a ser "sem permissão" em vez de "sessão expirada".
- Import de formulário novo que o SE aceita sem devolver o formulário criado vira erro claro.
- Nome de formulário com espaço no fim na listagem do SE não é mais lido com lixo.

## [0.2.0] - 2026-11-30

### Adicionado

- Formulários no padrão visual dos formulários reais: cabeçalho com status, campos só leitura, casas decimais,
  dica, valor padrão, opções em colunas e linhas que fecham as 12 colunas.
- Skill de design visual (`sesuite-form-design`, recurso `sesuite://design-visual`) com tema nas cores da marca,
  derivação de tons com contraste AA e lista do que evitar (visual genérico de IA).
- Regras por etapa numa matriz (o que cada etapa edita, vê e exige), preencher uma vez, histórico de
  movimentações, comparação de datas e números, validações com alerta.
- Processos completos: prazo, instruções e avisos por etapa, etapas de mensagem por e-mail, alertas de vencimento e
  atraso, e-mails do processo, rótulos nos fluxos, raia do responsável, decisões com "maior que" e "menor que".
- Segurança do processo: gestor do workflow, responsável pelo processo e consulta das instâncias no arquivo gerado;
  lista de segurança (quem inicia, vê e altera) lida e gravada pelo MCP (`se_process_security`,
  `se_set_process_security`); `se_modeling_access`.
- Alterar formulário existente sem refazer o layout (`se_patch_form`), mantendo regras e colunas.
- Revisões: abrir (`se_open_revision`), importar na revisão em edição, liberar com renome (`se_release_form`),
  exportar formulário existente (`se_export_form`).
- Execução de etapa pela tela da tarefa, num iframe invisível: as regras do formulário rodam como para o usuário.
- `se_delete` para limpar instâncias, processos e formulários de teste.
- Documentação do processo com gestão, segurança, prazos e instruções.
- Exemplo completo testado no SE: Kanban de demandas (`examples/kanban`).

### Alterado

- O MCP trabalha numa janela só: nenhuma ferramenta abre aba ou janela; telas legadas rodam num iframe invisível
  que não consegue fechar nem navegar a janela principal.
- Regras de formulário gravadas por HTTP, sem abrir o editor.
- O gestor do workflow deixa de ser herdado do processo-modelo.

### Corrigido

- Decisão numérica do processo seguia sempre o caminho padrão: o valor do campo agora é convertido na própria
  decisão.
- Identificador de coluna com mais de 16 caracteres era descartado pelo SE sem aviso: agora o gerador recusa.
- Campo hora perdia 34 px a cada atualização de layout pelo designer.
- Documentação de processos cujo export traz a lista de situações em outro formato.

## [0.1.0] - 2026-11-27

### Adicionado

- Servidor MCP com login pelo navegador (SSO e MFA), sessão mantida e chamadas HTTP dentro da sessão do usuário.
- Formulários gerados e importados sem o assistente da tela, com layout automático, prévia em HTML e atualização do
  layout no mesmo formulário.
- Regras de formulário declarativas compiladas pelo SE: seções, obrigatoriedade, preenchimento, comportamento por
  etapa, botões auxiliares.
- Processos com vários botões, retornos, decisões automáticas, raias por equipe, executor definido no formulário e
  fins Finalizado/Cancelado, desenhados no padrão do SE (raias verticais, fluxos ortogonais, links).
- Liberação de revisão, início de workflow, tarefas e execução de etapas.
- Documentação em Markdown de processos e formulários; guia do agente (skill, prompt e recursos MCP).

[0.14.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.9.1...v0.10.0
[0.9.1]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/brayanspagnol/sesuite-mcp/releases/tag/v0.1.0
