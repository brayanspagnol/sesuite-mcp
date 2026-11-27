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
| `{"step": "Triagem"}` ou `{"step": ["A", "B"]}` | etapa atual do workflow |
| `{"all": [...]}` / `{"any": [...]}` | todas / alguma das condições |

`step` compara com o identificador da atividade. Nos processos gerados por `se_build_process` o identificador
é o próprio nome da etapa.

### Ações (`then` / `else`)

| Ação | Alvo | Efeito |
|---|---|---|
| `enable` / `disable` | campos ou seções | libera / bloqueia edição |
| `require` / `optional` | campos ou seções | obrigatório / opcional |
| `show` / `hide` | campos, seções ou botões | exibe / oculta (ocultar também tira a obrigatoriedade) |
| `clear` | campos ou seções | limpa o valor |
| `fill` | `{"Campo": valor}` | preenche: texto, `{"field": "Outro"}` ou `{"from": ...}` |
| `text` | `{"idDoRotulo": valor}` | troca o texto (ou HTML) de um rótulo |
| `alert` | mensagem | mostra um aviso |
| `run` | botões | executa a regra de clique do botão (sub-rotina) |
| `theme` | `true` | aplica o tema visual (legendas e botões azuis); veja [DESIGN.md](DESIGN.md) |

Valores de `from`: `usuario` (nome do usuário logado), `usuario_login`, `iniciador` (nome), `iniciador_login`,
`etapa` (identificador da etapa atual), `etapa_nome`, `instancia` (identificador da instância),
`titulo` (título da instância) e `hoje`.

A regra `salvar` roda antes de gravar, mas o SE ignora o resultado dela no workflow: serve para preencher
campos ou avisar, não para impedir. Para impedir que a etapa avance sem um dado, torne o campo obrigatório
(`require`), por exemplo numa regra `alterar` ou `carregar` condicionada.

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
- datas são preenchidas como texto `'AAAA-MM-DD'`;
- funções não podem ser aninhadas (`ANO(HOJE())` não compila): use variáveis intermediárias;
- algumas funções recebem o **nome** da opção, não o número (o número compila no editor, mas quebra o
  compilador do servidor): `ATIVIDADE('Identificador')`, `INICIADOR('Login')`, operações de seção por nome.

### Funções mais usadas

| Função | Uso |
|---|---|
| `VALORCAMPO('tabela';'coluna')` | valor de um campo |
| `VALORLISTA('tabela';'relacionamento';'coluna')` | valor escolhido numa lista |
| `ACAO(hab; desab; obrig; opcional; exibir; ocultar; limpar; recarregar; preencher; valores...)` | ação em campos; cada posição recebe colunas separadas por vírgula |
| `ACAOGRUPO('idSecao';'ops';'')` | ação em todos os campos de uma seção |
| `ACAOITEMGRAFICO('id';'ops';valor)` | ação no item gráfico (seção, botão, rótulo); com valor, troca o texto |
| `EXECUTESCRIPT('idBotao';'Clique')` | executa a regra de clique de um botão |
| `ATIVIDADE('Identificador')` ou `('Nome')` | etapa atual |
| `USUARIOLOGADO('Login'\|'Matrícula'\|'Nome'\|'Código')` | usuário logado |
| `INICIADOR('Login'\|'Matrícula'\|'Nome')`, `SOLICITANTE(...)` | iniciador, solicitante |
| `IDENTIFICADORSESUITE()`, `TITULOPROCESSO()` | identificador e título da instância |
| `ALERT('msg')`, `CONFIRM('msg')` | mensagens |
| `QUERYEXECUTE('consulta';'campo=coluna, ...')` | roda uma consulta do formulário e preenche campos |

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
  daquela etapa, bloqueia as anteriores e define os obrigatórios.
- **Botões ocultos como sub-rotinas**: lógica repetida fica na regra de clique de um botão oculto e é chamada
  com `EXECUTESCRIPT` a partir de outras regras.
- **Aviso ao salvar**: a regra `salvar` confere combinações de campos e avisa o usuário.

## Decisões automáticas no processo

As decisões de `se_build_process` usam as mesmas condições (`equals`, `not_equals`, `in`, `not_in`, `empty`,
`checked`, `all`, `any`) sobre os campos do formulário do processo. A fórmula vai dentro do `.procx` e o
import do SE liga os campos ao formulário do ambiente.
