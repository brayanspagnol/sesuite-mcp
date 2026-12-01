<div align="center">

<img src="assets/logo.svg" width="112" alt="sesuite-mcp">

# sesuite-mcp

[Português](README.md) · **English** · [Español](README.es.md)

**MCP server for building forms, processes and workflows in SoftExpert SE Suite from an AI agent.**

[![Release](https://img.shields.io/github/v/release/brayanspagnol/sesuite-mcp?label=release)](https://github.com/brayanspagnol/sesuite-mcp/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-2ea44f.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg?logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-server-4338ca.svg)](https://modelcontextprotocol.io)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-0f766e.svg)](#installation)
[![SE Suite](https://img.shields.io/badge/SE%20Suite-2.2.x-f59e0b.svg)](#compatibility)
[![Status](https://img.shields.io/badge/status-in%20development-orange.svg)](#roadmap)

[Features](#features) ·
[How it works](#how-it-works) ·
[Installation](#installation) ·
[Tools](#tools) ·
[REST integration](#rest-integration-n8n-and-other-services) ·
[Example](#example-a-complete-ticket) ·
[Roadmap](#roadmap)

</div>

---

Describe what you need in plain language ("a ticket process with triage, handling and validation, with the
option to send back and cancel") and the agent builds the form and the process, publishes them to SE Suite,
starts the workflow and documents everything.

## Features

- **Forms**: generates the table, fields and layout following the pattern of SE's large forms (header with logo,
  12-column grid, subgroups, notes, hidden auxiliary area and visual theme), with an HTML preview before
  importing and layout updates on the same form. See [docs/DESIGN.md](docs/DESIGN.md) (in Portuguese).
- **Processes**: steps with multiple buttons (advance, send back, cancel), returns, automatic decisions based
  on field values, lanes per team, executor chosen in the form, and "Finalizado" (finished) or "Cancelado"
  (canceled) end events, drawn in the style of SE processes (vertical lanes, orthogonal flows, links to
  cancel and send back). Re-importing the same identifier creates a new revision of the same process.
- **Agent guide**: the server ships instructions, the `planejar_processo` prompt and the `sesuite://guia`,
  `sesuite://regras` and `sesuite://design` resources, which take the agent from the request to a tested
  process. In Claude Code the same guide works as a skill (see below).
- **Publishing**: imports and releases the process revision, ready for use.
- **Revisions**: opens a new revision of an already approved form or process, changes fields (add, remove,
  rename, without losing table data), layout and rules in that revision, and releases it; processes pick up
  the new form revision on their own.
- **Form rules**: describe the behavior in JSON (show/hide sections, make required, lock, fill with the user
  or step, per-step behavior) and the MCP generates the SE formula, validated and saved by SE's own
  compiler. See [docs/REGRAS.md](docs/REGRAS.md) (in Portuguese).
- **Workflow**: starts instances, lists tasks, executes steps and fills in the form by field labels.
- **Design**: a dedicated skill for SE forms (`src/sesuite_mcp/skill_design`), less generic: brand colors,
  open sections with a thin rule, no colored side stripe or gradient, AA contrast.
- **Documentation**: turns any exported process or form into Markdown.
- **Real login**: you sign in through the browser (SSO and MFA work); the MCP never sees a password or cookie.

## How it works

```mermaid
flowchart LR
    A[AI agent<br/>Claude, Cursor...] -- MCP --> B[sesuite-mcp]
    B -- opens and controls --> C[MCP browser<br/>own profile]
    U([You]) -- log in --> C
    C -- HTTP calls<br/>inside the session --> D[(SE Suite)]
    B -- generates --> E[.seform / .procx]
    E -- import --> D
```

- The MCP opens its own browser window and you log in there once. The session is saved in the MCP profile
  and kept alive while the MCP is running.
- Every call to SE Suite runs inside that page, with your user permissions. The MCP works in a single
  window: no extra tab or window opens or flashes (HTTP requests; the designer and form release use the SE
  screen in an invisible iframe), and the window can stay in the background.
- Forms and processes are generated in SE Suite's native export formats (`.seform` and `.procx`), from a
  **template exported from your own environment**, because it carries settings that vary from company to
  company (table category, process type, calendar, statuses).

## Installation

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/) and a Chromium-based browser
(Chrome, Edge or Brave).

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

### Claude Code skill (optional)

The agent guide and the visual design guide are also skills. To use them in Claude Code:

```bash
ln -s /caminho/sesuite-mcp/src/sesuite_mcp/skill ~/.claude/skills/sesuite-mcp
ln -s /caminho/sesuite-mcp/src/sesuite_mcp/skill_design ~/.claude/skills/sesuite-form-design
```

In other MCP clients, use the `planejar_processo` prompt and the `sesuite://guia` and `sesuite://design-visual` resources.

### Configuration

| Variable | Required | Description |
|---|:---:|---|
| `SESUITE_URL` | ✅ | SE Suite address, without a trailing slash |
| `SESUITE_BROWSER` | | Browser path (e.g. `/usr/bin/brave`, `C:\Program Files\...\msedge.exe`) |
| `SESUITE_BROWSER_CHANNEL` | | Playwright channel when `SESUITE_BROWSER` is not set (default `chrome`) |
| `SESUITE_PROFILE_DIR` | | MCP browser profile folder (default `~/.cache/sesuite-mcp/profile`) |
| `SESUITE_DEBUG_PORT` | | Opens the window with remote DevTools on this port, for troubleshooting |

**Use a dedicated user for the MCP.** SE Suite usually allows one session per user: if the same person signs
in to SE in another browser and confirms "Usuário conectado. Deseja desconectar?" ("User connected. Disconnect?"),
the MCP session drops (and vice versa); with a named-user license, SE does not even allow concurrent sessions for
the same user. Ask your administrator for a technical user (e.g. `mcp-sesuite`) with an access license and only
the permissions it needs: form and process modeling, import/export, releasing revisions, configuring process
security and, for testing, starting and executing workflows. Log in with it in the MCP window: the MCP browser
profile is separate from yours (`SESUITE_PROFILE_DIR`), so you keep using SE with your own user in your everyday
browser, and everything the MCP creates is recorded under the technical user. Alternatively, the administrator can
allow more than one connection for the user ("Máx. de conexões" (max. connections) greater than 1 in the user
data), if the license permits. If the session still drops, call `se_login`: the window returns to the login
screen, without restarting the server.

## Tools

| Tool | What it does | Login |
|---|---|:---:|
| `se_login` | Opens the browser (or sends the window back to login if the session dropped) and waits for you to sign in | — |
| `se_build_form` | Generates a form in SE's visual style (text, number, long text, date, time, checkbox, options, button, note, subgroup) | |
| `se_preview_form` | Renders the layout of a `.seform` as HTML, without accessing SE | |
| `se_preview_process` | Renders a `.procx` (lanes, steps, decisions, links, flows) as HTML, without accessing SE | |
| `se_update_form_layout` | Applies a new layout to the same form, through the SE designer | ✅ |
| `se_import_form` | Imports the form (new, or into the revision being edited of an existing one) and saves the export | ✅ |
| `se_export_form` | Exports an existing form by identifier | ✅ |
| `se_patch_form` | Changes fields of an existing form directly in the revision being edited (nothing is wiped), or of an exported file | |
| `se_open_revision` | Opens a new revision of an approved form or process | ✅ |
| `se_release_form` | Releases the form revision (and renames it, if requested) | ✅ |
| `se_find_instances` | Searches instances (in progress or closed) by process, status, title or date | ✅ |
| `se_delete` | Deletes an instance, process, form or REST source (to clean up tests) | ✅ |
| `se_process_security` | Reads the process security list (who starts, views and edits) | ✅ |
| `se_set_process_security` | Writes the process security list from declarative entries | ✅ |
| `se_modeling_access` | Tells whether the user has access to process and form modeling | ✅ |
| `se_rest_sources` | Lists SE's REST data sources or reads the request and response parameters of one | ✅ |
| `se_create_rest_source` | Registers a REST data source from JSON request and response examples | ✅ |
| `se_form_rules` | Creates the form rules from a declarative description | ✅ |
| `se_form_rule` | Saves a hand-written formula (on load, save, field change, click) | ✅ |
| `se_export_process` | Exports a process by identifier | ✅ |
| `se_build_process` | Generates a process with steps, buttons, returns, automatic decisions, lanes per team and Finalizado/Cancelado end events | |
| `se_patch_process` | Changes an exported process (steps, buttons, branches, executor, deadline, escalation) while keeping the drawing | |
| `se_import_process` | Imports a process (validates before sending) | ✅ |
| `se_release_process` | Releases the process revision | ✅ |
| `se_start_workflow` | Starts a workflow instance | ✅ |
| `se_my_tasks` | Lists the logged-in user's pending steps | ✅ |
| `se_enabled_steps` | Shows an instance's enabled steps and their buttons | ✅ |
| `se_execute_step` | Executes a step through the screen (form rules run), filling in by labels | ✅ |
| `se_reassign_step` | Changes the executor of an enabled step (workflow manager), e.g. to yourself to keep a test going | ✅ |
| `se_document_process` | Documents a process in Markdown | |
| `se_document_form` | Documents a form in Markdown | |

## REST integration (N8N and other services)

SE Suite calls external services through REST data sources (menu DI001). sesuite-mcp lists these sources
(`se_rest_sources`) and registers new ones (`se_create_rest_source`) from a JSON example of what is sent and an
example of the response. It works with any REST service: a company API, an ERP, an internal SE service or an N8N
workflow.

The registration depends on what you provide: the agent does not make up the address, method or fields. Before
registering, it asks for:

- the service URL and method (GET, POST, PUT, DELETE or PATCH);
- an example of the request body and an example of the response (fields and types are taken from them);
- the source identifier and name in SE, and the timeout;
- the credential, if the service requires one: it is registered in SE (menu DI004), never in the URL or the examples.

### With N8N

Alongside an N8N MCP server, the same agent builds both ends: it creates and publishes the workflow with the
webhook in N8N and registers the source pointing to it in SE Suite. Two options:

- [N8N's own MCP server](https://docs.n8n.io/advanced-ai/mcp/accessing-n8n-mcp-server/) (Settings >
  Instance-level MCP), used in this project's tests;
- [n8n-mcp](https://github.com/czlonkowski/n8n-mcp), a community server.

Tested: an echo webhook created in N8N through the N8N MCP and registered in SE Suite with `se_create_rest_source`.
The source can also become a process step (system activity): `se_build_process` builds the step that sends form
fields and stores the response, with an error path, and `se_import_process` configures the integration in SE before
releasing (the SE import drops that part of the file). Tested with the same N8N echo: success stores the response
and moves on; an error (HTTP 500) goes to the chosen step.

## Example: a complete ticket

```text
You: Create an IT ticket process. The requester opens it with name, department, date, priority and description.
     Triage can handle, send back or cancel. The support team records the resolution and the requester
     validates it, with the option to reopen.
```

The agent uses the tools in this order:

1. `se_build_form` + `se_import_form` → form with the "Solicitante" (requester) and "Atendimento" (support)
   sections (text, date, options, "Urgente" (urgent) checkbox).
2. `se_form_rules` → the Atendimento section only appears after the ticket is opened, "Urgente" requires a
   justification and the requester is filled in with the logged-in user.
3. `se_build_process` with the steps (automatic decision, lanes per team and buttons that skip required
   fields):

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

4. `se_import_process` + `se_release_process` → published process.
5. `se_start_workflow` + `se_execute_step` on each step → instance closed as **Finalizado**.
6. `se_document_process` and `se_document_form` → Markdown documentation, with readable rules.

## Compatibility

| Item | Status |
|---|---|
| SE Suite 2.2.4 (export version 2.02.04) | ✅ validated end to end |
| Other 2.x versions | ⚠️ not tested; the MCP fails with SE's message instead of proceeding blindly |
| Linux | ✅ tested (Brave) |
| Windows / macOS | ⚠️ supported by Playwright, not tested yet |

The routes used are the ones SE Suite's own web interface uses, not the documented public API. An SE Suite
update may change some of them; that is why every unexpected response becomes an explanatory error.

## Security

- The MCP acts with the permissions of the logged-in user: everything it creates is recorded under that user's name.
- Before writing to SE (importing, saving rules or layout, opening or releasing a revision, security, starting or
  executing a step, reassigning, registering a source, deleting), the MCP asks the user. If the MCP client supports
  confirmations (elicitation), the question shows up there; otherwise the agent gets the question and only goes on
  after the user says yes. For automation, `SESUITE_CONFIRM=0` turns the questions off.
- Passwords and cookies never leave the MCP browser.
- Test in a staging environment first.
- Real exports (`.seform`, `.procx`) may contain company data and are in `.gitignore`.

## Roadmap

Done:

- [x] Forms with automatic layout, imported without the on-screen wizard
- [x] Design following the large-form pattern, HTML preview and in-place layout updates
- [x] Declarative form rules: sections, required fields, auto-fill, per-step behavior, buttons
- [x] Processes with multiple buttons, returns and Finalizado/Cancelado end events
- [x] Automatic decisions (gateway with a field condition)
- [x] Lanes and executors per team; executor set in the form (by employee ID)
- [x] Process drawing in SE style: vertical lanes, orthogonal flows, links to cancel and send back, preview
- [x] Revision release, workflow start and step execution
- [x] Revisions: open, change fields, layout and rules of an existing form, and release
- [x] Markdown documentation and agent guide (skill, prompt and MCP resources)
- [x] Single visual standard for forms: header with status, read-only fields, revised theme
- [x] Complete processes: deadline and instructions per step, flow labels, owner lane
- [x] Per-step rules in a matrix (what each step edits, sees and requires), fill once, history of
  movements and validations with alerts
- [x] Single window: no tool opens an extra tab or window
- [x] Process security: workflow manager, process owner, who starts, who views instances and
  who edits the process (security list written by the MCP after import)
- [x] Complete example tested in SE: demand Kanban ([examples/kanban](examples/kanban))
- [x] Change an existing form without redoing the layout (add, rename, remove fields; rules kept)
- [x] Change an existing process piece by piece (step, button, branch, executor, deadline), keeping the drawing
- [x] Security by department, role and department/role; warning when saving removes the export permission
- [x] Instance search and test cleanup
- [x] Reorganized process generator and a single condition language for rules and decisions
- [x] Deadline escalation (executor change and notice after N hours)
- [x] Subprocess (step that starts another process, waiting or not for it to finish)
- [x] System activity (REST integration, e.g. N8N) and REST data source registration
- [x] "Initiator's manager" executor validated at runtime
- [x] Lists linked to an existing SE table, in both generated and modified forms
- [x] Grids (child table) in generated forms, with rows filled by `se_execute_step`
- [x] Auxiliary area (rule fields and buttons) visible only to one department, such as the IT team that maintains the form
- [x] Notifications: email message steps, executor notice, due and overdue alerts, process
  emails
- [x] Visual design skill for forms, with the theme in brand colors
- [x] Step execution through the task screen (invisible): form rules and required fields run as they do for
  the user

Next:

- [ ] Responsive forms

## Releases

Changes in each version are in the [CHANGELOG](CHANGELOG.md) and the
[releases](https://github.com/brayanspagnol/sesuite-mcp/releases). To cut a release: update `version` in
`pyproject.toml` and the matching section of `CHANGELOG.md`, commit, and push the `vX.Y.Z` tag
(`git tag vX.Y.Z && git push origin vX.Y.Z`); the `release` workflow checks the version, builds the package and
publishes the release with the changelog notes.

## Contributing

Issues and pull requests are welcome. When reporting a problem, include the SE Suite version (Ajuda →
Sobre, i.e. Help → About) and the error message returned by the tool. Never attach real exports or your company's data.

## License

Distributed under the [MIT](LICENSE) license.

---

<sub>Independent project, not affiliated with SoftExpert. "SoftExpert" and "SE Suite" are trademarks of their
respective owners.</sub>
