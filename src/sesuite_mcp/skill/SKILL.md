---
name: sesuite-mcp
description: Use ao criar ou alterar formulários, regras, processos ou workflows no SoftExpert SE Suite com o sesuite-mcp (ferramentas se_*). Guia o pedido do começo ao fim — entrevista, design do formulário, regras, processo, publicação, testes e documentação — com os padrões dos formulários reais do SE e as armadilhas já conhecidas.
---

# Processos no SE Suite com o sesuite-mcp

Este guia transforma um pedido em linguagem natural ("um chamado com triagem, atendimento e validação") num
formulário bem desenhado, com regras, num processo publicado e testado. Siga as etapas na ordem.

## Confirmação antes de gravar

Toda ferramenta que grava no SE pergunta antes ("Liberar a revisão...?", "Importar...?"). Se a ferramenta devolver
"CONFIRMAÇÃO NECESSÁRIA", repita a pergunta ao usuário com as palavras dela e só chame de novo com `confirmed=true`
depois do "sim" dele; nunca preencha `confirmed=true` por conta própria. Uma confirmação vale só para aquela chamada.

## 1. Entender o pedido

Antes de qualquer ferramenta, levante o que faltar (pergunte só o que não dá para deduzir):

- **Objetivo** do processo e **quem abre** a solicitação.
- **Etapas** e **quem executa** cada uma: o iniciador, uma equipe (identificador da equipe no SE) ou uma pessoa
  escolhida no formulário.
- **Decisões automáticas**: o que muda o caminho (ex.: prioridade alta vai direto para o atendimento).
- **Dados por etapa**: o que o solicitante informa, o que cada etapa preenche, o que é obrigatório e quando.
- **Saídas**: concluir, devolver para correção, cancelar.
- **Ambiente**: de preferência homologação. Peça o formulário-modelo e o processo-modelo exportados do próprio
  ambiente (eles carregam categoria de tabela, logo, tipo de processo e situações).
- **Testes**: tarefas de equipe aparecem para todos os membros. Confirme com o usuário qual equipe pode receber
  tarefas de teste.

### Segurança (pergunte antes de gerar o processo)

- Quem pode **iniciar** a solicitação (uma equipe, uma área, a empresa toda)?
- Quem pode **ver** as solicitações além de quem participa delas?
- Quem é o **gestor do workflow** (acompanha, reatribui, cancela) e o **responsável pelo processo** (altera a
  segurança)?
- O solicitante deve escolher quem consulta a solicitação dele?
- O formulário terá dados sensíveis (salário, documentos, saúde)? Então a tabela precisa de categoria restrita.

Padrões seguros: passe `security` ao `se_build_process` com `manager` e `owner` = a equipe que atende (nunca
deixe o gestor herdado do processo-modelo); mantenha `instances: "process"`; nunca libere para "Todos" sem
pedido explícito. Quem inicia e quem vê **não vão no arquivo** do SE: depois de importar e liberar, grave com
`se_set_process_security` — a equipe que atende com `controls` ["iniciar", "visualizar", ...] e `process` com
"alterar"; quem só abre solicitações com ["iniciar"]; `{"starter": true, "controls": ["visualizar"]}` para o
solicitante acompanhar a dele. Nunca use `"all": true` sem pedido explícito. Confira com `se_process_security`
e diga ao usuário quem ficou podendo iniciar; `startable_by_me: false` = o usuário logado não inicia mais.
Antes de importar, `se_modeling_access` diz se o usuário tem acesso às telas de modelagem. A gravação recusa uma
lista "process" sem ninguém com "alterar" (o administrador perderia o acesso; só com `allow_lockout=true` e pedido
explícito). Área (`area`), função (`role`) e área/função (`area`+`role`) também entram nas entradas, pelo
identificador ou nome; ao trocar uma lista, o que não vier nas entradas sai, então leia antes com
`se_process_security` (`untouched` só traz tipos do responsável). Inclua `salvar_localmente` (vem com visualizar e
imprimir) em `process` na equipe que administra, senão ninguém exporta o processo; `exportable_by_me: false` = o
usuário logado não exporta mais. As
listas de notificação das etapas não são segurança: quem executa é o executor da etapa.

## 2. Desenhar o formulário (`se_build_form`)

Visual: siga a skill de design (`sesuite-form-design`, recurso `sesuite://design-visual`): cores da marca
(pergunte a cor do logo), nada de faixa lateral colorida, gradiente ou cor fora da marca.

Monte as seções pela ordem em que o processo acontece (mais exatamente, na ordem em que passam a aparecer: uma
seção oculta no meio deixa um buraco na tela, então o que fica oculto até as últimas etapas vai para o fim;
um histórico sempre visível pode vir logo depois da primeira seção). Identificador de coluna: até 16 caracteres
(o SE descarta coluna maior sem avisar).

1. **Cabeçalho**: `header_fields` com Nº da solicitação, data de abertura e **Status** (id `status`, vira selo),
   todos com `"readonly": true` (o logo vem do modelo).
2. **Solicitante**: quem abre, contato, área; caixa "Abrir para outra pessoa" quando fizer sentido.
3. **Detalhes da solicitação**: uma nota de instrução (`type: "note"`) antes de escolhas importantes; opções
   (`radio`) para categorias; **subgrupos lado a lado** (`type: "group"`, `size: 4`) para os detalhes de cada
   categoria.
4. **Uma seção por etapa de atendimento** (Triagem, Tratativa, Validação...), na ordem do processo.
5. **Campos de apoio** das regras (códigos, auxiliares) e botões que só executam regra, com `"hidden": true`:
   vão para a área auxiliar, oculta na execução. Só crie um auxiliar se uma regra ou um botão o usa. Nunca repita
   um campo da tela (rótulo igual é recusado): nas regras, use o campo visível. Para a TI enxergar e clicar,
   gere com `auxiliary={"visible_to": {"area": "<ID da área>"}}` (pergunte o ID da área ao usuário; veja
   docs/REGRAS.md, "Área auxiliar").

Tipos: `text`, `number`, `textarea`, `date`, `hour`, `checkbox`, `radio` (opções fixas), `button`, `note`,
`group`, `list` (registros de uma tabela que já existe no SE: `"table"`, `"show"`; o import cria o relacionamento
`rel<id>` se faltar). Opções fixas: `radio`. Grade
(`grid`, tabela filha com várias linhas): em dois passos — primeiro um formulário comum sobre a tabela filha
(`se_build_form` + `se_import_form`), depois o campo `{"type": "grid", "table", "columns"}` no principal; siga a
receita "Grade" da skill de design. Em regras, o valor da lista
é o texto da coluna mostrada; em `se_execute_step`, passe o texto da opção.
Opcionais: `readonly` (todo campo preenchido por regra: número, datas automáticas, responsável, histórico),
`help` (dica), `default` (ex.: prioridade "Média"), `decimals` (horas, valores), `options_columns`,
`font` (nota usada como título de bloco). Uma nota com `size` completa o fim de uma linha curta.

Tamanhos: deixe o MCP deduzir pelo rótulo (CEP, número, código ficam estreitos; telefone, valor, cidade médios;
nome, e-mail, rua, responsável largos). Use `size` (`xs`, `s`, `m`, `l`, `xl`, `full` ou 1–12) só para ajustar,
e `"newline": true` para começar linha. Identificadores: colunas em minúsculas (`nomesolicitante`), seções
`sec...`, grupos `grp...`.

**Sempre** rode `se_preview_form` e olhe o resultado antes de importar. Corrija rótulos cortados, linhas vazias
e blocos desalinhados no próprio JSON.

## 3. Regras (`se_form_rules`)

Padrões que funcionam (e testados na tela real):

| Necessidade | Regra |
|---|---|
| Visual com a cor da marca | `se_build_form(theme={"brand": "#hex"})` + `{"on": "carregar", "then": {"theme": true}}` (sempre) |
| Cada etapa edita só a sua seção | matriz `{"stages": {"Etapa": {"edit": ["secX"], "require": [...]}}, "readonly_others": true, "hide_future": true}` |
| Data de abertura, solicitante, início preenchidos uma vez | `carregar` → `fill_once` com `{"from": "hoje"}` / `{"from": "iniciador"}` |
| Histórico de movimentações | `salvar` → `append` no texto longo com `{"from": "agora"}`, etapa e usuário |
| Data no passado não pode | `alterar` no campo, `when: {"field": "prazo", "before": "hoje"}` → `alert` + `clear` |
| Número e cabeçalho automáticos | `carregar` → `fill` com `{"from": "instancia"}`, `disable` na seção do cabeçalho |
| Seção de uma etapa só aparece nela | `carregar` + `when: {"step": "Tratativa"}` → `show`/`require`; senão `hide` |
| Etapas seguintes não editam o que já foi preenchido | `carregar` + `when step` → `disable` nas seções anteriores |
| Categoria habilita o bloco certo | `alterar` na opção → `enable` no grupo escolhido, `disable` nos outros (repita no `carregar`) |
| Campo condicional | `alterar` → `show` + `require`; senão `hide` + `clear` |
| Quem executa a próxima etapa vem do formulário | `fill` com `{"from": "usuario_matricula"}` no campo usado como executor |
| Ao preencher um campo (e sair dele), habilitar um grupo com campos obrigatórios | botão oculto na área auxiliar com a lógica (`clique` → `when` campo preenchido → `enable` + `require` no grupo; senão `disable` + `optional`); `alterar` no campo e `carregar` só fazem `run` no botão |

Cuidados:

- Prefira **desabilitar** blocos no meio do formulário; ocultar deixa espaço vazio (o SE não reorganiza a tela).
  Oculte seções inteiras do fim (ex.: Tratativa na abertura).
- Nunca sobreponha blocos para mostrar um de cada vez: o SE decide quem pertence a cada seção pela posição.
- A regra `salvar` não impede a gravação. Para obrigar, use `require`; para liberar Devolver/Cancelar, use
  `skip_required` no botão do processo.
- Use `dry_run: true` para revisar as fórmulas antes de gravar. `se_form_rules` compila todas antes de gravar:
  se uma não compila, nada é gravado e o erro lista as que falharam.
- Cada evento guarda **uma** fórmula e `se_form_rules` substitui a anterior: mantenha a lista completa de
  regras do formulário (num arquivo) e envie sempre tudo, não só a regra nova, senão as outras regras do mesmo
  evento somem.
- Lógica repetida vai num botão oculto (`"hidden": true`) e é chamada com `run` — o padrão dos formulários reais.
- Área auxiliar visível para a TI (`auxiliary.visible_to` no `se_build_form`): o `se_form_rules` acrescenta
  sozinho, ao fim do `carregar`, a regra que a exibe. Não escreva essa regra nem oculte `secAuxiliar` à mão.
  Atenção ao aviso de auxiliar que nenhuma regra usa: tire o campo do JSON. Ocultar não protege: nada sigiloso ali.

## 4. Processo (`se_build_process`)

O desenho segue os processos grandes do SE: raias **verticais** (uma por executor, na ordem em que aparecem),
etapas descendo dentro da raia e seguindo na mesma linha quando mudam de raia, fluxos ortogonais, e
**Cancelar** e **retornos** (Devolver, Reabrir) por pares de links "(enviar)" → "(receber)", com uma raia
**Cancelamento** no fim. Liste as etapas na ordem do caminho feliz: retorno é qualquer destino que aparece antes.
Confira com `se_preview_process` antes de importar.

- Etapas com botões (`actions`), destinos `@finalizado` / `@cancelado` e retornos.
- Em toda etapa: `deadline` (`{"hours": n}` ou `{"days": n}`, dia = 8 h úteis) e `description` (instruções
  para quem executa).
- Subprocesso: etapa `{"subprocess": "<identificador do filho>", "wait": true, "share_form": true}` sem botões;
  exporte o filho antes (`se_export_process`) e passe em `children_procx`. O arquivo leva o filho completo (o SE
  descarta a etapa sem ele) e o import libera a revisão que abre no filho. Export de um processo com subprocesso
  traz o filho antes do pai; `se_patch_process` altera o pai e não mexe na etapa de subprocesso.
- Escalonamento por prazo: `escalate: [{"after": "4h", "notify": [...], "reassign": ...}]` (destinos `iniciador`,
  `gestor do iniciador`, `gestor do executor`, `{"team"}`, `{"user": "<matrícula>"}`); conta da chegada na etapa,
  dia de 24 h, mínimo 15 min. A troca de executor funciona; o e-mail do aviso não foi confirmado no SE.
- Avisos: `notify` (executor: `true`, ou `start`/`finish`/`due`/`late` com `deadline`), etapas de mensagem
  (`message` com `to`, `subject`, `body`, `{campo}` e `{link}`) e `process_mail` (início/fim/cancelamento). Marcos
  do solicitante (devolvido, concluído, cancelado) = botão → etapa de mensagem → destino. Todos mandam e-mail
  real: nos testes, só "iniciador"; nunca equipe. Conferir envio: histórico de e-mails do SE, pelo nº da instância.
- Nomes de etapa curtos: aparecem nos links como "Receber <etapa>".
- `"skip_required": true` em **Devolver** e **Cancelar** (não cobram campos obrigatórios).
- Decisões automáticas (`decision`) pelo valor dos campos; o último ramo, sem `when`, é o padrão. A condição é a
  mesma linguagem das regras, menos `before`/`after`/`step` (não valem em decisão); opção inexistente e rótulo
  ambíguo dão erro. Tabela "operador | regra | decisão" em `docs/REGRAS.md` (recurso `sesuite://regras`).
- Executores: `"iniciador"`, `{"team": "<equipe>", "name": "..."}`, ou
  `{"field": "<campo com a matrícula>", "name": "Responsável", "fallback": {"team": "..."}}` (raia própria
  com o `name`) — a etapa vai para a pessoa cuja
  **matrícula** está no campo (login não funciona); vazio, para o fallback. `"gestor"` existe, mas não foi
  testado em execução.
- O identificador de cada etapa é o próprio nome; é ele que as regras usam em `{"step": ...}`.

## 5. Publicar e testar

1. `se_login`. O ideal é um usuário próprio do MCP no SE. Se for o mesmo usuário da pessoa, ela não deve entrar no
   SE em outro navegador enquanto testa: o SE pergunta "Usuário conectado. Deseja desconectar?" e, ao confirmar,
   derruba a sessão do MCP. Se uma ferramenta disser "a sessão do SE Suite caiu", pare, peça ao usuário para entrar
   de novo na janela do MCP e chame `se_login` (não reinicie o servidor); depois repita só o passo que falhou,
   conferindo antes se ele já tinha sido gravado. A janela pode ficar minimizada: as ferramentas não abrem abas.
2. `se_import_form` → `se_form_rules` → `se_build_process` → `se_import_process` → `se_release_process` →
   `se_set_process_security`.
3. `se_start_workflow` e `se_execute_step` em cada etapa, preenchendo pelos rótulos (caixa de seleção e opção
   com `true`). Confira o caminho com `se_enabled_steps`.
4. **Um único formulário e um único processo de teste.** Para mudar o layout, gere de novo com os mesmos
   identificadores e use `se_update_form_layout`. Para mudar o processo, importe de novo o mesmo identificador
   (cria uma nova revisão) e libere. Não crie um artefato novo a cada tentativa.
5. Deixe claro no título das instâncias e nos nomes que são testes ("pode excluir").
6. Não deixe testes duplicados: cenário novo entra como revisão do mesmo formulário e processo de teste. Para
   limpar: `se_find_instances(process=..., title="pode excluir")` lista as instâncias (inclusive encerradas) com a
   record_key; `se_delete` exclui primeiro as instâncias (`kind="instance"`, uma por vez), depois o processo e o
   formulário. Excluir é definitivo: só artefatos de teste, ou o item exato que o usuário confirmou.

Exemplo completo e testado no SE (kanban com 8 colunas, decisão, executor pelo campo, matriz por etapa,
histórico): `examples/kanban/` (`form.json`, `rules.json`, `steps.json`).

`se_execute_step` executa pela tela: regras e obrigatórios rodam como para o usuário. Use `loaded` para
conferir o que as regras preencheram e o histórico da instância para ver quem recebeu a etapa. Não serve para
etapa com contrassenha, escolha de executor ou aprovação; `ui=false` grava pela API, sem as regras.

Etapa que caiu para outra pessoa (ex.: executor "gestor"): com autorização do usuário, `se_reassign_step(record_key,
etapa, "me")` e depois `se_execute_step`. Isso tira a tarefa de quem estava com ela; ao relatar, diga "outro
usuário", sem o nome. Exige ser gestor do workflow do processo.

## 6. Alterar o que já existe (revisões)

Formulário ou processo homologado só muda numa **revisão nova**; a versão vigente continua valendo até a nova ser
liberada. Confirme com o usuário antes de abrir revisão de algo que não seja de teste.

1. `se_open_revision(kind="form", identifier, save_to)` abre a revisão (ou reaproveita a que já está em edição) e
   salva o export dela. `se_export_form` exporta sem abrir revisão (para ler ou documentar).
2. Mudanças na revisão:
   - **regras**: `se_form_rules` com o arquivo da revisão (mande o conjunto completo de regras);
   - **posição e tamanho**: `se_update_form_layout`;
   - **incluir, renomear, tirar ou mudar campos**: `se_patch_form(changes, identifier=...)` altera NO LUGAR a
     revisão em edição, como o designer do SE: nada é esvaziado, layout, regras e o resto ficam; guarda backup e
     confere pelo export depois (veja `differences`). É o caminho padrão. Incluir lista ou grade ainda é pelo
     import (`se_patch_form` sobre o arquivo + `se_import_form(into_form=...)`), que SUBSTITUI a revisão inteira.
     Em grupo de opções o SE grava o número da opção: só troque textos ou inclua no fim.
3. `se_release_form` libera (com `name`, renomeia: o import na revisão não muda o nome). Os processos que usam
   o formulário passam a abrir a revisão nova sem mexer neles.

Processo: para mudar um processo existente (inclusive feito à mão no SE) sem refazer o desenho:
`se_export_process` → `se_patch_process` (incluir, tirar ou renomear etapa, botão e ramo; executor, prazo, aviso)
→ `se_preview_process` → `se_import_process` (vira revisão nova) → `se_release_process`. Ao renomear etapa de
processo gerado pelo MCP, ajuste as regras do formulário com `{"step": ...}`. Processo gerado pelo MCP também pode
ser refeito com `se_build_process` e importado do mesmo jeito. `se_open_revision(kind="process")` abre a revisão para
alguém editar na modelagem do SE; com ela aberta o import é recusado até liberar.

## Integração REST (N8N e outros)

Fonte de dados REST = como o SE chama um serviço externo. `se_rest_sources` lista e lê os parâmetros;
`se_create_rest_source` cadastra. Nunca invente a integração: pergunte ao usuário a URL, o método, um exemplo do
corpo enviado e da resposta, o identificador e o nome; confirme antes de cadastrar (muda a configuração do SE).
Credencial vai no SE (DI004), nunca na URL nem nos exemplos. Com um MCP do N8N disponível, dá para criar o webhook
no N8N e a fonte no SE na mesma conversa, mas a integração vale para qualquer serviço REST, não só o N8N.
Etapa que chama a fonte (atividade de sistema): `{"system": {"source", "send", "receive"}, "on_error", "to"}` no
`se_build_process` (lê o esquema da fonte no SE); o `se_import_process` configura a integração antes de liberar e
devolve `systems` — entrada com `error` = etapa sem integração, corrija antes de `se_release_process`.

## 7. Documentar e entregar

`se_document_form` e `se_document_process` geram a documentação (campos, seções, regras legíveis, etapas,
condições das decisões, executores). Entregue ao usuário com o que foi testado e o que ficou pendente.

## Armadilhas conhecidas

- Funções de contexto e operações de seção usam o **nome** da opção (`ATIVIDADE('Identificador')`,
  `'Ocultar'`); números quebram o compilador do SE. As ferramentas já fazem isso; cuide ao escrever fórmulas
  à mão (`se_form_rule`).
- Data desenha os ícones fora da caixa; hora tem largura própria; rótulos soltos usam a fonte do item.
- Reimportar um processo com revisão em andamento falha: libere a revisão antes.
- Regras, layout e import em formulário só valem numa revisão em edição: homologado pede `se_open_revision`.
- Referências: `docs/REGRAS.md` (linguagem de regras) e `docs/DESIGN.md` (medidas e exemplo completo).
