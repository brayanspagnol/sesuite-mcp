"""Servidor MCP do SoftExpert SE Suite."""
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import api, docs, process_builder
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


@mcp.tool()
async def se_login(timeout_seconds: int = 600) -> str:
    """Abre o navegador do SE Suite e espera o usuário fazer login. Necessário antes das ferramentas online."""
    s = session()
    if await s.wait_login(timeout_seconds):
        return f"Sessão ativa em {s.base_url}."
    return "O login não foi concluído a tempo. Peça ao usuário para entrar na janela aberta e tente de novo."


@mcp.tool()
async def se_export_process(cdproc: int, save_to: str) -> str:
    """Exporta um processo (código interno cdproc) para um arquivo .procx."""
    name, data = await api.export_process(session(), cdproc)
    dest = Path(save_to).expanduser()
    if dest.is_dir():
        dest = dest / name
    dest.write_bytes(data)
    P = procx.processes(procx.loads(data))[0]["processData"]["pmactivity"]
    return f"Exportado {P['idactivity']} - {P['nmactivity']} em {dest}."


@mcp.tool()
async def se_import_process(path: str) -> str:
    """Importa um .procx no SE Suite. O processo entra em revisão; a revisão precisa ser liberada depois."""
    data = _read(path)
    process_builder.validate(procx.loads(data))
    r = await api.import_process(session(), data, Path(path).name)
    return f"Import {r['status']}."


@mcp.tool()
def se_build_linear_process(template_procx: str, form_seform: str, identifier: str, name: str,
                            steps: list[str], save_to: str) -> str:
    """Gera (sem importar) um processo Início -> etapas -> Término, todas executadas pelo iniciador.

    template_procx: um processo exportado do próprio ambiente, usado como modelo.
    form_seform: export do formulário que as etapas vão usar (o formulário já precisa existir no SE).
    """
    doc = process_builder.build_linear(procx.loads(_read(template_procx)), identifier, name, steps,
                                       seform.form_refs(seform.loads(_read(form_seform))))
    Path(save_to).expanduser().write_bytes(procx.dumps(doc))
    return f"Processo {identifier} gerado em {save_to} com {len(steps)} etapa(s). Importe com se_import_process."


@mcp.tool()
async def se_start_workflow(process_id: str, title: str) -> dict:
    """Inicia uma instância de workflow do processo (precisa estar com a revisão liberada)."""
    return await api.start_workflow(session(), process_id, title)


@mcp.tool()
def se_document_process(path: str) -> str:
    """Gera a documentação em Markdown de um processo exportado (.procx)."""
    return docs.process_markdown(procx.loads(_read(path)))


@mcp.tool()
def se_document_form(path: str) -> str:
    """Gera a documentação em Markdown de um formulário exportado (.seform)."""
    return docs.form_markdown(seform.loads(_read(path)))


def main():
    mcp.run()


if __name__ == "__main__":
    main()
