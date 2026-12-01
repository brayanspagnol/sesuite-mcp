---
name: sesuite-form-design
description: Use ao desenhar, revisar ou dar acabamento visual a um formulário do SE Suite gerado com o sesuite-mcp (se_build_form, se_preview_form, regra de tema). Define a paleta a partir da cor da marca, as receitas de cabeçalho, seção de etapa, decisão, histórico, notas e grade, a lista do que não fazer (visual genérico de IA) e o checklist antes de importar.
---

# Design de formulários do SE Suite

Um formulário de workflow é ferramenta de trabalho: alguém o abre todo dia, preenche a sua etapa e segue em
frente. O bom design aqui some na tarefa. A pessoa precisa achar a etapa dela, ler o que já foi decidido e
saber o que falta preencher, sem enfeite disputando atenção. O padrão é um documento bem diagramado, com
papel timbrado da empresa, e não uma landing page.

## Limites do SE (o que dá e o que não dá)

- O layout é absoluto e vem só do spec (`sections`, `size`, `newline`, `group`). O CSS não move nada.
- O visual vem de uma regra: `{"on": "carregar", "then": {"theme": ...}}` troca o texto do botão oculto
  `cssTema` por um `<style>`. Não há JS próprio, e a fonte é a do SE (não troque `font-family`).
- O tema só usa seletores que existem na tela do SE: `fieldset` e `legend#fieldset_legend_<id>` (seções e
  grupos), `div#div_<id>` (itens), `.divlabel` (título e notas), `input.default`/`textarea.default`, `button`
  e `button nobr`. Não injete CSS próprio pela ação `text`: se faltar algo, amplie o tema em `rules.py`.
- Obrigatório, erro e mensagens são do próprio SE (asterisco, alerta). O tema não os recolore.

## Cor: da marca, com neutros sóbrios

1. **Pegue a cor do logo.** O `.seform` exportado só referencia o logo (item de imagem com `cdtemplatefile`),
   sem os bytes da imagem. Peça ao usuário o hex da marca ou o arquivo do logo, ou leia a cor na tela do SE.
   Do logo saem a cor principal, a mais escura e saturada (`brand`), e, se houver, uma segunda cor (`accent`).
   Se a cor não estiver confirmada, diga isso ao usuário. Não invente uma cor nem use o azul padrão como
   se fosse a marca.
2. **Os tons saem por regra** (`rules.theme_tokens`). Passe só 1 ou 2 cores; o resto é derivado:

| Token | Onde aparece | Regra |
|---|---|---|
| `brand` | botões, anel de foco, opção marcada | cor do logo, escurecida na mesma matiz até 4.5:1 com o branco |
| `brand_dark` | títulos de seção, hover do botão, texto do selo | mesma matiz, pelo menos 7.5:1 |
| `accent` | só o fio de 2 px sob o cabeçalho | segunda cor do logo; decorativa, não leva texto |
| `tint`, `tint_line` | fundo e borda do selo de status, fio do título de seção | marca a 8% e a 32% sobre o branco |
| `ink` | título do formulário, valores | cinza com um toque da matiz da marca, 13:1 |
| `ink_2` | rótulos, notas, títulos de subgrupo | 7.5:1 |
| `muted` | texto de botão desabilitado | 4.6:1 |
| `field` | borda de campo editável | 3:1 (borda de controle, WCAG 1.4.11) |
| `line`, `surface` | fios, campo só leitura, fundo desabilitado | quase branco, mesma matiz |

   Qualquer token pode ser trocado no dict da regra; texto abaixo de 4.5:1 ou borda de campo abaixo de 3:1
   é recusado. Uma marca clara (amarelo, verde-limão) vira `brand` mais escura e continua como `accent`.
3. **A cor aparece em até cinco lugares**: título de seção, botão, foco, selo de status e fio do cabeçalho.
   Todo o resto é neutro. Cor nenhuma fora da matiz da marca, exceto o vermelho de obrigatório do próprio SE.

## Tipografia e forma

- Hierarquia por tamanho e peso, sempre com a fonte do SE: título 20 px semibold (`ink`), seção 14 px
  semibold (`brand_dark`), subgrupo 12 px semibold (`ink_2`), rótulo e nota 12 px regular (`ink_2`).
- Caixa de frase em tudo ("Dados do solicitante", não "DADOS DO SOLICITANTE"), sem espaçamento entre letras
  e sem dois-pontos no fim do rótulo.
- Um raio só, 3 px, em campo, selo, botão e quadro. Sem sombra.
- Seção é aberta: título com um fio fino embaixo, separada da próxima pelo espaço. Nada de caixa com
  sombra em volta de cada seção.

## Receitas

**Cabeçalho.** Logo (vem do modelo), título e quadro de dados. O título é o nome do processo, curto
(cabe em 2 linhas), sem "Formulário de". No quadro, `header_fields` só leitura: número, data de abertura e
`status` (vira selo; preencha no `carregar` com `{"from": "etapa_nome"}`). O fio sob o cabeçalho é o único
"timbre" da página.

```json
"header_fields": [{"id": "numero", "label": "Nº", "readonly": true},
                  {"id": "dtabertura", "label": "Abertura", "type": "date", "readonly": true},
                  {"id": "status", "label": "Status", "readonly": true}]
```

**Seção de etapa.** Uma por etapa, na ordem do processo, com o nome da etapa ("Triagem", "Execução"). Comece
pelo que a etapa decide e depois os detalhes. O que é preenchido por regra (responsável, datas, número) fica
`readonly`. Seção que aparece só no fim do processo vai para o fim (ocultar deixa buraco).

**Bloco de decisão.** Na seção da etapa que decide: `radio` com o resultado escrito por extenso
("Aprovado", "Devolvido para ajuste"), `options_columns: 1`, e ao lado (`size`) o texto longo de
justificativa. A regra `alterar` torna a justificativa obrigatória no resultado negativo. Uma nota de uma
frase diz para onde cada opção leva. As opções não ganham cor: o texto diz o resultado.

**Histórico.** `textarea` só leitura, largura toda, logo depois da primeira seção ou no fim, preenchido por
`append` no `salvar`, uma linha por evento: data e hora, etapa, usuário e o que aconteceu.

**Notas de instrução.** `note` de uma frase, no imperativo e específica ("Estime em horas úteis; cards
urgentes pulam a triagem"), logo antes do bloco a que se refere. Nota não é enfeite nem repete o rótulo. Para
dividir uma seção longa, prefira subgrupos (`group` com título) a notas com fonte grande.

**Status.** O estado do processo é texto no selo (`status`), nunca só cor.

**Grade (linhas de uma tabela filha).** Use quando a solicitação tem várias linhas do mesmo tipo (itens,
parcelas, participantes). Uma linha só, ou opções fixas, são campos comuns. A grade mostra o bastante para
reconhecer a linha. Cada linha é editada no subformulário, uma janela do SE com os campos dela. Por isso:
- **Colunas:** de 3 a 6, as que identificam e somam a linha (descrição, quantidade, valor). O resto fica só
  no subformulário. Mais colunas que a largura gera rolagem lateral; isso acontece nas grades reais com mais
  de 10 colunas.
- **Largura:** a grade ocupa a largura da seção, numa linha própria. As colunas preenchem a grade sem sobra:
  número e quantidade de 70 a 100 px, data e valor de 90 a 120 px, e a descrição fica com o resto (omita
  `width` nela). Não deixe tudo em 100 px, o padrão do SE, que deixa uma faixa vazia à direita.
- **Rótulos:** o título da grade diz o que é cada linha, no plural ("Itens da solicitação"), sem "Grade de".
  Os títulos de coluna são curtos (até ~15 caracteres), em caixa de frase, com a unidade quando houver
  ("Valor (R$)", "Qtde"). Título omitido usa o rótulo da coluna no SE, que pode ser longo; encurte-o no
  `title`.
- **Números e valores:** o SE não alinha coluna por coluna, e o tema do formulário não entra na grade, que é
  um quadro próprio do SE. Para os números lerem bem: coluna estreita, unidade no título, e casas decimais
  definidas no campo do subformulário (`decimals`), para todos os valores saírem no mesmo formato.
- **Altura:** de 200 a 260 px (6 a 8 linhas à vista). Mais que isso empurra o resto da etapa para baixo.
- **Ações de linha:** são as do SE: Novo, Editar (ou duplo clique), Excluir e Exportar planilha. Não crie
  botões de linha no formulário.
- **Subformulário:** formulário curto, de uma seção, na ordem das colunas da grade, com obrigatórios só no
  que a linha precisa ter. Largura de 600 a 700 px, porque abre como janela. O título diz o que é uma
  linha, no singular ("Item da solicitação"). Campos de apoio das regras dele ficam na área auxiliar dele;
  não repita campos auxiliares na grade.
- **Evite:** a mesma informação em grade e em texto longo; grade dentro de subgrupo estreito, lado a lado;
  coluna só com código sem a descrição; total digitado à mão quando dá para somar.

**Área auxiliar (bastidor das regras).** Fica à direita da área visível e oculta na execução. Com
`auxiliary.visible_to`, só a área configurada (TI) a vê, ao lado do formulário, sem mexer no layout de
quem preenche. Ela não é uma tela para o usuário, então:
- Só entra o que uma regra usa: códigos, chaves de busca, marcadores e botões que executam regra. Nada que
  o usuário precise ver ou preencher, e nenhum campo repetido da tela (rótulo igual é recusado).
- Os rótulos explicam a função para quem mantém: "Código do cliente (auxiliar)", "Recalcular prazo". O botão
  começa com o verbo do que a regra faz. Campo de apoio preenchido por regra fica `readonly`.
- Na ordem em que as regras usam, sem `size`: o MCP arruma a área num quadro estreito (320 px). Sem notas, subgrupos,
  cor própria ou tema diferente: o tema do formulário já vale ali. O botão `cssTema` continua oculto mesmo para a TI.
- Se a área fica visível para a TI, não deixe nela nada que quebre o processo quando clicado fora de hora:
  botão que avança etapa ou limpa dados não é auxiliar.

## Não faça (marcas de visual genérico de IA)

| Não | No lugar |
|---|---|
| Faixa ou coluna lateral colorida (borda esquerda grossa em seção, nota ou bloco; sidebar) | título com fio fino embaixo; agrupamento por espaço |
| Título de seção em faixa ou pílula colorida com texto branco | texto `brand_dark` sobre branco |
| Gradiente, brilho, glow, fundo da página tingido | cores chapadas; fundo branco |
| Roxo, azul neon ou qualquer cor fora da marca | matiz da marca e neutros dela |
| Sombras pesadas, cartões flutuando, caixa com sombra em cada seção | seções abertas, fio e espaço |
| Cantos muito arredondados, campo ou selo em pílula | 3 px em tudo |
| Emoji, ícones decorativos | texto; só os ícones do próprio SE (ajuda, calendário) |
| Maiúsculas gritando, letras espaçadas | caixa de frase |
| Excesso de cor: cada seção de uma cor, opções coloridas, todo texto na cor da marca | cor só nos cinco lugares acima |
| Cor como único sinal (verde = aprovado) | o texto diz; cor só reforça |
| Foco removido, ou foco vermelho (parece erro) | anel de 2 px na cor da marca |
| Texto de enchimento ("Preencha os campos abaixo para prosseguir"), exclamações | instrução específica ou nada |

## Como aplicar

1. Gere com a cor da marca: `se_build_form(..., theme={"brand": "#0b5d7a", "accent": "#7fb2c4"})`. As cores
   ficam gravadas no rótulo do botão `cssTema` ("Tema #0b5d7a #7fb2c4").
2. Regra de tema (sempre, no `carregar`): `{"on": "carregar", "then": {"theme": true}}` usa as cores
   gravadas. Em um formulário já importado sem as cores, ou para trocar um token, passe o dict:
   `{"theme": {"brand": "#0b5d7a", "accent": "#7fb2c4"}}`. Sem cor nenhuma, o tema sai no azul padrão.
3. `se_preview_form` desenha com as mesmas cores do rótulo. Olhe a prévia antes de importar e, depois de
   importar, confira na tela real do SE.

## Checklist antes de importar

- [ ] A prévia (`se_preview_form`) foi aberta e olhada inteira.
- [ ] `brand` veio do logo ou do usuário. Se não estiver confirmada, isso foi dito ao usuário.
- [ ] Nenhum item da tabela "Não faça"; a cor aparece só nos cinco lugares.
- [ ] Rótulos inteiros (sem reticências), em caixa de frase, sem dois-pontos.
- [ ] Seções na ordem do processo; as ocultas no fim; nenhuma linha com buraco no meio.
- [ ] Campos preenchidos por regra estão `readonly`; obrigatórios só os da etapa.
- [ ] Decisão: o resultado vem escrito, e a justificativa é obrigatória no negativo.
- [ ] Notas: uma frase, específicas, antes do bloco.
- [ ] Grade: de 3 a 6 colunas que somam a largura da grade, títulos curtos com unidade, altura de 200 a 260 px
      e subformulário curto de uma seção.
- [ ] Área auxiliar só com o que as regras usam, sem rótulo repetido da tela; `auxiliary.visible_to` com o ID da
      área de TI quando alguém precisa conferir ou clicar nos botões auxiliares.
- [ ] Na tela real: título de seção com fio, anel de foco ao navegar com Tab, selo de status legível,
      botão desabilitado distinguível (não só mais claro).
