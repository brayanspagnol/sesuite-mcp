# sesuite-mcp

Servidor [MCP](https://modelcontextprotocol.io) para criar e operar formulários, processos e workflows
no **SoftExpert SE Suite** a partir de um agente de IA (Claude Code, Claude Desktop, Cursor etc.).

> Projeto em desenvolvimento. Validado no SE Suite 2.2.4 (versão de export 2.02.04).
> Use primeiro em um ambiente de homologação.

## Como funciona

- **Login pelo navegador.** O MCP abre uma janela própria do navegador (perfil separado) e você faz login
  normalmente, inclusive com SSO ou MFA. Todas as chamadas ao SE Suite rodam dentro dessa página, então o
  MCP nunca recebe senha nem cookie.
- **Arquivos nativos do SE Suite.** Formulários e processos são gerados nos mesmos formatos que o SE Suite
  exporta (`.seform` e `.procx`) e importados pelas rotas que a própria interface usa.
- **Processo-modelo.** Para gerar um processo, o MCP parte de um processo exportado do seu ambiente, porque
  ele carrega configurações que variam de empresa para empresa (tipo de processo, calendário, SLA).

## Ferramentas

| Ferramenta | O que faz | Precisa de login |
|---|---|---|
| `se_login` | Abre o navegador e espera o login | — |
| `se_export_process` | Exporta um processo para `.procx` | sim |
| `se_build_form` | Gera um formulário com layout automático a partir de um formulário-modelo | não |
| `se_import_form` | Importa o formulário (sem o assistente da tela) e salva o export já criado | sim |
| `se_build_process` | Gera um processo com etapas, botões, retornos e fins Finalizado/Cancelado | não |
| `se_import_process` | Importa um `.procx` (valida antes de enviar) | sim |
| `se_release_process` | Libera a revisão do processo (deixa pronto para instanciar) | sim |
| `se_start_workflow` | Inicia uma instância de workflow | sim |
| `se_my_tasks` | Lista as etapas pendentes do usuário logado | sim |
| `se_enabled_steps` | Mostra as etapas habilitadas de uma instância e suas ações | sim |
| `se_execute_step` | Executa uma etapa, preenchendo o formulário pelos rótulos dos campos | sim |
| `se_document_process` | Documenta um processo em Markdown | não |
| `se_document_form` | Documenta um formulário em Markdown | não |

Fluxo validado de ponta a ponta no SE Suite 2.2.4: gerar formulário → importar → gerar processo com
botões de avançar, devolver e cancelar → importar → liberar → iniciar → executar as etapas (passando pelos
retornos) → instância encerrada como "Finalizado" ou "Cancelado", com os dados do formulário gravados.

Ainda em desenvolvimento: regras de formulário (mostrar/ocultar, habilitar, obrigatório, preencher, botões e
scripts), decisões automáticas (gateways com condição), raias por equipe, formulários responsivos e
atividades de sistema.

## Instalação

Requer Python 3.11+, [uv](https://docs.astral.sh/uv/) e um navegador baseado em Chromium (Chrome, Edge ou Brave).

```bash
git clone <repo> && cd sesuite-mcp
uv sync
```

Exemplo de configuração no Claude Code:

```bash
claude mcp add sesuite \
  -e SESUITE_URL=https://se.suaempresa.com.br \
  -- uv --directory /caminho/sesuite-mcp run sesuite-mcp
```

Variáveis de ambiente:

| Variável | Obrigatória | Descrição |
|---|---|---|
| `SESUITE_URL` | sim | Endereço do SE Suite, sem barra no final |
| `SESUITE_BROWSER` | não | Caminho do executável do navegador (ex.: `/usr/bin/brave`) |
| `SESUITE_BROWSER_CHANNEL` | não | Canal do Playwright quando `SESUITE_BROWSER` não é usado (padrão `chrome`) |
| `SESUITE_PROFILE_DIR` | não | Pasta do perfil do navegador usado pelo MCP |

## Cuidados

- As rotas usadas são internas do SE Suite, não a API pública documentada. Uma atualização do SE Suite pode
  mudar alguma delas; o MCP falha com a mensagem e o status recebidos em vez de continuar às cegas.
- Exports reais (`.seform`, `.procx`) podem conter dados da empresa e estão no `.gitignore`.
