# Design de formulários

O `se_build_form` gera formulários no padrão visual dos formulários grandes do SE Suite (chamados, solicitações
com dezenas de campos e regras). As medidas abaixo foram tiradas de formulários reais e conferidas na tela de
execução.

## Estrutura da tela

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ [logo]          Título do formulário                     ┌ Nº ────────┐  │
│                                                          │ Data  [📅] │  │
│                                                          └ Hora ──────┘  │
└──────────────────────────────────────────────────────────────────────────┘
┌ Solicitante ─────────────────────────────────────────────────────────────┐
│ Nome do solicitante *            Telefone          Área                  │
│ [______________________]         [__________]      [__________]          │
│ ☐ Abrir para outra pessoa  Informe quem é o solicitante [____________]   │
└──────────────────────────────────────────────────────────────────────────┘
┌ Ocorrência ──────────────────────────────────────────────────────────────┐
│ Selecione a categoria em que melhor se encaixa o seu chamado:            │
│ Categoria  ○ Entrega   ○ Assistência técnica   ○ Frota                   │
│ ┌ Entrega ──────────┐ ┌ Assistência técnica ┐ ┌ Frota ─────────────┐     │
│ │ ...               │ │ ...                 │ │ ...                │     │
│ └───────────────────┘ └─────────────────────┘ └────────────────────┘     │
└──────────────────────────────────────────────────────────────────────────┘
```

- **Cabeçalho**: o logo vem do formulário-modelo (item de imagem ligado ao arquivo-modelo do ambiente), o título
  fica centralizado e os campos de `header_fields` (número, data, status) ficam num quadro à direita: até 2
  empilhados, mais que isso em pares. Ids reservados: `secCabecalho`, `secDadosCabecalho`, `lblTitulo`,
  `secAuxiliar`, `cssTema`.
- **Seções**: um quadro com título por assunto, na largura toda (900 px por padrão, `width` de 600 a 1400).
- **Grade de 12 colunas**: os campos entram da esquerda para a direita e quebram a linha quando não cabem.
  Cada linha tem 40 px (rótulo + caixa) e 10 px de espaço. A linha sempre fecha as 12 colunas: texto,
  texto longo, opções, nota e subgrupo crescem para ocupar a sobra; número, data e caixa de seleção não. Data
  tem no mínimo 125 px.
- **Subgrupos** (`type: "group"`): quadros dentro da seção, lado a lado conforme o `size`; os da mesma linha
  ficam com a mesma altura.
- **Área auxiliar**: campos com `"hidden": true` vão para um quadro oculto à direita da área visível, como nos
  formulários reais (campos de apoio das regras). Ali também fica o botão `cssTema`, portador do tema visual.

## Tamanhos

| `size` | Colunas | Uso típico |
|---|---|---|
| `xs` | 2 | código, número, CEP, data |
| `s` | 3 | telefone, área, botão |
| `m` | 4 | texto comum (padrão) |
| `l` | 6 | nome, rua |
| `xl` | 8 | descrição curta |
| `full` | 12 | texto longo, opções, nota, subgrupo |

Sem `size`, o tamanho vem do assunto do rótulo (vale a primeira palavra-chave: "Código do cliente" é um
código): CEP, UF, número, código, ramal, placa, km → `xs`; telefone, CPF/CNPJ, valor, matrícula, pedido, cidade,
bairro, área, status → `s`; nome, e-mail, rua, endereço, responsável, cliente, produto → `l`; o resto → `m`.
Outros tipos: número 2, data 2, hora 2, caixa de seleção 3, botão 2, texto longo, opções, nota e subgrupo 12. Se o rótulo não cabe, o campo ganha colunas até caber (o SE corta rótulos com reticências).
`"newline": true` força o campo a começar uma linha nova.

## O que o SE faz diferente do que o desenho sugere

- **Data**: os botões de calendário e de limpar ficam *fora* da caixa (cerca de 36 px à direita). O layout já
  desconta esse espaço da largura do campo.
- **Hora**: o SE desenha a caixa com largura própria; o layout usa 70 px.
- **Rótulos soltos** (título, notas, legenda das opções) usam a fonte gravada no item: o título sai com 20 px e
  o resto com 12 px. Sem isso, herdam a fonte do modelo, que costuma ser grande.
- **Seções e subgrupos são geométricos**: as regras de seção (`ACAOGRUPO`) agem sobre os campos que estão
  *dentro do retângulo* do quadro. Por isso não sobreponha blocos para mostrar um de cada vez: os campos se
  misturam. Para blocos exclusivos, deixe-os lado a lado e habilite o escolhido e desabilite os outros, como no
  exemplo abaixo.
- **Ocultar deixa espaço vazio**: o SE não reorganiza a tela. Oculte seções inteiras (que ficam no fim, como
  "Tratativa") e prefira desabilitar blocos no meio do formulário.

## Grade (linhas de uma tabela filha)

Para várias linhas do mesmo tipo (itens, parcelas, participantes), use `type: "grid"`. A grade mostra os
registros de uma tabela filha. Cada linha é incluída e editada no **subformulário**, um formulário comum cuja
tabela principal é a filha, que o SE abre em janela própria pelos botões da grade.

1. Crie o subformulário com `se_build_form` + `se_import_form` (tabela nova, por exemplo `itenscompra`). Faça um
   formulário curto, de uma seção, com 600 a 700 px de largura (`width`) e os campos na ordem das colunas.
   Libere com `se_release_form`.
2. No formulário principal:

```json
{"id": "itens", "label": "Itens da solicitação", "type": "grid", "table": "itenscompra",
 "columns": ["descricao", {"id": "quantidade", "title": "Qtde", "width": 80},
             {"id": "valor", "title": "Valor (R$)", "width": 110}], "height": 220}
```

O `se_import_form` liga a tabela e as colunas pelo identificador e acha o subformulário, que precisa ser o único
formulário da tabela. Ele também cria o relacionamento na tabela filha (`rel` + id da grade) e grava as
colunas. Coluna sem `title` usa o rótulo da coluna no SE. Coluna sem `width` divide o que sobra da largura.

| Medida | Recomendado | Nas grades reais |
|---|---|---|
| Colunas | 3 a 6, as que identificam e somam a linha | 4 a 7; algumas com 16, com rolagem lateral |
| Largura | a da seção, numa linha própria; colunas somando a largura da grade | 735–975 px; colunas quase sempre em 100 px, com faixa vazia à direita |
| Coluna | número/quantidade 70–100 px, data/valor 90–120, descrição com o resto | 20–300 px |
| Título de coluna | até ~15 caracteres, com a unidade ("Valor (R$)") | mediana 12–15; até 37, cortado |
| Altura | 200–260 px (6 a 8 linhas à vista) | 200–280 px |

- **Ações de linha** são as do SE: Novo, Editar (ou duplo clique), Excluir e Exportar planilha. Não crie
  botões de linha no formulário.
- **Números:** o SE não alinha coluna por coluna, e o tema do formulário não entra na grade (quadro próprio
  do SE). Para os valores lerem bem: coluna estreita, unidade no título e casas decimais (`decimals`) no campo do
  subformulário.
- **Na execução**, `se_execute_step` inclui linhas com
  `{"Itens da solicitação": [{"Descrição": "Caneta", "Quantidade": 20}, ...]}`, usando os rótulos do
  subformulário. As linhas são gravadas antes da etapa.
- **Evite:** a mesma informação em grade e em texto longo; grade em subgrupo estreito; mais colunas do que cabem;
  coluna de código sem a descrição; campos auxiliares repetidos na grade (os de apoio ficam na área auxiliar do
  subformulário).
- `se_patch_form` inclui grade (`add`) num formulário existente. Coluna que é lista dentro da grade ainda não é
  suportada.

## Tema visual

O tema segue a skill de design (`src/sesuite_mcp/skill_design/SKILL.md`, recurso `sesuite://design-visual`):
formulário como documento de trabalho, cores da marca e nada de visual genérico (faixa lateral colorida,
gradiente, cor fora da marca, sombra pesada, maiúsculas gritando). As cores vêm do logo:

```python
se_build_form(..., theme={"brand": "#007067", "accent": "#71bf44"})
```

e a regra

```json
{"on": "carregar", "then": {"theme": true}}
```

injeta o CSS no botão oculto `cssTema`: títulos de seção na cor da marca com um fio fino embaixo, fio de 2 px
sob o cabeçalho, campos só leitura em cinza, o campo `status` como selo, anel de foco visível e botões na cor da
marca. Os tons são derivados da cor da marca com contraste AA. Sem cores, o tema sai no azul padrão; num
formulário exportado do SE (que não guarda as cores), passe-as na regra: `{"theme": {"brand": "#hex"}}`.

## Propriedades dos campos

Todas vistas em formulários reais e aceitas pelo import:

| Propriedade | Efeito |
|---|---|
| `"readonly": true` | Campo só leitura (use nos preenchidos por regra: número, datas automáticas, histórico) |
| `"help": "texto"` | Dica, mostrada como ícone ao lado do rótulo |
| `"default": ...` | Valor inicial (texto, número, caixa de seleção, opção pelo texto); data e hora pedem regra |
| `"decimals": 1-6` | Número com casas decimais |
| `"options_columns": n` | Opções distribuídas em n colunas (sem isso, em linha quando cabem) |
| `"font": 10-36` | Fonte de uma nota (título de bloco) |

Não existem no formato do SE, por isso ficam de fora: tamanho máximo do texto, rótulo à esquerda, máscara e
cor por seção (só por CSS).

## Exemplo completo (padrão "chamado operacional")

```json
{
 "header_fields": [
  {"id": "numsolicitacao", "label": "Nº da solicitação", "readonly": true},
  {"id": "dtabertura", "label": "Data de abertura", "type": "date", "readonly": true},
  {"id": "status", "label": "Status", "readonly": true}
 ],
 "sections": [
  {"title": "Solicitante", "fields": [
    {"id": "nome", "label": "Nome do solicitante", "required": true, "size": "l"},
    {"id": "telefone", "label": "Telefone / Ramal", "size": "s"},
    {"id": "area", "label": "Área", "size": "s"},
    {"id": "outrosolicitante", "label": "Abrir para outra pessoa", "type": "checkbox", "newline": true},
    {"id": "solicitante", "label": "Informe quem é o solicitante", "size": "l"}
  ]},
  {"title": "Ocorrência", "fields": [
    {"type": "note", "text": "Selecione a categoria em que melhor se encaixa o seu chamado:"},
    {"id": "categoria", "label": "Categoria", "type": "radio", "required": true,
     "options": ["Entrega", "Assistência técnica", "Frota"]},
    {"type": "group", "id": "grpEntrega", "title": "Entrega", "size": 4, "fields": [
      {"id": "tipoentrega", "label": "Problema", "type": "radio",
       "options": ["Não realizada", "Produto avariado", "Produto faltando", "Fora de rota"]},
      {"id": "pedido", "label": "Pedido de venda", "size": 12}]},
    {"type": "group", "id": "grpAssistencia", "title": "Assistência técnica", "size": 4, "fields": [
      {"id": "ordemservico", "label": "Ordem de serviço", "size": 12}]},
    {"type": "group", "id": "grpFrota", "title": "Frota", "size": 4, "fields": [
      {"id": "placa", "label": "Placa", "size": 6},
      {"id": "km", "label": "Km", "type": "number", "size": 6}]}
  ]},
  {"title": "Tratativa", "fields": [
    {"id": "responsavel", "label": "Responsável"},
    {"id": "prazo", "label": "Prazo", "type": "date"},
    {"id": "tratativa", "label": "Tratativa realizada", "type": "textarea", "height": 100},
    {"id": "auxcategoria", "label": "Categoria (auxiliar)", "hidden": true}
  ]}
 ]
}
```

Regras que completam o exemplo (`se_form_rules`):

```json
[
 {"on": "carregar", "then": {"theme": true, "fill": {"status": {"from": "etapa_nome"}},
                             "fill_once": {"numsolicitacao": {"from": "instancia"}, "dtabertura": {"from": "hoje"}}}},
 {"on": "carregar", "when": {"step": "Abertura"}, "then": {"hide": ["secTratativa"]}},
 {"on": "alterar", "field": "categoria", "when": {"field": "categoria", "equals": "Frota"},
  "then": {"enable": ["grpFrota"]}, "else": {"disable": ["grpFrota"]}}
]
```

## Fluxo de trabalho

1. `se_build_form` gera o `.seform`.
2. `se_preview_form` desenha o layout em HTML, sem tocar no SE; ajuste `size`, `newline` e grupos até ficar bom.
3. `se_import_form` cria o formulário uma vez.
4. Para refinar depois, gere de novo com os mesmos identificadores e use `se_update_form_layout`: posição,
   tamanho e fonte são gravados pelo designer do próprio SE no **mesmo** formulário, sem criar outro.
