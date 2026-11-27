"""Servidor MCP do SoftExpert SE Suite."""
import functools
import inspect
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import api, designer, docs, form_builder, preview, process_builder, workflow
from . import rules as formrules
from .browser import Session
from .formats import procx, seform

GUIDE = Path(__file__).parent / "skill" / "SKILL.md"
DOCS = Path(__file__).resolve().parents[2] / "docs"  # presente quando roda a partir do repositório
mcp = MCPServer("sesuite", instructions=(
    "Servidor para criar formulários, regras, processos e workflows no SoftExpert SE Suite. Antes de criar algo, "
    "leia o guia (prompt planejar_processo ou recurso sesuite://guia). Ordem: se_login, se_build_form, "
    "se_preview_form, se_import_form, se_form_rules, se_build_process, se_import_process, se_release_process, "
    "testes com se_start_workflow e se_execute_step. Use um único formulário e um único processo de teste e "
    "atualize no lugar (se_update_form_layout; reimportar o processo cria nova revisão). Confirme com o usuário "
    "antes de criar tarefas para equipes reais."))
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
    """Gera (sem importar) um processo no padrão visual dos processos do SE: raias verticais (uma por executor),
    etapas descendo nas raias, fluxos ortogonais, e "Cancelar"/retornos por pares de links (enviar/receber) com uma
    raia "Cancelamento" — sem linhas atravessando o diagrama. Confira com se_preview_process antes de importar.

    steps: lista de etapas. Cada uma pode ser só o nome (botão "Avançar" para a próxima) ou
    {"name": "Triagem", "executor": {"team": "<identificador da equipe>", "name": "Equipe TI"},
     "actions": [{"name": "Atender", "to": "Atendimento"}, {"name": "Devolver", "to": "Abertura"},
     {"name": "Cancelar", "to": "@cancelado", "skip_required": true}]}.
    "skip_required": true faz o botão não cobrar os campos obrigatórios (padrão para Devolver e Cancelar).
    Decisão automática (gateway), que segue pelo valor dos campos do formulário:
    {"name": "Prioridade alta?", "decision": [{"name": "Sim", "when": {"field": "prioridade", "equals": "Alta"},
     "to": "Atendimento urgente"}, {"name": "Não", "to": "Atendimento normal"}]} (o último ramo, sem "when",
    é o caminho padrão; condições como em se_form_rules: equals, not_equals, in, not_in, empty, checked, all, any).
    Destinos: nome de outra etapa ou decisão, "@finalizado" ou "@cancelado". Executor padrão: o iniciador.
    Executor definido no formulário: {"field": "<campo com a matrícula>", "fallback": {"team": "<equipe>"}} — a
    etapa vai para quem tem aquela matrícula; campo vazio, para o fallback. "gestor" = gestor do iniciador.
    Reimportar o mesmo identificador cria uma nova revisão do mesmo processo (libere com se_release_process).
    O identificador de cada etapa é o próprio nome (use-o em {"step": ...} nas regras do formulário).
    template_procx: processo exportado do próprio ambiente, usado como modelo.
    form_seform: formulário já criado no SE (o arquivo salvo por se_import_form).
    """
    norm = [{"name": st} if isinstance(st, str) else st for st in steps]
    doc = process_builder.build_process(procx.loads(_read(template_procx)), identifier, name, norm,
                                        seform.loads(_read(form_seform)))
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
                          values: dict[str, str | bool | int | float] | None = None) -> dict:
    """Executa uma etapa habilitada da instância.

    values: campos do formulário da etapa, pelo rótulo exibido (ex.: {"Nome do solicitante": "Ana"}).
    Caixa de seleção: {"Urgente": true}; grupo de opções: o rótulo da opção escolhida, {"Avaria": true}.
    Campos não informados mantêm o valor atual.
    """
    return await workflow.execute_step(session(), record_key, step, action, values)


@tool
def se_build_form(template_seform: str, idform: str, name: str, table: str, sections: list[dict], save_to: str,
                  header_fields: list[dict] | None = None, width: int = 900) -> str:
    """Gera (sem importar) um formulário no padrão visual dos formulários grandes do SE.

    Layout: cabeçalho com o logo do modelo, título centralizado e quadro de dados à direita (header_fields);
    seções com título; grade de 12 colunas com linhas compactas; subgrupos lado a lado; área auxiliar oculta.
    template_seform: formulário exportado do próprio ambiente (empresta seção, título, logo e tipos de campo).
    sections: [{"title": "Solicitante", "id": "secSolicitante", "fields": [...]}]. Campos:
      {"id": "nome", "label": "Nome", "type": "text", "required": true, "size": "l"}
      type: text, number, textarea ("height"), date, hour, checkbox, radio ("options"), button,
            note (texto de instrução em "text"), group (subgrupo com "title", "id" e "fields").
      size: xs (2 col), s (3), m (4), l (6), xl (8), full (12) ou 1-12; padrão por tipo (texto 4, data 2,
            caixa de seleção 3, botão 2, texto longo/opções/nota/grupo 12). O rótulo nunca fica cortado.
      "newline": true começa nova linha; "hidden": true leva o campo para a área auxiliar oculta.
    Blocos exclusivos (ex.: um por categoria): deixe lado a lado e habilite/desabilite por regra; não
    sobreponha, porque o SE decide quem pertence a cada seção pela posição.
    A área auxiliar sempre tem o botão "cssTema", usado pela regra {"theme": true} (veja se_form_rules).
    Confira o resultado com se_preview_form antes de importar. Lista ligada a outra tabela não é gerada.
    """
    doc = form_builder.build_form(seform.loads(_read(template_seform)), idform, name, table, sections, header_fields, width)
    Path(save_to).expanduser().write_bytes(seform.dumps(doc))
    return f"Formulário {idform} gerado em {save_to}. Confira com se_preview_form e importe com se_import_form."


@tool
def se_preview_form(path: str, save_to: str) -> str:
    """Gera uma página HTML com o desenho do formulário (.seform), na posição e tamanho de cada item, sem acessar
    o SE. Use para revisar o layout de um formulário gerado ou exportado antes de importar ou atualizar."""
    Path(save_to).expanduser().write_text(preview.form_html(seform.loads(_read(path))), encoding="utf-8")
    return f"Prévia salva em {save_to}."


@tool
def se_preview_process(path: str, save_to: str) -> str:
    """Desenha um processo (.procx gerado ou exportado) em HTML/SVG: raias, etapas, decisões, links e fluxos nas
    posições gravadas, sem acessar o SE. Use para revisar o desenho antes de importar."""
    Path(save_to).expanduser().write_text(preview.process_html(procx.loads(_read(path))), encoding="utf-8")
    return f"Desenho salvo em {save_to}."


@tool
async def se_update_form_layout(form_seform: str, new_layout_seform: str) -> dict:
    """Aplica um layout novo a um formulário que já existe no SE, sem criar outro formulário.

    form_seform: o export do formulário existente (salvo por se_import_form). new_layout_seform: o mesmo formulário
    gerado de novo por se_build_form, com os mesmos identificadores de campos e seções. Posição, tamanho e fonte
    são gravados pelo designer do próprio SE; o formulário precisa estar em revisão. Itens novos não são criados.
    """
    refs = seform.form_refs(seform.loads(_read(form_seform)))
    r = await designer.update_layout(session(), refs["revisionformoid"], seform.loads(_read(new_layout_seform)))
    data = await api.export_form(session(), refs["revisionformoid"], refs["oidentity"])
    Path(form_seform).expanduser().write_bytes(data)
    return {**r, "saved": form_seform}


@tool
async def se_import_form(path: str, save_imported_to: str) -> dict:
    """Importa um .seform como formulário novo e salva o export do formulário já criado no SE
    (use esse arquivo em se_build_process, se_form_rules e se_document_form)."""
    s = session()
    r = await api.import_form(s, seform.loads(_read(path)))
    data = await api.export_form(s, r["oidrevisionform"], r["oidentity"])
    Path(save_imported_to).expanduser().write_bytes(data)
    return {**r, "saved": save_imported_to}


@tool
async def se_form_rules(form_seform: str, rules: list[dict], dry_run: bool = False) -> list[dict]:
    """Cria as regras do formulário a partir de uma descrição declarativa (sem escrever fórmula).

    form_seform: o arquivo salvo por se_import_form. Cada regra:
    {"on": "carregar|alterar|clique|salvar", "field": "<campo ou botão, para alterar/clique>",
     "when": <condição, opcional>, "then": <ações>, "else": <ações, opcional>}
    Condição: {"field": "Prioridade", "equals": "Alta"} | "not_equals" | "in": [...] | "not_in": [...] |
    "empty": true/false | "checked": true/false (caixa de seleção); {"step": "Triagem"} ou {"step": [...]}
    (etapa atual do workflow = nome da etapa criada por se_build_process); {"all": [...]} e {"any": [...]}.
    Ações: "enable", "disable", "require", "optional", "show", "hide", "clear" (listas de campos ou de seções;
    ocultar também tira a obrigatoriedade), "fill": {"Campo": "texto" | {"field": "Outro campo"} |
    {"from": "usuario|usuario_login|usuario_matricula|iniciador|iniciador_login|iniciador_matricula|etapa|etapa_nome|instancia|titulo|hoje"}},
    "text": {"idDoRotulo": "texto"}, "alert": "mensagem", "run": ["idDoBotao"],
    "theme": true (aplica o tema visual: legendas e botões azuis, no padrão dos formulários do SE; use no "carregar").
    "salvar" roda antes de gravar (bom para preencher ou avisar), mas não impede a gravação: para exigir
    um campo use "require".
    Campos são achados pelo identificador da coluna, identificador do item ou rótulo (campo vence seção de
    mesmo nome); seções pelo "id". Grupo de opções: compare pelo texto da opção ("equals": "Outros") e
    "alterar" vale para o clique em qualquer opção. Lista já existente no formulário: lida com VALORLISTA e
    aceita ações (exibir, exigir...), mas não "fill".
    Regras do mesmo evento/campo viram uma fórmula só, que substitui a anterior do evento.
    dry_run=true só devolve as fórmulas geradas, sem gravar.
    """
    doc = seform.loads(_read(form_seform))
    built = formrules.build_rules(doc, rules)
    if dry_run:
        return built
    out = []
    for r in built:
        res = await formrules.save_rule(session(), doc, r["event"], r["source"], r["field"], r["item"])
        out.append({**res, "source": r["source"]})
    return out


@tool
async def se_form_rule(form_seform: str, event: str, rule: str, field: str | None = None) -> dict:
    """Cria ou substitui uma regra escrita na linguagem de fórmulas do SE (para o que se_form_rules não cobre).

    form_seform: o arquivo salvo por se_import_form. event: "carregar" (ao abrir), "salvar" (antes de gravar;
    não impede a gravação), "alterar" (quando o campo muda) ou "clique" (botão); para "alterar"/"clique" informe
    field (rótulo ou identificador da coluna). O compilador do SE valida o texto antes de gravar.
    Regras práticas da linguagem:
    - uma instrução por linha; comentários com //; termine com RETORNO VERDADEIRO;
    - SE(cond) ... SENAO ... FIM, com alguma instrução no SENAO; E / OU entre condições;
    - leia campos em variável antes de comparar: v = VALORCAMPO('tabela';'coluna'), depois SE(v = 'x');
    - variáveis usadas depois de um SE devem ser criadas antes dele; não use nome de função como variável;
    - ACAO(habilitar; desabilitar; obrigatório; opcional; exibir; ocultar; limpar; recarregar; preencher; valor...)
      recebe colunas separadas por vírgula; os valores de preenchimento devem ser variáveis;
    - seções: ACAOGRUPO('idSecao';'ops';'') e ACAOITEMGRAFICO('idSecao';'ops';''), com as operações por NOME
      (número vira vazio): Habilitar, Desabilitar, Requerido, Não requerido, Exibir, Ocultar, Limpar
      (ex.: 'Desabilitar,Não requerido,Ocultar');
    - funções de contexto também recebem o NOME da opção: ATIVIDADE('Identificador'|'Nome'),
      USUARIOLOGADO('Login'|'Matrícula'|'Nome'|'Código'), INICIADOR('Login'|'Matrícula'|'Nome');
      IDENTIFICADORSESUITE(); TITULOPROCESSO(); ALERT('msg'); EXECUTESCRIPT('idBotao';'Clique') executa a regra de
      clique de um botão; funções não podem ser aninhadas (ANO(HOJE()) não compila);
    - datas são preenchidas como texto 'AAAA-MM-DD'. Veja docs/REGRAS.md.
    """
    return await formrules.save_rule(session(), seform.loads(_read(form_seform)), event, rule, field)


@tool
def se_document_process(path: str) -> str:
    """Gera a documentação em Markdown de um processo exportado (.procx)."""
    return docs.process_markdown(procx.loads(_read(path)))


@tool
def se_document_form(path: str) -> str:
    """Gera a documentação em Markdown de um formulário exportado (.seform)."""
    return docs.form_markdown(seform.loads(_read(path)))


def _guide() -> str:
    text = GUIDE.read_text(encoding="utf-8")
    return text.split("---", 2)[2].strip() if text.startswith("---") else text


@mcp.prompt(name="planejar_processo", description="Guia para criar um processo completo no SE Suite a partir de um pedido")
def planejar_processo(pedido: str) -> str:
    return f"{_guide()}\n\n---\n\nPedido do usuário:\n{pedido}\n\nComece pela etapa 1 (entender o pedido)."


@mcp.resource("sesuite://guia", name="guia", description="Guia de uso do sesuite-mcp (do pedido ao processo testado)",
              mime_type="text/markdown")
def recurso_guia() -> str:
    return _guide()


@mcp.resource("sesuite://regras", name="regras", description="Linguagem e padrões de regras de formulário",
              mime_type="text/markdown")
def recurso_regras() -> str:
    return (DOCS / "REGRAS.md").read_text(encoding="utf-8") if (DOCS / "REGRAS.md").exists() else "Veja docs/REGRAS.md no repositório."


@mcp.resource("sesuite://design", name="design", description="Medidas e padrões de design de formulários",
              mime_type="text/markdown")
def recurso_design() -> str:
    return (DOCS / "DESIGN.md").read_text(encoding="utf-8") if (DOCS / "DESIGN.md").exists() else "Veja docs/DESIGN.md no repositório."


def main():
    mcp.run()


if __name__ == "__main__":
    main()
