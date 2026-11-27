"""Servidor MCP do SoftExpert SE Suite."""
import functools
import inspect
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import api, docs, form_builder, process_builder, rules, workflow
from .browser import Session
from .formats import procx, seform

mcp = MCPServer("sesuite")
_session: Session | None = None


def session() -> Session:
    global _session
    if _session is None:
        _session = Session.from_env()
    return _session


def _read(path: str) -> bytes:
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"arquivo não encontrado: {p}")
    return p.read_bytes()


def tool(fn):
    """Registra a ferramenta e devolve as falhas conhecidas como mensagem legível para o agente."""
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            result = fn(*args, **kwargs)
            return await result if inspect.isawaitable(result) else result
        except (RuntimeError, ValueError, FileNotFoundError) as e:  # SEError e NotLoggedIn incluídos
            raise ToolError(str(e)) from e
    return mcp.tool()(wrapper)


@tool
async def se_login(timeout_seconds: int = 600) -> str:
    """Abre o navegador do SE Suite e espera o usuário fazer login. Necessário antes das ferramentas online."""
    s = session()
    if await s.wait_login(timeout_seconds):
        return f"Sessão ativa em {s.base_url}."
    return "O login não foi concluído a tempo. Peça ao usuário para entrar na janela aberta e tente de novo."


@tool
async def se_export_process(identifier: str, save_to: str) -> str:
    """Exporta um processo (pelo identificador, ex.: FL COR-057) para um arquivo .procx."""
    info = await workflow.process_info(session(), identifier)
    name, data = await api.export_process(session(), info["cdactivity"])
    dest = Path(save_to).expanduser()
    if dest.is_dir():
        dest = dest / name
    dest.write_bytes(data)
    return f"Exportado {identifier} em {dest}."


@tool
def se_build_process(template_procx: str, form_seform: str, identifier: str, name: str,
                     steps: list[dict | str], save_to: str) -> str:
    """Gera (sem importar) um processo com uma raia, todas as etapas executadas pelo iniciador.

    steps: lista de etapas. Cada uma pode ser só o nome (botão "Avançar" para a próxima) ou
    {"name": "Triagem", "actions": [{"name": "Atender", "to": "Atendimento"},
    {"name": "Devolver", "to": "Abertura"}, {"name": "Cancelar", "to": "@cancelado"}]}.
    Destinos: nome de outra etapa, "@finalizado" ou "@cancelado".
    template_procx: processo exportado do próprio ambiente, usado como modelo.
    form_seform: formulário já criado no SE (o arquivo salvo por se_import_form).
    """
    norm = [{"name": st} if isinstance(st, str) else st for st in steps]
    doc = process_builder.build_process(procx.loads(_read(template_procx)), identifier, name, norm,
                                        seform.form_refs(seform.loads(_read(form_seform))))
    Path(save_to).expanduser().write_bytes(procx.dumps(doc))
    return f"Processo {identifier} gerado em {save_to} com {len(steps)} etapa(s). Importe com se_import_process."


@tool
async def se_import_process(path: str) -> str:
    """Importa um .procx no SE Suite. O processo entra em revisão; libere com se_release_process."""
    data = _read(path)
    process_builder.validate(procx.loads(data))
    r = await api.import_process(session(), data, Path(path).name)
    return f"Import {r['status']}."


@tool
async def se_release_process(identifier: str) -> dict:
    """Libera a revisão do processo (o mesmo que 'Aceitar revisão'), deixando-o pronto para instanciar."""
    return await workflow.release_process(session(), identifier)


@tool
async def se_start_workflow(process_id: str, title: str) -> dict:
    """Inicia uma instância de workflow do processo. Devolve o número da instância e a record_key."""
    return await api.start_workflow(session(), process_id, title)


@tool
async def se_my_tasks() -> list[dict]:
    """Etapas de workflow pendentes para o usuário logado (record_key e código da etapa)."""
    return await workflow.my_tasks(session())


@tool
async def se_enabled_steps(record_key: str) -> list[dict]:
    """Etapas habilitadas de uma instância, com as ações (botões) disponíveis."""
    return await workflow.enabled_steps(session(), record_key)


@tool
async def se_execute_step(record_key: str, step: str | None = None, action: str = "Avançar",
                          values: dict[str, str] | None = None) -> dict:
    """Executa uma etapa habilitada da instância.

    values: campos do formulário da etapa, pelo rótulo exibido (ex.: {"Nome do solicitante": "Ana"}).
    Campos não informados mantêm o valor atual.
    """
    return await workflow.execute_step(session(), record_key, step, action, values)


@tool
def se_build_form(template_seform: str, idform: str, name: str, table: str, sections: list[dict], save_to: str) -> str:
    """Gera (sem importar) um formulário com layout automático em seções de 2 colunas.

    template_seform: um formulário exportado do próprio ambiente, usado como modelo (precisa ter seção, título
    e campos dos tipos usados). sections: [{"title": "Solicitante", "fields": [{"id": "nome",
    "label": "Nome", "type": "text|textarea|date", "required": true}]}]. table: identificador da tabela nova.
    """
    doc = form_builder.build_form(seform.loads(_read(template_seform)), idform, name, table, sections)
    Path(save_to).expanduser().write_bytes(seform.dumps(doc))
    return f"Formulário {idform} gerado em {save_to}. Importe com se_import_form."


@tool
async def se_import_form(path: str, save_imported_to: str) -> dict:
    """Importa um .seform como formulário novo e salva o export do formulário já criado no SE
    (use esse arquivo em se_build_linear_process)."""
    s = session()
    r = await api.import_form(s, seform.loads(_read(path)))
    data = await api.export_form(s, r["oidrevisionform"], r["oidentity"])
    Path(save_imported_to).expanduser().write_bytes(data)
    return {**r, "saved": save_imported_to}


@tool
async def se_form_rule(form_seform: str, event: str, rule: str, field: str | None = None) -> dict:
    """Cria ou substitui uma regra de formulário, compilada e salva pelo editor do próprio SE Suite.

    form_seform: o arquivo salvo por se_import_form. event: "carregar" (ao abrir o formulário),
    "alterar" (quando o campo muda) ou "clique" (botão); para "alterar"/"clique" informe field
    (rótulo ou identificador da coluna).
    rule: texto na linguagem de fórmulas do SE. Regras práticas:
    - termine sempre com RETORNO VERDADEIRO; todo SE precisa de SENAO com alguma instrução, e FIM;
    - leia campos em variável antes de comparar: v = VALORCAMPO('tabela';'coluna') e depois SE(v = 'x');
    - não use nomes de função como variável (ex.: hoje); variável usada depois de um SE precisa ser criada antes dele;
    - ACAO(habilitar; desabilitar; obrigatório; opcional; exibir; ocultar; limpar; recarregar; preencher; valor...)
      recebe listas de colunas separadas por vírgula; o valor a preencher deve ser uma variável;
    - datas são preenchidas como texto 'AAAA-MM-DD'.
    Exemplo: v = VALORCAMPO('chamado';'prioridade') / SE(v = 'Alta') / x = ACAO('';'';'area';'';'';'';'';'';'')
    / SENAO / x = ACAO('';'';'';'area';'';'';'';'';'') / FIM / RETORNO VERDADEIRO (uma instrução por linha).
    """
    return await rules.save_rule(session(), seform.loads(_read(form_seform)), event, rule, field)


@tool
def se_document_process(path: str) -> str:
    """Gera a documentação em Markdown de um processo exportado (.procx)."""
    return docs.process_markdown(procx.loads(_read(path)))


@tool
def se_document_form(path: str) -> str:
    """Gera a documentação em Markdown de um formulário exportado (.seform)."""
    return docs.form_markdown(seform.loads(_read(path)))


def main():
    mcp.run()


if __name__ == "__main__":
    main()
