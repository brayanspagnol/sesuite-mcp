<div align="center">

<img src="assets/logo.svg" width="112" alt="sesuite-mcp">

# sesuite-mcp

**Português** · [English](README.en.md) · [Español](README.es.md)

**Servidor MCP para criar formulários, processos e workflows no SoftExpert SE Suite a partir de um agente de IA.**

[![Release](https://img.shields.io/github/v/release/brayanspagnol/sesuite-mcp?label=release)](https://github.com/brayanspagnol/sesuite-mcp/releases)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-2ea44f.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg?logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-servidor-4338ca.svg)](https://modelcontextprotocol.io)
[![Plataformas](https://img.shields.io/badge/plataformas-Linux%20%7C%20macOS%20%7C%20Windows-0f766e.svg)](#instalação)
[![SE Suite](https://img.shields.io/badge/SE%20Suite-2.2.x-f59e0b.svg)](#compatibilidade)
[![Status](https://img.shields.io/badge/status-em%20desenvolvimento-orange.svg)](#roadmap)

[Recursos](#recursos) ·
[Como funciona](#como-funciona) ·
[Instalação](#instalação) ·
[Ferramentas](#ferramentas) ·
[Integração REST](#integração-rest-n8n-e-outros-serviços) ·
[Exemplo](#exemplo-um-chamado-completo) ·
[Roadmap](#roadmap)

</div>

---

Descreva o que você precisa em linguagem natural ("um processo de chamado com triagem, atendimento e
validação, com opção de devolver e cancelar") e o agente monta o formulário, o processo, publica no
SE Suite, inicia o workflow e documenta tudo.

## Recursos

- **Formulários**: gera tabela, campos e layout no padrão dos formulários grandes do SE (cabeçalho com logo,
  grade de 12 colunas, subgrupos, notas, área auxiliar oculta e tema visual), com prévia em HTML antes de
  importar e atualização do layout no mesmo formulário. Veja [docs/DESIGN.md](docs/DESIGN.md).
- **Processos**: etapas com vários botões (avançar, devolver, cancelar), retornos, decisões automáticas
  pelo valor dos campos, raias por equipe, executor escolhido no formulário e fins "Finalizado" ou
  "Cancelado", desenhados no padrão dos processos do SE (raias verticais, fluxos ortogonais, links para
  cancelar e devolver). Reimportar o mesmo identificador gera uma nova revisão do mesmo processo.
- **Guia do agente**: o servidor traz instruções, o prompt `planejar_processo` e os recursos `sesuite://guia`,
  `sesuite://regras` e `sesuite://design`, que levam o agente do pedido ao processo testado. No Claude Code o
  mesmo guia funciona como skill (veja abaixo).
- **Publicação**: importa e libera a revisão do processo, deixando pronto para uso.
- **Revisões**: abre uma revisão nova de formulário ou processo já homologado, muda campos (inclui, tira,
  renomeia, sem perder os dados da tabela), layout e regras na revisão e libera; os processos passam a usar
  a revisão nova do formulário sozinhos.
- **Regras de formulário**: descreva o comportamento em JSON (mostrar/ocultar seções, exigir, bloquear,
  preencher com usuário ou etapa, comportamento por etapa) e o MCP gera a fórmula do SE, validada e gravada
  pelo compilador do próprio SE. Veja [docs/REGRAS.md](docs/REGRAS.md).
- **Workflow**: inicia instâncias, lista tarefas, executa etapas e preenche o formulário pelos rótulos dos campos.
- **Design**: skill própria para formulários do SE (`src/sesuite_mcp/skill_design`), menos genérica: cores da
  marca, seções abertas com fio fino, sem faixa lateral colorida nem gradiente, contraste AA.
- **Documentação**: transforma qualquer processo ou formulário exportado em Markdown.
- **Login de verdade**: você entra pelo navegador (SSO e MFA funcionam); o MCP nunca vê senha nem cookie.

## Como funciona

```mermaid
flowchart LR
    A[Agente de IA<br/>Claude, Cursor...] -- MCP --> B[sesuite-mcp]
    B -- abre e controla --> C[Navegador do MCP<br/>perfil próprio]
    U([Você]) -- faz login --> C
    C -- chamadas HTTP<br/>dentro da sessão --> D[(SE Suite)]
    B -- gera --> E[.seform / .procx]
    E -- import --> D
```

- O MCP abre uma janela própria do navegador e você faz login nela uma vez. A sessão fica salva no perfil
  do MCP e é mantida ativa enquanto ele estiver aberto.
- Toda chamada ao SE Suite roda dentro dessa página, com a sua permissão de usuário. O MCP trabalha numa janela
  só: nenhuma aba ou janela extra abre ou pisca (requisições HTTP; o designer e a liberação de formulário usam a
  tela do SE num iframe invisível), e a janela pode ficar em segundo plano.
- Formulários e processos são gerados nos formatos nativos de export do SE Suite (`.seform` e `.procx`), a
  partir de um **modelo exportado do seu próprio ambiente**, porque ele carrega configurações que variam de
  empresa para empresa (categoria de tabela, tipo de processo, calendário, situações).

## Instalação

Requisitos: Python 3.11+, [uv](https://docs.astral.sh/uv/) e um navegador baseado em Chromium
(Chrome, Edge ou Brave).

```bash
git clone https://github.com/brayanspagnol/sesuite-mcp.git
cd sesuite-mcp
uv sync
```

<details open>
<summary><b>Claude Code</b></summary>

```bash
claude mcp add sesuite \
  -e SESUITE_URL=https://se.suaempresa.com.br \
  -- uv --directory /caminho/sesuite-mcp run sesuite-mcp
```
</details>

<details>
<summary><b>Claude Desktop / Cursor</b></summary>

```json
{
  "mcpServers": {
    "sesuite": {
      "command": "uv",
      "args": ["--directory", "/caminho/sesuite-mcp", "run", "sesuite-mcp"],
      "env": { "SESUITE_URL": "https://se.suaempresa.com.br" }
    }
  }
}
```
</details>

### Skill para o Claude Code (opcional)

O guia do agente e o guia de design visual também são skills. Para usar no Claude Code:

```bash
ln -s /caminho/sesuite-mcp/src/sesuite_mcp/skill ~/.claude/skills/sesuite-mcp
ln -s /caminho/sesuite-mcp/src/sesuite_mcp/skill_design ~/.claude/skills/sesuite-form-design
```

Em outros clientes MCP, use o prompt `planejar_processo` e os recursos `sesuite://guia` e `sesuite://design-visual`.

### Configuração

| Variável | Obrigatória | Descrição |
|---|:---:|---|
| `SESUITE_URL` | ✅ | Endereço do SE Suite, sem barra no final |
| `SESUITE_BROWSER` | | Caminho do navegador (ex.: `/usr/bin/brave`, `C:\Program Files\...\msedge.exe`) |
| `SESUITE_BROWSER_CHANNEL` | | Canal do Playwright quando `SESUITE_BROWSER` não é usado (padrão `chrome`) |
| `SESUITE_PROFILE_DIR` | | Pasta do perfil do navegador do MCP (padrão `~/.cache/sesuite-mcp/profile`) |
| `SESUITE_DEBUG_PORT` | | Abre a janela com DevTools remoto nessa porta, para diagnóstico |

**Use um usuário próprio para o MCP.** O SE Suite normalmente aceita uma sessão por usuário: se a mesma pessoa
entrar no SE em outro navegador e confirmar "Usuário conectado. Deseja desconectar?", a sessão do MCP cai (e
vice-versa); com licença nominativa, o SE nem permite sessões simultâneas do mesmo usuário. Peça ao administrador
um usuário técnico (ex.: `mcp-sesuite`) com licença de acesso e só as permissões necessárias: modelagem de
formulários e processos, importar/exportar, liberar revisões, configurar a segurança do processo e, para testes,
iniciar e executar workflows. Faça login com ele na janela do MCP: o perfil do navegador do MCP é separado do seu
(`SESUITE_PROFILE_DIR`), então você continua usando o SE com o seu usuário no navegador do dia a dia, e tudo que o
MCP criar fica registrado em nome do usuário técnico. Alternativa: o administrador pode permitir mais de uma
conexão para o usuário ("Máx. de conexões" maior que 1 nos dados do usuário), se a licença permitir. Se a sessão
cair mesmo assim, chame `se_login`: a janela volta para a tela de login, sem reiniciar o servidor.

## Ferramentas

| Ferramenta | O que faz | Login |
|---|---|:---:|
| `se_login` | Abre o navegador (ou volta a janela ao login se a sessão caiu) e espera você entrar | — |
| `se_build_form` | Gera um formulário no padrão visual do SE (texto, número, texto longo, data, hora, caixa de seleção, opções, botão, nota, subgrupo) | |
| `se_preview_form` | Desenha o layout de um `.seform` em HTML, sem acessar o SE | |
| `se_preview_process` | Desenha um `.procx` (raias, etapas, decisões, links, fluxos) em HTML, sem acessar o SE | |
| `se_update_form_layout` | Aplica um layout novo ao mesmo formulário, pelo designer do SE | ✅ |
| `se_import_form` | Importa o formulário (novo, ou na revisão em edição de um existente) e salva o export | ✅ |
| `se_export_form` | Exporta um formulário existente pelo identificador | ✅ |
| `se_patch_form` | Altera campos de um formulário existente direto na revisão em edição (sem esvaziar nada), ou de um arquivo exportado | |
| `se_open_revision` | Abre uma revisão nova de formulário ou processo homologado | ✅ |
| `se_release_form` | Libera a revisão do formulário (e renomeia, se pedido) | ✅ |
| `se_find_instances` | Busca instâncias (em andamento ou encerradas) por processo, situação, título ou data | ✅ |
| `se_delete` | Exclui instância, processo, formulário ou fonte REST (para limpar testes) | ✅ |
| `se_process_security` | Lê a lista de segurança do processo (quem inicia, vê e altera) | ✅ |
| `se_set_process_security` | Grava a lista de segurança do processo a partir de entradas declarativas | ✅ |
| `se_modeling_access` | Diz se o usuário tem acesso à modelagem de processo e de formulário | ✅ |
| `se_rest_sources` | Lista as fontes de dados REST do SE ou lê os parâmetros de envio e retorno de uma | ✅ |
| `se_create_rest_source` | Cadastra uma fonte de dados REST a partir dos exemplos JSON de envio e retorno | ✅ |
| `se_form_rules` | Cria as regras do formulário a partir de uma descrição declarativa | ✅ |
| `se_form_rule` | Grava uma fórmula escrita à mão (ao carregar, salvar, alterar campo, clique) | ✅ |
| `se_export_process` | Exporta um processo pelo identificador | ✅ |
| `se_build_process` | Gera um processo com etapas, botões, retornos, decisões automáticas, raias por equipe e fins Finalizado/Cancelado | |
| `se_patch_process` | Altera um processo exportado (etapas, botões, ramos, executor, prazo, escalonamento) mantendo o desenho | |
| `se_import_process` | Importa um processo (valida antes de enviar) | ✅ |
| `se_release_process` | Libera a revisão do processo | ✅ |
| `se_start_workflow` | Inicia uma instância de workflow | ✅ |
| `se_my_tasks` | Lista as etapas pendentes do usuário logado | ✅ |
| `se_enabled_steps` | Mostra as etapas habilitadas de uma instância e seus botões | ✅ |
| `se_execute_step` | Executa uma etapa pela tela (regras do formulário rodam), preenchendo pelos rótulos | ✅ |
| `se_reassign_step` | Troca o executor de uma etapa habilitada (gestor do workflow), por exemplo para você seguir o teste | ✅ |
| `se_document_process` | Documenta um processo em Markdown | |
| `se_document_form` | Documenta um formulário em Markdown | |

## Integração REST (N8N e outros serviços)

O SE Suite chama serviços externos por fontes de dados REST (menu DI001). O sesuite-mcp lista essas fontes
(`se_rest_sources`) e cadastra novas (`se_create_rest_source`) a partir de um exemplo JSON do que é enviado e de
um exemplo da resposta. Vale para qualquer serviço REST: uma API da empresa, um ERP, um serviço interno do próprio
SE ou um workflow do N8N.

O cadastro depende do que você informa: o agente não inventa endereço, método nem campos. Antes de cadastrar, ele
pede:

- a URL do serviço e o método (GET, POST, PUT, DELETE ou PATCH);
- um exemplo do corpo enviado e um exemplo da resposta (os campos e os tipos saem deles);
- o identificador e o nome da fonte no SE e o tempo de espera;
- a credencial, se o serviço exigir: ela é cadastrada no SE (menu DI004), nunca na URL nem nos exemplos.

### Com o N8N

Junto com um servidor MCP do N8N, o mesmo agente monta as duas pontas: cria e publica no N8N o workflow com o
webhook e cadastra no SE Suite a fonte que aponta para ele. Duas opções:

- o [servidor MCP do próprio N8N](https://docs.n8n.io/advanced-ai/mcp/accessing-n8n-mcp-server/) (Settings >
  Instance-level MCP), usado nos testes deste projeto;
- o [n8n-mcp](https://github.com/czlonkowski/n8n-mcp), servidor da comunidade.

Testado: um webhook de eco criado no N8N pelo MCP do N8N e cadastrado no SE Suite com `se_create_rest_source`.
A fonte também vira etapa do processo (atividade de sistema): o `se_build_process` monta a etapa que envia campos do
formulário e grava o retorno, com um caminho de erro, e o `se_import_process` configura a integração no SE antes de
liberar (o import do SE descarta essa parte do arquivo). Testado com o mesmo eco do N8N: sucesso grava o retorno e
segue o fluxo; erro (HTTP 500) vai para a etapa definida.

## Exemplo: um chamado completo

```text
Você: Crie um processo de chamado de TI. O solicitante abre com nome, área, data, prioridade e descrição.
      A triagem pode atender, devolver ou cancelar. O atendimento registra a resolução e o solicitante
      valida, podendo reabrir.
```

O agente usa as ferramentas nesta ordem:

1. `se_build_form` + `se_import_form` → formulário com as seções "Solicitante" e "Atendimento"
   (texto, data, opções, caixa de seleção "Urgente").
2. `se_form_rules` → a seção Atendimento só aparece depois da abertura, "Urgente" exige justificativa e o
   solicitante é preenchido com o usuário logado.
3. `se_build_process` com as etapas (decisão automática, raias por equipe e botões que não cobram
   obrigatórios):

   ```json
   [
     {"name": "Abertura do chamado", "actions": [{"name": "Enviar", "to": "Urgente?"},
                                                 {"name": "Cancelar", "to": "@cancelado", "skip_required": true}]},
     {"name": "Urgente?", "decision": [{"when": {"field": "urgente", "checked": true}, "to": "Atendimento"},
                                       {"to": "Triagem"}]},
     {"name": "Triagem", "executor": {"team": "TI-TRIAGEM", "name": "Triagem de TI"},
      "actions": [{"name": "Atender", "to": "Atendimento"},
                  {"name": "Devolver ao solicitante", "to": "Abertura do chamado", "skip_required": true},
                  {"name": "Cancelar", "to": "@cancelado", "skip_required": true}]},
     {"name": "Atendimento", "executor": {"team": "TI-SUPORTE", "name": "Suporte de TI"},
      "actions": [{"name": "Resolvido", "to": "Validação do solicitante"}]},
     {"name": "Validação do solicitante", "actions": [{"name": "Aprovar", "to": "@finalizado"},
                                                      {"name": "Reabrir", "to": "Atendimento"}]}
   ]
   ```

4. `se_import_process` + `se_release_process` → processo publicado.
5. `se_start_workflow` + `se_execute_step` em cada etapa → instância encerrada como **Finalizado**.
6. `se_document_process` e `se_document_form` → documentação em Markdown, com as regras legíveis.

## Compatibilidade

| Item | Situação |
|---|---|
| SE Suite 2.2.4 (versão de export 2.02.04) | ✅ validado de ponta a ponta |
| Outras versões 2.x | ⚠️ não testado; o MCP falha com a mensagem do SE em vez de seguir às cegas |
| Linux | ✅ testado (Brave) |
| Windows / macOS | ⚠️ previsto pelo Playwright, ainda não testado |

As rotas usadas são as que a própria interface web do SE Suite usa, não a API pública documentada. Uma
atualização do SE Suite pode mudar alguma delas; por isso cada resposta inesperada vira erro explicativo.

## Segurança

- O MCP age com as permissões do usuário que fez login: tudo que ele cria fica registrado em seu nome.
- Antes de gravar no SE (importar, salvar regras ou layout, abrir ou liberar revisão, segurança, iniciar ou
  executar etapa, reatribuir, cadastrar fonte, excluir), o MCP pergunta ao usuário. Se o cliente MCP suporta
  confirmação (elicitation), a pergunta aparece nele; senão o agente recebe a pergunta e só segue com o "sim" do
  usuário. Para automação, `SESUITE_CONFIRM=0` desliga as perguntas.
- Senhas e cookies nunca saem do navegador do MCP.
- Teste primeiro em um ambiente de homologação.
- Exports reais (`.seform`, `.procx`) podem conter dados da empresa e estão no `.gitignore`.

## Roadmap

Feito:

- [x] Formulários com layout automático, importados sem o assistente da tela
- [x] Design no padrão dos formulários grandes, prévia em HTML e atualização do layout no lugar
- [x] Regras de formulário declarativas: seções, obrigatoriedade, preenchimento, comportamento por etapa, botões
- [x] Processos com vários botões, retornos e fins Finalizado/Cancelado
- [x] Decisões automáticas (gateway com condição em campo)
- [x] Raias e executores por equipe; executor definido no formulário (pela matrícula)
- [x] Desenho do processo no padrão do SE: raias verticais, fluxos ortogonais, links para cancelar e devolver, prévia
- [x] Liberação de revisão, início de workflow e execução de etapas
- [x] Revisões: abrir, alterar campos, layout e regras de formulário existente, e liberar
- [x] Documentação em Markdown e guia do agente (skill, prompt e recursos MCP)
- [x] Padrão visual único para formulários: cabeçalho com status, campos só leitura, tema revisado
- [x] Processos completos: prazo e instruções por etapa, rótulos nos fluxos, raia do responsável
- [x] Regras por etapa em uma matriz (o que cada etapa edita, vê e exige), preencher uma vez, histórico de
  movimentações e validações com alerta
- [x] Uma janela só: nenhuma ferramenta abre aba ou janela extra
- [x] Segurança do processo: gestor do workflow, responsável pelo processo, quem inicia, quem vê as instâncias e
  quem altera o processo (lista de segurança gravada pelo MCP depois do import)
- [x] Exemplo completo testado no SE: Kanban de demandas ([examples/kanban](examples/kanban))
- [x] Alterar formulário existente sem refazer o layout (incluir, renomear, tirar campos; regras mantidas)
- [x] Alterar processo existente por partes (etapa, botão, ramo, executor, prazo), mantendo o desenho
- [x] Segurança por área, função e área/função; aviso quando a gravação tira o direito de exportar
- [x] Busca de instâncias e limpeza de testes
- [x] Gerador de processo reorganizado e linguagem de condição única para regras e decisões
- [x] Escalonamento por prazo (troca de executor e aviso depois de N horas)
- [x] Subprocesso (etapa que inicia outro processo, esperando ou não o fim dele)
- [x] Atividade de sistema (integração REST, ex.: N8N) e cadastro de fontes de dados REST
- [x] Executor "gestor do iniciador" validado em execução
- [x] Listas ligadas a uma tabela que já existe no SE, no formulário gerado e no alterado
- [x] Grades (tabela filha) em formulários gerados, com linhas preenchidas pelo `se_execute_step`
- [x] Área auxiliar (campos e botões das regras) visível só para uma área, como a TI que mantém o formulário
- [x] Notificações: etapas de mensagem por e-mail, aviso ao executor, alertas de vencimento e atraso, e-mails do
  processo
- [x] Skill de design visual dos formulários, com o tema nas cores da marca
- [x] Execução de etapa pela tela da tarefa (invisível): regras do formulário e obrigatórios rodam como para o
  usuário

Próximos:

- [ ] Formulários responsivos

## Versões

As mudanças de cada versão estão no [CHANGELOG](CHANGELOG.md) e nas
[releases](https://github.com/brayanspagnol/sesuite-mcp/releases). Para lançar uma versão: atualize `version` no
`pyproject.toml` e a seção correspondente do `CHANGELOG.md`, faça o commit e envie a tag `vX.Y.Z`
(`git tag vX.Y.Z && git push origin vX.Y.Z`); o workflow `release` confere a versão, gera o pacote e publica a
release com as notas do changelog.

## Contribuindo

Issues e pull requests são bem-vindos. Ao relatar um problema, informe a versão do SE Suite (Ajuda →
Sobre) e a mensagem de erro devolvida pela ferramenta. Nunca anexe exports reais nem dados da sua empresa.

## Licença

Distribuído sob a licença [MIT](LICENSE).

---

<sub>Projeto independente, sem afiliação com a SoftExpert. "SoftExpert" e "SE Suite" são marcas de seus
respectivos titulares.</sub>
