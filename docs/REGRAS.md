# Regras de formulário

O SE Suite guarda o comportamento dos formulários em **fórmulas** ligadas a eventos. O sesuite-mcp escreve
essas fórmulas por você (`se_form_rules`) ou grava uma fórmula escrita à mão (`se_form_rule`). Nos dois casos
o texto passa pelo compilador do próprio SE antes de ser salvo: se o SE recusar, a mensagem dele volta para o
agente e nada é gravado.

## Eventos

| `on` | Quando roda | Precisa de `field` |
|---|---|---|
| `carregar` | Ao abrir o formulário (em qualquer etapa do workflow) | não |
| `salvar` | Antes de gravar o formulário (não impede a gravação) | não |
| `alterar` | Quando o campo muda (texto, data, caixa de seleção, opção, lista) | sim, o campo |
| `clique` | Clique em um botão | sim, o botão |

Por baixo, o SE usa códigos diferentes conforme o campo: texto e data `2`, clique `4` (botão, caixa de seleção e
cada opção de um grupo), lista `3`, carregar `5`, salvar `6`. O MCP escolhe o código certo.

Cada evento guarda **uma** fórmula. Regras declarativas do mesmo evento (e do mesmo campo) são juntadas numa
fórmula só, que substitui a anterior daquele evento.

## Regras declarativas (`se_form_rules`)

```json
[
  {"on": "carregar",
   "then": {"fill": {"Solicitante": {"from": "usuario"}}, "disable": ["Solicitante"]}},

  {"on": "carregar", "when": {"step": "Abertura"},
   "then": {"hide": ["secAtendimento"]},
   "else": {"show": ["secAtendimento"], "disable": ["secSolicitante"]}},

  {"on": "carregar", "when": {"step": ["Atendimento", "Atendimento urgente"]},
   "then": {"require": ["Resolução"]}},

  {"on": "alterar", "field": "Prioridade",
   "when": {"field": "Prioridade", "in": ["Alta", "Urgente"]},
   "then": {"require": ["Justificativa"], "show": ["Justificativa"]},
   "else": {"hide": ["Justificativa"], "clear": ["Justificativa"]}},

  {"on": "salvar", "when": {"field": "Prioridade", "equals": "Alta"},
   "then": {"fill": {"Observação": "Prioridade alta registrada"}}}
]
```

### Condições (`when`)

| Condição | Significado |
|---|---|
| `{"field": "X", "equals": "v"}` / `"not_equals"` | igual / diferente |
| `{"field": "X", "in": ["a", "b"]}` / `"not_in"` | está / não está na lista |
| `{"field": "X", "empty": true}` | vazio (`false` = preenchido) |
| `{"field": "X", "checked": true}` | caixa de seleção marcada |
| `{"field": "Prazo", "before": "hoje"}` / `"after"` | data preenchida e anterior / posterior a hoje (ou a `{"field": "OutraData"}`) |
| `{"field": "Valor", "gt": 0}` / `"lt"` | número preenchido e maior / menor que o valor |
| `{"step": "Triagem"}` ou `{"step": ["A", "B"]}` | etapa atual do workflow |
| `{"all": [...]}` / `{"any": [...]}` | todas / alguma das condições |

`step` compara com o identificador da atividade. Nos processos gerados por `se_build_process` o identificador
é o próprio nome da etapa.

Em grupo de opções, compare pelo texto da opção (ou pelo número gravado); opção que não existe é erro, com a lista
das opções. `true`/`false` em `equals` comparam com `'true'`/`'false'`. `in`, `not_in`, `all`, `any` e `step` com
lista precisam de pelo menos um item.

### Ações (`then` / `else`)

| Ação | Alvo | Efeito |
|---|---|---|
| `enable` / `disable` | campos ou seções | libera / bloqueia edição |
| `require` / `optional` | campos ou seções | obrigatório / opcional |
| `show` / `hide` | campos, seções ou botões | exibe / oculta (ocultar também tira a obrigatoriedade) |
| `clear` | campos ou seções | limpa o valor |
| `fill` | `{"Campo": valor}` | preenche: texto, `{"field": "Outro"}` ou `{"from": ...}` |
| `fill_once` | `{"Campo": valor}` | preenche só se o campo estiver vazio (não sobrescreve o que já foi gravado) |
| `append` | `{"Campo": [partes]}` | acrescenta uma linha ao fim de um texto longo (histórico); partes são textos e `{"from"/"field"}` |
| `text` | `{"idDoRotulo": valor}` | troca o texto (ou HTML) de um rótulo |
| `alert` | mensagem | mostra um aviso |
| `run` | botões | executa a regra de clique do botão (sub-rotina) |
| `theme` | `true` | aplica o tema visual (legendas e botões azuis); veja [DESIGN.md](DESIGN.md) |

Valores de `from`: `usuario` (nome do usuário logado), `usuario_login`, `usuario_matricula`, `iniciador`
(nome), `iniciador_login`, `iniciador_matricula`, `etapa` (identificador da etapa atual), `etapa_nome`,
`instancia` (identificador da instância), `titulo` (título da instância), `hoje` (data de hoje, para campo
de data) e `agora` (data e hora em texto, `DD/MM/AAAA hh:mm:ss`, para campo de texto e histórico).

Na mesma regra, as ações de seção vêm antes das de campo: `{"disable": ["secX"], "enable": ["campoDaSecX"]}`
deixa a seção bloqueada e o campo liberado.

### Matriz por etapa

Em vez de uma regra por etapa, descreva o que cada etapa edita, **na ordem do processo**:

```json
{"stages": {
   "Abertura":   {"edit": ["secSolicitacao"]},
   "Triagem":    {"edit": ["secTriagem"], "require": ["prioridade", "prazo"]},
   "Atendimento": {"edit": ["secAtendimento", "secConclusao"]},
   "Validação":  {}},
 "readonly_others": true, "hide_future": true}
```

Vira parte da regra `carregar` (na posição em que aparece na lista):

- primeiro, todas as seções da matriz ficam só leitura (vale também fora das etapas, ex.: consulta depois do fim);
- na etapa atual, o que ela edita fica habilitado e visível; o das etapas anteriores fica só leitura, visível
  e opcional; o das etapas seguintes fica oculto e opcional (`hide_future: false` mantém visível);
- `require` torna obrigatórios campos da etapa; dentro das seções que a etapa edita valem também os
  obrigatórios do formulário;
- campos marcados só leitura no formulário (`"readonly": true` no `se_build_form`) voltam a ser bloqueados
  depois (habilitar a seção libera tudo nela);
- `readonly_others: false` não bloqueia as outras etapas (só oculta as seguintes).

Ajustes finos vêm em regras `carregar` depois da matriz, que valem por cima dela, por exemplo mostrar o
parecer da revisão quando o card volta reprovado:
`{"on": "carregar", "when": {"all": [{"step": "Execução"}, {"field": "parecer", "empty": false}]}, "then": {"show": ["secRevisao"]}}`.

### Preencher uma vez, histórico e validação

```json
[
  {"on": "carregar", "then": {"fill_once": {"dtabertura": {"from": "hoje"}, "solicitante": {"from": "iniciador"}}}},
  {"on": "carregar", "when": {"step": "Execução"}, "then": {"fill_once": {"dtinicio": {"from": "hoje"}}}},
  {"on": "salvar", "then": {"append": {"historico": [{"from": "agora"}, " - ", {"from": "etapa"}, " - ", {"from": "usuario"}]}}},
  {"on": "alterar", "field": "prazo", "when": {"field": "prazo", "before": "hoje"},
   "then": {"alert": "O prazo não pode ser anterior a hoje.", "clear": ["prazo"]}}
]
```

O histórico na regra `salvar` ganha uma linha a cada ação executada na etapa (o `salvar` roda antes de cada
ação do workflow) e também quando alguém só salva o formulário.

A regra `salvar` roda antes de gravar, mas o SE ignora o resultado dela no workflow: serve para preencher
campos ou avisar, não para impedir. Para impedir que a etapa avance sem um dado, torne o campo obrigatório
(`require`), por exemplo numa regra `alterar` ou `carregar` condicionada.

### Área auxiliar e botões auxiliares

A área auxiliar (`secAuxiliar`, à direita da área visível) guarda o que só as regras usam: campos de apoio e botões
que executam uma regra (`"hidden": true` no `se_build_form`). Na execução ela fica oculta. O botão auxiliar tem a
sua regra `clique`, e as outras regras o chamam com `run` (`EXECUTESCRIPT`), como sub-rotina:

```json
[
  {"on": "clique", "field": "btnrecalcular", "then": {"fill": {"auxetapa": {"from": "etapa_nome"}}}},
  {"on": "carregar", "then": {"run": ["btnrecalcular"]}}
]
```

Para a equipe que mantém o formulário (TI) enxergar a área e clicar nos botões, gere o formulário com
`auxiliary={"visible_to": {"area": "TI.01"}}` (ou uma lista de áreas). O `se_build_form` cria o campo
auxiliar `auxvisivel` e a consulta do formulário de mesmo nome. O `carregar` gravado por `se_form_rules` termina
com a regra que exibe a área só para quem é de uma dessas áreas. Você não escreve essa regra:

```text
p1 = USUARIOLOGADO('Login')
x = ACAO('';'';'';'';'';'';'';'';'auxvisivel';p1)
x = QUERYEXECUTE('auxvisivel';'auxvisivel=visivel')
auxvis = VALORCAMPO('tabela';'auxvisivel')
...
SE(auxvis = 'S')
     x = ACAOGRUPO('secAuxiliar';'Exibir';'')
     x = ACAOITEMGRAFICO('secAuxiliar';'Exibir';'')
     x = ACAOITEMGRAFICO('cssTema';'Ocultar';'')
SENAO
     x = 0
FIM
```

- O SE não tem função que devolva a área do usuário logado (`AREAINICIADOR` e `AREASOLICITANTE` são de
  outras pessoas). Por isso a regra usa uma consulta SQL do formulário, como os formulários reais. O login vai
  para o campo, a consulta troca o login por `S` ou `N` no mesmo campo, e a regra compara.
- A consulta procura em todas as áreas do usuário, não só na principal. Ela não considera subáreas: liste
  cada área que deve enxergar.
- A área é o **identificador** dela no SE (o "ID" de "ID - Nome" na tela de áreas e na segurança do processo),
  não o nome.
- Se a lista de regras não tem `carregar`, a regra da área só é criada quando o formulário ainda não tem um
  `carregar`. Um `carregar` que já existe não é apagado.
- Ocultar não é proteger: o valor continua no formulário e na tabela. Não use a área auxiliar para dado
  sigiloso.
- Não duplique informação. Um campo auxiliar com o mesmo rótulo de um campo visível é recusado no
  `se_build_form` e no `add` do `se_patch_form`: nas regras, use o campo visível. Se nenhuma regra usa um campo
  ou botão auxiliar, o `se_form_rules` avisa.
- Em formulário existente, o `se_patch_form` inclui campos e botões auxiliares
  (`{"add": {"section": "secAuxiliar", "field": {..., "hidden": true}}}`), mas ainda não cria a consulta da
  área.

Campos são encontrados pelo identificador da coluna, pelo identificador do item ou pelo rótulo; quando uma
seção e um campo têm o mesmo rótulo, vale o campo (use o `id` da seção). Seções e botões precisam de
identificador: `se_build_form` cria `"sec" + título` (ou o `id` informado).

### Tipos de campo

| Campo | Condição | Observações |
|---|---|---|
| Texto, texto longo, data | `equals`, `in`, `empty`... | |
| Caixa de seleção | `checked` | o SE devolve `'true'`/`'false'` |
| Grupo de opções (rádio) | `equals`/`in` pelo texto da opção | o SE guarda o número da opção (1, 2, 3...); o MCP converte. A regra `alterar` vai para o clique de cada opção |
| Lista (combo de outra tabela) | `equals`/`in` pelo valor da coluna exibida | lida com `VALORLISTA('tabela';'relacionamento';'coluna')`; aceita exibir/ocultar/exigir/limpar, não `fill` |
| Botão | — | `clique` e `run` |

Use `dry_run: true` para ver as fórmulas geradas sem gravar.

## Linguagem de fórmulas (`se_form_rule`)

Para o que a forma declarativa não cobre, escreva a fórmula. Uma instrução por linha, comentários com `//`.

```text
// Prioridade alta exige a área e avisa
v = VALORCAMPO('chamado';'prioridade')
SE(v = 'Alta' OU v = 'Urgente')
     x = ACAO('';'';'area';'';'';'';'';'';'')
     x = ALERT('Informe a área responsável')
SENAO
     x = ACAO('';'';'';'area';'';'';'';'';'')
FIM
RETORNO VERDADEIRO
```

Regras que o compilador cobra:

- termine com `RETORNO VERDADEIRO`;
- `SE(...)` ... `SENAO` ... `FIM`, com alguma instrução no `SENAO`; junte condições com `E` / `OU`;
- leia o campo numa variável antes de comparar;
- crie antes do primeiro `SE` as variáveis usadas depois dele;
- não use nome de função como variável (por exemplo `hoje`);
- os valores de preenchimento do `ACAO` têm que ser variáveis;
- campo de data recebe uma variável com `HOJE()` ou um texto `'AAAA-MM-DD'`; `HOJE()` é uma data, não texto:
  para escrever a data num texto, monte com `DIA`, `MES` e `ANO` (veja abaixo);
- funções não podem ser aninhadas (`ANO(HOJE())` não compila): use variáveis intermediárias;
- texto se junta com `+` (`t = id + ' - ' + nome`); `'\n'` dentro do texto é quebra de linha;
- algumas funções recebem o **nome** da opção, não o número (o número compila no editor, mas quebra o
  compilador do servidor): `ATIVIDADE('Identificador')`, `INICIADOR('Login')`, operações de seção por nome,
  ações de grid (`'Incluir,Alterar,Excluir'`) e o evento do `EXECUTESCRIPT` (`'Clique'`).

### Funções mais usadas

| Função | Uso |
|---|---|
| `VALORCAMPO('tabela';'coluna')` | valor de um campo |
| `VALORLISTA('tabela';'relacionamento';'coluna')` | valor escolhido numa lista |
| `ACAO(hab; desab; obrig; opcional; exibir; ocultar; limpar; recarregar; preencher; valores...)` | ação em campos; cada posição recebe colunas separadas por vírgula |
| `ACAOGRUPO('idSecao';'ops';'')` | ação em todos os campos de uma seção |
| `ACAOITEMGRAFICO('id';'ops';valor)` | ação no item gráfico (seção, botão, rótulo); com valor, troca o texto |
| `EXECUTESCRIPT('idBotao';'Clique')` | executa a regra de clique de um botão |
| `HABILITARACAOGRID('idGrid';'Incluir,Alterar,Excluir')`, `DESABILITARACAOGRID(...)` | libera / bloqueia incluir, alterar e excluir linhas do grid |
| `ATIVIDADE('Identificador')` ou `('Nome')` | etapa atual |
| `USUARIOLOGADO('Login'\|'Matrícula'\|'Nome'\|'Código')` | usuário logado |
| `INICIADOR('Login'\|'Matrícula'\|'Nome')`, `SOLICITANTE(...)` | iniciador, solicitante |
| `IDENTIFICADORSESUITE()`, `TITULOPROCESSO()` | identificador e título da instância |
| `ALERT('msg')`, `CONFIRM('msg')` | mensagens |
| `HOJE()`, `HORASERVIDOR()` | data de hoje (data) e hora do servidor (texto `hh:mm:ss`) |
| `DIA(d)`, `MES(d)`, `ANO(d)` | partes de uma data, como número |
| `ANTES(a;b)`, `DEPOIS(a;b)`, `DATAIGUAL(a;b)` | compara datas; devolve `VERDADEIRO`/`FALSO` |
| `DIASENTRE(a;b)` | dias entre duas datas |
| `TEXTOPARANUMERO(t)` | texto do campo em número, para comparar com `<` e `>` |
| `QUERYEXECUTE('consulta';'campo=coluna, ...')` | roda uma consulta do formulário e preenche campos (o lado esquerdo é o identificador do item) |

Operações de `ACAOGRUPO` / `ACAOITEMGRAFICO`, sempre pelo nome: `Habilitar`, `Desabilitar`, `Requerido`,
`Não requerido`, `Exibir`, `Ocultar`, `Limpar` (o SE grava como códigos 1 a 7; escrever os números não
compila). Para esconder uma seção inteira:
`ACAOGRUPO('secX';'Desabilitar,Não requerido,Ocultar';'')` + `ACAOITEMGRAFICO('secX';'Ocultar';'')`.

### Padrões vistos em formulários reais

Num formulário grande de chamado operacional (cerca de 230 regras) aparecem:

- **Opções em cascata**: cada opção (rádio) tem uma regra de clique que bloqueia o grupo anterior, limpa as
  opções concorrentes e exibe só o grupo seguinte (`ACAOGRUPO` + `ACAO` com a lista de campos a limpar).
- **Lista que define o resto**: a regra `alterar` da lista lê o código escolhido com `VALORLISTA` e preenche
  campos auxiliares (categoria, tipo) que outras regras usam.

- **Comportamento por etapa**: uma regra `carregar` lê `ATIVIDADE('Identificador')` e, para cada etapa, mostra a seção
  daquela etapa, bloqueia as anteriores e define os obrigatórios. Cada seção recebe o estado completo:
  `ACAOGRUPO('secX';'Habilitar,Exibir';'')` (etapa atual), `'Desabilitar,Não requerido,Exibir'` (anteriores),
  `'Desabilitar,Ocultar'` (seguintes), sempre com o `ACAOITEMGRAFICO` correspondente. É o que a matriz gera.
- **Preencher uma vez**: `v = VALORCAMPO(...)` + `SE(v = '')` antes de preencher número, data de abertura ou
  código do formulário, para não sobrescrever ao reabrir.
- **Validar data**: `hj = HOJE()`, `d = VALORCAMPO(...)`, `r = ANTES(d;hj)`, `SE(r = VERDADEIRO)` →
  `ALERT` e limpa o campo (posição "limpar" do `ACAO`).
- **Data em texto**: `DIA`/`MES`/`ANO` de `HOJE()`, zero à esquerda com `SE(dia < 10) dia = '0' + dia`, e
  `dia + '/' + mes + '/' + ano`; a hora vem de `HORASERVIDOR()`.
- **Textos montados**: `+` junta campos, identificador da instância e usuário (`id + ' - ' + nome`); `'\n'`
  separa linhas num texto longo.
- **Botões ocultos como sub-rotinas**: lógica repetida fica na regra de clique de um botão oculto e é chamada
  com `EXECUTESCRIPT` a partir de outras regras.
- **Área auxiliar só para a TI**: o `carregar` oculta a seção auxiliar e chama um botão "Liberar edição". O
  clique do botão põe o usuário logado num campo, busca a área dele por uma consulta (`QUERYEXECUTE`, ou uma fonte
  de dados ligada ao botão), compara com os códigos das áreas e exibe e habilita a seção. É o que
  `auxiliary.visible_to` gera, mais simples: tudo no `carregar`, um campo só.
- **Aviso ao salvar**: a regra `salvar` confere combinações de campos e avisa o usuário.

### Ler e regravar uma regra que já existe

O SE guarda a fórmula já traduzida: códigos no lugar das funções, marcadores no lugar dos campos e números no
lugar de algumas opções. O MCP mostra esse texto legível (por exemplo nas regras do `se_document_form`), e esse
texto deve voltar ao `se_form_rule` sem mudar nada no SE. O que o compilador não reconhece volta como `PARÂMETRO INVÁLIDO: '<valor>' Linha - N`. Ao limpar
as regras de um formulário real (dezembro de 2026) apareceram três formas que o SE grava e o compilador não aceita
de volta. A conferência foi pelo `txformula` exportado antes e depois de cada gravação:

| Gravado no SE | Texto lido | Conferido |
|---|---|---|
| `HABILITARACAOGRID('idGrid';'1,2,3')`, `DESABILITARACAOGRID(...)` | os nomes: 1 = `Incluir`, 2 = `Alterar`, 3 = `Excluir` | regravar com os nomes deixou no SE os mesmos números de antes |
| `EXECUTESCRIPT('idBotao';'4')` | `'Clique'` | gravar `'Clique'` guarda 4; os outros números de evento não foram conferidos e ficam como estão |
| coluna com o item de uma opção (rádio) | só a coluna, com um aviso na linha de cima | a coluna sozinha compila; o SE passa a guardar só a coluna |

**Opção gravada com o item.** Quando a coluna de uma opção é escolhida no editor do SE, ele guarda a coluna e o
item da opção, em qualquer posição do `ACAO` (habilitar, limpar, preencher...). No compilado aparece como
`<oid da coluna>:<oid do item>`. Lido ao pé da letra, o texto sai `'coluna:coluna'`, e o compilador recusa. Não
se achou como escrever o item no texto. Por isso o MCP escreve só a coluna e avisa na linha de cima:

```text
     // sesuite-mcp: abaixo, o SE guardava coluna:item da opção (11111w1w11, de outra revisão do formulário); o texto aceita só a coluna (sesuite://regras)
     x = ACAO('';'';'';'';'';'';'';'';'rbsim';resp)
```

- A coluna sozinha compila e foi gravada assim no formulário real, mas o SE passa a guardar a coluna sem o item.
  O efeito na tela não foi conferido.
- No formulário real os itens eram de revisões antigas e não existiam mais na revisão atual. Se o item é da
  revisão atual, o aviso mostra o rótulo da opção.
- Ali cada opção tinha a sua coluna, então a coluna já diz qual é a opção. Quando a coluna tem várias opções (o
  grupo do `se_build_form`: uma coluna, opções 1, 2, 3...), o aviso diz quantas: confira o efeito.
- Não foi testado escrever `'coluna:idDoItem'` com o identificador do item: os itens vistos não tinham
  identificador.
- O aviso não cita a coluna, para quem procura a coluna nas regras achar a instrução. Ele pode ficar na regra
  regravada (é um comentário) ou sair.

## Decisões automáticas no processo

As decisões de `se_build_process` (e o `when` de `set_branch`/`add_branch` no `se_patch_process`) usam as
condições das regras, com a mesma validação, sobre os campos do formulário do processo: o campo é achado do mesmo
jeito (rótulo repetido é erro: use o identificador da coluna) e valem as regras de opção, `true`/`false` e listas
acima. A fórmula vai dentro do `.procx` e o import do SE liga os campos ao formulário do ambiente.

A decisão roda no motor do workflow, entre as etapas; o que ela grava em cada operador:

| Operador | Regra de formulário | Decisão do processo |
|---|---|---|
| `equals` / `not_equals` | `v = 'x'` / `v <> 'x'` | o mesmo |
| `in` / `not_in` | `v = 'a' OU v = 'b'` / `v <> 'a' E v <> 'b'` | o mesmo |
| `empty` | `v = NULO OU v = ''` | `v = ''` (o JavaScript também trata `'null'`) |
| `checked` | `v = 'true'` | `v = VERDADEIRO` (o JavaScript aceita `'1'` e `'true'`) |
| `gt` / `lt` | `TEXTOPARANUMERO(v) > n` | número convertido no JavaScript (`1500.00` do banco ou `1.500,00` da tela) |
| `before` / `after` | `ANTES` / `DEPOIS` | recusado: o motor não compara datas; marque um campo por regra e decida por ele |
| `step` | `ATIVIDADE('Identificador')` | recusado: a decisão não fica em nenhuma etapa |
| `all` / `any` | `E` / `OU` | o mesmo |

Em `gt`/`lt`, campo vazio nunca passa.
