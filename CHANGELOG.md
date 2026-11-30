# Changelog

Todas as mudanças relevantes do sesuite-mcp. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/)
e as versões seguem o [Versionamento Semântico](https://semver.org/lang/pt-BR/). Antes da 1.0, uma versão menor
(0.x.0) pode mudar parâmetros de ferramentas.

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

[0.2.1]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/brayanspagnol/sesuite-mcp/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/brayanspagnol/sesuite-mcp/releases/tag/v0.1.0
