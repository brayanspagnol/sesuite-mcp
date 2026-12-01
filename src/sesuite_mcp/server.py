"""Servidor MCP do SoftExpert SE Suite."""
import functools
import inspect
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import (api, datasource, designer, docs, form_builder, form_patch, instances, preview, process_builder,
               process_patch, revision, security, workflow)
from . import rules as formrules
from .api import SEError
from .browser import Session
from .formats import procx, seform

GUIDE = Path(__file__).parent / "skill" / "SKILL.md"
DOCS = Path(__file__).resolve().parents[2] / "docs"  # presente quando roda a partir do repositório
mcp = MCPServer("sesuite", instructions=(
    "Servidor para criar formulários, regras, processos e workflows no SoftExpert SE Suite. Toda ferramenta que grava "
    "no SE pede confirmação ao usuário (se vier CONFIRMAÇÃO NECESSÁRIA, pergunte e só repita com confirmed=true "
    "depois do sim). Antes de criar algo, "
    "leia o guia (prompt planejar_processo ou recurso sesuite://guia). Ordem: se_login, se_build_form, "
    "se_preview_form, se_import_form, se_form_rules, se_build_process, se_import_process, se_release_process, "
    "testes com se_start_workflow e se_execute_step. Use um único formulário e um único processo de teste e "
    "atualize no lugar (se_update_form_layout; reimportar o processo cria nova revisão). Para alterar um "
    "formulário existente: se_open_revision(kind='form'), mudanças NO LUGAR (se_patch_form com identifier, "
    "se_form_rules, se_update_form_layout) e se_release_form; se_import_form com into_form substitui a revisão inteira "
    "(só para trocar tudo ou incluir lista/grade). Confirme com o usuário antes de criar tarefas para equipes "
    "reais e antes de abrir revisão de formulário ou processo que não seja de teste. Para mudar um processo "
    "existente sem refazer o desenho: se_export_process, se_patch_process, se_import_process, se_release_process. "
    "Se uma ferramenta disser que a sessão do SE caiu, peça ao usuário para entrar de novo na janela do MCP e chame "
    "se_login (não reinicie o servidor)."))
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


def _save_export(data: bytes, path: str | Path) -> Path:
    """Grava um export do SE só se for um .seform/.procx de verdade (sessão caída ou item excluído devolvem HTML ou
    um formulário vazio, que sobrescreveriam o arquivo bom)."""
    dest = Path(path).expanduser()
    try:
        if data[:2] == b"\x1f\x8b":  # .procx é gzip; .seform, zip
            procx.processes(procx.loads(data))[0]
        else:
            doc = seform.loads(data)
            if not doc["form"].get("formData"):
                raise ValueError("formulário vazio (excluído ou sem permissão?)")
            seform.form_refs(doc)
    except Exception as e:
        raise SEError(f"o SE não devolveu um .seform/.procx válido ({type(e).__name__}: {e}); nada foi gravado em "
                      f"{dest}") from e
    dest.write_bytes(data)
    return dest


READ_ONLY = ToolAnnotations(read_only_hint=True)  # não muda nada no SE (pode gravar arquivo local)
DESTRUCTIVE = ToolAnnotations(destructive_hint=True)


class _Ok(BaseModel):
    confirmar: bool = Field(description="Marque para confirmar")


async def _confirm(ctx: Context, question: str, confirmed: bool) -> None:
    """Pergunta ao usuário antes de gravar no SE: pelo próprio cliente MCP (elicitation) quando ele suporta; senão
    o agente tem de perguntar e chamar de novo com confirmed=true. SESUITE_CONFIRM=0 desliga (automação)."""
    if os.environ.get("SESUITE_CONFIRM") == "0" or confirmed:
        return
    caps = ctx.client_capabilities
    el = caps.elicitation if caps is not None else None
    if el is not None and (el.form is not None or el.url is None):
        r = await ctx.elicit(question, _Ok)
        if r.action == "accept" and r.data and r.data.confirmar:
            return
        raise ToolError(f"Cancelado pelo usuário: {question}")
    raise ToolError(f"CONFIRMAÇÃO NECESSÁRIA — pergunte ao usuário: \"{question}\" Só se ele disser sim, chame de "
                    "novo com os mesmos argumentos e confirmed=true.")


def tool(fn=None, *, annotations: ToolAnnotations | None = None, confirm=None):
    """Registra a ferramenta e devolve as falhas conhecidas como mensagem legível para o agente. confirm(args) dá a
    pergunta feita ao usuário antes de gravar no SE (a ferramenta ganha o parâmetro confirmed)."""
    if fn is None:
        return functools.partial(tool, annotations=annotations, confirm=confirm)
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    async def wrapper(*args, ctx: Context, confirmed: bool = False, **kwargs):
        try:
            if confirm:
                bound = sig.bind(*args, **kwargs)
                bound.apply_defaults()
                question = confirm(bound.arguments)
                if question:
                    await _confirm(ctx, question, confirmed)
            result = fn(*args, **kwargs)
            return await result if inspect.isawaitable(result) else result
        except ToolError:
            raise
        except (RuntimeError, ValueError, FileNotFoundError) as e:  # SEError e NotLoggedIn incluídos
            raise ToolError(str(e)) from e
        except Exception as e:  # sem isso o SDK devolve só "Error executing tool", sem a causa
            raise ToolError(f"{type(e).__name__}: {e}") from e
    extra = [inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context)]
    if confirm:
        extra.append(inspect.Parameter("confirmed", inspect.Parameter.KEYWORD_ONLY, default=False, annotation=bool))
    params = list(sig.parameters.values())
    wrapper.__signature__ = sig.replace(parameters=[p.replace(kind=inspect.Parameter.POSITIONAL_OR_KEYWORD)
                                                    for p in params] + extra)
    wrapper.__annotations__ = {**fn.__annotations__, "ctx": Context, **({"confirmed": bool} if confirm else {})}
    return mcp.tool(annotations=annotations)(wrapper)


@tool
async def se_login(timeout_seconds: int = 600) -> str:
    """Abre o navegador do SE Suite (ou reaproveita a janela aberta) e espera o usuário fazer login. Necessário antes
    das ferramentas online. Use também quando uma ferramenta disser que a sessão caiu: a janela volta para a tela de
    login, sem reiniciar o servidor."""
    s = session()
    if await s.wait_login(timeout_seconds):
        return f"Sessão ativa em {s.base_url}."
    return ("O login não foi concluído a tempo. Peça ao usuário para entrar na janela do MCP e tente de novo. Se o SE "
            "perguntar 'Usuário conectado. Deseja desconectar?', confirmar derruba a sessão desse mesmo usuário no "
            "outro navegador.")


@tool(annotations=READ_ONLY)
async def se_export_process(identifier: str, save_to: str) -> str:
    """Exporta um processo (pelo identificador, ex.: PROC-001) para um arquivo .procx."""
    info = await workflow.process_info(session(), identifier)
    name, data = await api.export_process(session(), info["cdactivity"])
    dest = Path(save_to).expanduser()
    if dest.is_dir():
        dest = dest / name
    _save_export(data, dest)
    return f"Exportado {identifier} em {dest}."


@tool(annotations=READ_ONLY)
async def se_build_process(template_procx: str, form_seform: str, identifier: str, name: str,
                     steps: list[dict | str], save_to: str, description: str | None = None,
                     security: dict | None = None, process_mail: dict | None = None,
                     children_procx: dict[str, str] | None = None) -> str:
    """Gera (sem importar) um processo no padrão visual dos processos do SE: raias verticais (uma por executor),
    etapas descendo nas raias, fluxos ortogonais, e "Cancelar"/retornos por pares de links (enviar/receber) com uma
    raia "Cancelamento" — sem linhas atravessando o diagrama (um fluxo que atravessaria uma etapa vira par de
    links). Cores, bordas e rótulos seguem os processos reais; "Sim/Não" das decisões ficam visíveis.
    Confira com se_preview_process antes de importar.

    steps: lista de etapas. Cada uma pode ser só o nome (botão "Avançar" para a próxima) ou
    {"name": "Triagem", "executor": {"team": "<identificador da equipe>", "name": "Equipe TI"},
     "actions": [{"name": "Atender", "to": "Atendimento"}, {"name": "Devolver", "to": "Abertura"},
     {"name": "Cancelar", "to": "@cancelado", "skip_required": true}]}.
    "skip_required": true faz o botão não cobrar os campos obrigatórios (padrão para Devolver e Cancelar).
    Por etapa, opcionais: "deadline": {"hours": n} | {"days": n} (prazo; dia = 8 h úteis; sem prazo = 0),
    "description": "instruções para quem executa".
    Escalonamento (etapa de pessoa): "escalate": [{"after": "15m" | "4h" | "2d" | "1w" | {"hours": n}, "notify":
    ["iniciador", "gestor do iniciador", "gestor do executor", {"team": "<equipe>"}, {"user": "<matrícula>"}],
    "reassign": um desses destinos}] — conta da chegada na etapa, dia = 24 h (não o dia útil do deadline), mínimo
    15 min, ao menos notify ou reassign; usuário pela matrícula, não pelo login. A troca de executor foi provada no
    SE; o e-mail do aviso não foi confirmado.
    Avisos por e-mail (mandam e-mail de verdade: teste só com o iniciador): "notify": true (o executor recebe quando
    a etapa chega) ou {"start": true, "finish": bool, "due": {"hours": n} (n antes do vencimento), "late": true |
    {"every": {"hours": n}, "times": k}} — "due"/"late" exigem "deadline"; mínimo 15 min; sempre para o executor.
    Etapa de mensagem (e-mail no meio do fluxo, sem tarefa): {"name": "Avisar conclusão", "to": "@finalizado",
    "message": {"to": ["iniciador" | {"team": "<equipe>"} | {"field": "<campo com a matrícula>"} | {"step": "<etapa>"}],
    "subject": "Card {numcard} concluído", "body": "texto\n{link}"}}; {campo} = valor do campo, {link} = link da
    instância; aponte botões/ramos para ela pelo nome; "to" padrão = próximo item da lista (prefira explícito).
    Decisão automática (gateway), que segue pelo valor dos campos do formulário:
    {"name": "Prioridade alta?", "decision": [{"name": "Sim", "when": {"field": "prioridade", "equals": "Alta"},
     "to": "Atendimento urgente"}, {"name": "Não", "to": "Atendimento normal"}]} (o último ramo, sem "when",
    é o caminho padrão; condições como em se_form_rules: equals, not_equals, in, not_in, empty, checked, gt, lt
    (números), all, any — before/after/step não valem em decisão; em grupo de opções compare pelo texto da opção:
    opção inexistente ou rótulo ambíguo é erro; tabela completa em sesuite://regras).
    Subprocesso (etapa que inicia outro processo já existente no SE): {"name": "Rodar filho", "subprocess":
    "<identificador do processo filho>", "wait": true (o pai espera o filho terminar; false segue logo),
    "share_form": true (o filho usa os dados do formulário do pai), "copy_starter": true (o iniciador do filho é o
    do pai), "to": "<próxima>"} — sem actions nem executor; exige o export do filho em children_procx.
    Atividade de sistema (chama uma fonte de dados REST do SE, ver se_rest_sources): {"name": "Enviar ao ERP",
    "system": {"source": "<identificador da fonte>", "send": {"<parâmetro>": "<campo>" | {"value": <fixo>}},
    "receive": {"<parâmetro de retorno>": "<campo>"}}, "on_error": "<etapa de pessoa>", "to": "<próxima>"} — sem
    botões nem executor; só parâmetros de primeiro nível; valor fixo nunca é senha/token. Precisa de login: o
    esquema da fonte é lido do SE. O import (se_import_process) configura a integração na etapa antes de liberar.
    Destinos: nome de outra etapa ou decisão, "@finalizado" ou "@cancelado". Executor padrão: o iniciador.
    Executor definido no formulário: {"field": "<campo com a matrícula>", "name": "Responsável",
    "fallback": {"team": "<equipe>"}} — a etapa vai para quem tem aquela matrícula (campo vazio: para o fallback)
    e fica numa raia própria com o "name". "gestor" = gestor do iniciador.
    Reimportar o mesmo identificador cria uma nova revisão do mesmo processo (libere com se_release_process).
    O identificador de cada etapa é o próprio nome (use-o em {"step": ...} nas regras do formulário).
    template_procx: processo exportado do próprio ambiente, usado como modelo.
    form_seform: formulário já criado no SE (o arquivo salvo por se_import_form).
    description: descrição do processo (aparece nos dados do processo no SE).
    security: {"manager": {"team": "<equipe>"}, "owner": {"team": "<equipe>"}, "inherit_type": false,
    "instances": "process" | "starter"} — gestor do workflow (acompanha, reatribui, cancela; padrão: a primeira
    equipe executora), responsável pelo processo (altera a segurança), herdar a lista de segurança do tipo de
    processo, e quem define a consulta das instâncias ("process": a lista do processo, como nos reais).
    Quem pode INICIAR e quem VÊ não vão no arquivo do SE: herde do tipo de processo ou configure depois do import
    com se_set_process_security. Pergunte ao usuário antes de gerar.
    process_mail: {"start": bool, "finish": bool, "cancel": bool} — e-mails do SE ao iniciar (responsável), encerrar
    (iniciador) e cancelar (iniciador, gestor do workflow e executores).
    children_procx: {"<identificador do filho>": "<arquivo do se_export_process do filho>"} — um por subprocesso.
    O SE só cria a etapa de subprocesso com o filho completo dentro do arquivo: o gerador o embute.
    """
    norm = [{"name": st} if isinstance(st, str) else st for st in steps]
    ids = {st["system"]["source"] for st in norm if isinstance(st.get("system"), dict) and st["system"].get("source")}
    sources = {i: await datasource.rest_source(session(), i) for i in sorted(ids)} or None
    doc = process_builder.build_process(procx.loads(_read(template_procx)), identifier, name, norm,
                                        seform.loads(_read(form_seform)), description=description, security=security,
                                        process_mail=process_mail,
                                        children={k: procx.loads(_read(v)) for k, v in (children_procx or {}).items()},
                                        sources=sources)
    Path(save_to).expanduser().write_bytes(procx.dumps(doc))
    return f"Processo {identifier} gerado em {save_to} com {len(steps)} etapa(s). Importe com se_import_process."


@tool(annotations=READ_ONLY)
def se_patch_process(process_procx: str, changes: list[dict], save_to: str,
                     form_seform: str | None = None) -> dict[str, Any]:
    """Altera um processo exportado (se_export_process) sem gerar de novo: desenho, regras e o resto ficam; só o pedido
    muda. Serve para processos feitos à mão no SE. Importe o resultado com se_import_process (vira nova revisão do
    mesmo identificador) e libere com se_release_process. Confira antes com se_preview_process.

    changes (lista, em ordem; etapa = nome ou identificador):
      {"rename_step": {"Antiga": "Nova"}}  processo gerado pelo MCP troca também o identificador: regras do formulário
         com {"step": "Antiga"} precisam acompanhar (o aviso lista as que citam).
      {"set_step": {"Etapa": {"executor": ..., "deadline": ..., "description": ..., "notify": ..., "escalate": [...]}}}
         formatos do se_build_process; deadline null tira o prazo; escalate troca todos os escalonamentos da etapa
         ([] ou null tira); a etapa não muda de raia.
      {"add_step": {"after": "Etapa", "action": "Botão", "step": {etapa do se_build_process}}}  a saída "action" de
         after passa a entrar na etapa nova (sem "action": a única saída que não termina o processo); sem "actions", a
         nova ganha "Avançar" para onde a saída ia. Entra logo abaixo, abrindo espaço. Só atividade.
      {"remove_step": "Etapa"}  as entradas vão para a saída única dela; recusa se houver mais de um caminho.
      {"add_action": {"step": "Etapa", "action": {"name": "Cancelar", "to": "@cancelado", "skip_required": true}}}
      {"remove_action": {"step": "Etapa", "action": "Botão"}}
      {"rename_action": {"step": "Etapa", "action": "Botão", "name": "Novo"}}
      {"retarget_action": {"step": "Etapa", "action": "Botão", "to": "Outra etapa"}}
      {"set_branch": {"decision": "Decisão", "branch": "Sim", "when": {condição do se_build_process}}}
      {"add_branch": {"decision": "Decisão", "branch": {"name": ..., "when": {...}, "to": ...}}}  entra antes do padrão.
    form_seform: o formulário do processo (se_export_form); obrigatório para "when", executor por campo e skip_required.
    Ligação nova: fluxo direto quando passa limpo; retorno, cancelamento ou caminho bloqueado vão por par de links.
    Recusa, sem gerar nada, o que não for seguro (sobreposição no desenho, referência ao que saiu, nome ambíguo).
    Processo com subprocesso: o export traz o filho completo antes do pai; o patch altera só o pai e mantém o filho.
    A própria etapa de subprocesso não é alterada (renomear, tirar, botões): gere o processo de novo.
    Devolve o arquivo salvo e os avisos."""
    doc, warns = process_patch.patch_process(procx.loads(_read(process_procx)), changes,
                                             seform.loads(_read(form_seform)) if form_seform else None)
    Path(save_to).expanduser().write_bytes(procx.dumps(doc))
    return {"saved": save_to, "warnings": warns}


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Importar o processo do arquivo {Path(a['path']).name} no SE (cria uma revisão nova em andamento)?")
async def se_import_process(path: str) -> dict[str, Any]:
    """Importa um .procx no SE Suite. O processo entra em revisão; libere com se_release_process.
    Com subprocesso, o import abre uma revisão nova em cada processo filho do arquivo, e ela é liberada aqui:
    "children" traz a revisão liberada de cada filho (ou o erro).
    Atividade de sistema: o import do SE descarta a integração do arquivo, então ela é configurada aqui, na revisão
    em andamento, e "systems" diz o que foi feito em cada etapa; uma entrada com "error" é etapa sem integração:
    corrija antes de liberar."""
    data = _read(path)
    process_builder.validate(procx.loads(data))
    r = await api.import_process(session(), data, Path(path).name)
    return {k: r[k] for k in ("status", "children", "systems") if k in r}


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Liberar a revisão em andamento do processo {a['identifier']}? Novas instâncias passam a usá-la.")
async def se_release_process(identifier: str) -> dict[str, Any]:
    """Libera a revisão em andamento do processo (o mesmo que 'Aceitar revisão'), deixando-o pronto para instanciar.
    Confere na tela que a revisão saiu de andamento; recusa do SE vira erro com a mensagem dele."""
    return await workflow.release_process(session(), identifier)


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Iniciar uma instância do processo {a['process_id']} com o título \"{a['title']}\"?")
async def se_start_workflow(process_id: str, title: str) -> dict[str, Any]:
    """Inicia uma instância de workflow do processo. Devolve o número da instância e a record_key."""
    return await api.start_workflow(session(), process_id, title)


@tool(annotations=READ_ONLY)
async def se_my_tasks() -> list[dict]:
    """Etapas de workflow pendentes para o usuário logado (record_key e código da etapa)."""
    return await workflow.my_tasks(session())


@tool(annotations=READ_ONLY)
async def se_enabled_steps(record_key: str) -> list[dict]:
    """Etapas habilitadas de uma instância, com as ações (botões) disponíveis."""
    return await workflow.enabled_steps(session(), record_key)


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Executar a etapa {a['step'] or 'habilitada'} da instância {a['record_key']} com a ação \"{a['action']}\"?")
async def se_execute_step(record_key: str, step: str | None = None, action: str = "Avançar",
                          values: dict[str, str | bool | int | float | list[dict]] | None = None,
                          ui: bool = True) -> dict[str, Any]:
    """Executa uma etapa habilitada da instância pela tela da tarefa (iframe invisível, sem abrir aba): as regras
    do formulário rodam (carregar, alterar, salvar) e os obrigatórios são validados como no botão. Recusa do SE
    vira erro com a mensagem (ex.: "O campo [Prazo] deve ser preenchido.") e nada é gravado; campo só leitura
    na etapa também dá erro.

    values: campos do formulário da etapa, pelo rótulo exibido (ex.: {"Nome do solicitante": "Ana"}).
    Caixa de seleção: {"Urgente": true}; grupo de opções: o rótulo da opção escolhida, {"Avaria": true}; lista:
    o texto da opção. Grade: {"<título da grade>": [{"<rótulo no subformulário>": valor, ...}, ...]} — as linhas
    são incluídas antes da etapa (ficam gravadas mesmo se a etapa for recusada) e "grid_rows" confirma.
    Campos não informados mantêm o valor atual. Devolve loaded (valores depois das regras de carregar),
    unknown_fields, messages (avisos das regras) e next_steps. Não serve para etapa com contrassenha, escolha de
    executor ou aprovação. ui=false: grava direto pela API, sem as regras do formulário.
    """
    return await workflow.execute_step(session(), record_key, step, action, values, ui)


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Passar a etapa {a['step']} da instância {a['record_key']} para {a['to']}? Ela sai de quem está com ela.")
async def se_reassign_step(record_key: str, step: str, to: str | dict = "me",
                           justification: str = "Reatribuída pelo sesuite-mcp") -> dict[str, Any]:
    """Troca o executor de uma etapa habilitada, como o gestor do workflow (Gestão de workflow > Alterar executor):
    to = "me" (usuário logado) | {"user": "<matrícula>"} | {"team": "<identificador da equipe>"}. Use quando a etapa
    caiu para outra pessoa (ex.: executor "gestor") e o usuário autorizou seguir sem esperar; depois execute com
    se_execute_step. Tira a tarefa de quem estava com ela: confirme com o usuário e não cite o nome do executor
    anterior. Exige ser gestor do workflow do processo; confere o executor novo e, com "me", a central de tarefas."""
    return await workflow.reassign_step(session(), record_key, step, to, justification)


@tool(annotations=READ_ONLY)
def se_build_form(template_seform: str, idform: str, name: str, table: str, sections: list[dict], save_to: str,
                  header_fields: list[dict] | None = None, width: int = 900, theme: dict | None = None,
                  auxiliary: dict | None = None) -> str:
    """Gera (sem importar) um formulário no padrão visual dos formulários grandes do SE.

    Layout: cabeçalho com o logo do modelo, título centralizado e quadro de dados à direita (header_fields);
    seções com título; grade de 12 colunas com linhas compactas; subgrupos lado a lado; área auxiliar oculta.
    template_seform: formulário exportado do próprio ambiente (empresta seção, título, logo e tipos de campo).
    sections: [{"title": "Solicitante", "id": "secSolicitante", "fields": [...]}]. Campos:
      {"id": "nome", "label": "Nome", "type": "text", "required": true, "size": "l"}
      type: text, number, textarea ("height"), date, hour, checkbox, radio ("options"), button,
            note (texto de instrução em "text"), group (subgrupo com "title", "id" e "fields"),
            list (lista com os registros de uma tabela que JÁ existe no SE: "table": "<identificador exato da
            tabela>", "show": "<coluna mostrada>"; sem "default"; opções fixas continuam em radio),
            grid (tabela filha com várias linhas: "table": "<tabela filha>", "columns": ["<coluna>" |
            {"id", "title", "width"}], "height"; o subformulário da tabela filha precisa existir antes — gere e
            importe primeiro um formulário comum sobre ela; design em sesuite://design-visual, receita "Grade").
      size: xs (2 col), s (3), m (4), l (6), xl (8), full (12) ou 1-12; padrão por tipo (texto 4, data 2,
            caixa de seleção 3, botão 2, texto longo/opções/nota/grupo 12). O rótulo nunca fica cortado.
      "newline": true começa nova linha; "hidden": true leva o campo (ou botão que só executa regra) para a área
      auxiliar oculta; só o que uma regra usa, sem repetir rótulo de campo visível (é recusado).
      Opcionais: "readonly": true (só leitura; use nos campos preenchidos por regra), "help": "dica" (ícone ⓘ),
      "default" (valor inicial; em opção, o texto da opção; não vale para data/hora), "decimals": 1-6 (número
      com casas decimais), "options_columns": n (opções em n colunas), "font": 10-36 (fonte da nota).
    As linhas fecham as 12 colunas: texto, texto longo, opções, nota e grupo crescem; número, data e caixa de
    seleção não. Cabeçalho: até 2 campos empilhados, mais que isso em pares; o campo de id "status" vira selo.
    Ids reservados: secCabecalho, secDadosCabecalho, lblTitulo, secAuxiliar, cssTema.
    theme: {"brand": "#hex", "accent": "#hex"} — cores da marca (do logo; pergunte ao usuário); a regra
    {"theme": true} usa essas cores. Siga a skill de design (recurso sesuite://design-visual).
    Blocos exclusivos (ex.: um por categoria): deixe lado a lado e habilite/desabilite por regra; não
    sobreponha, porque o SE decide quem pertence a cada seção pela posição.
    A área auxiliar sempre tem o botão "cssTema", usado pela regra {"theme": true} (veja se_form_rules).
    auxiliary: {"visible_to": {"area": "<ID da área>" | [...]}} — a área auxiliar aparece na execução só para quem é
    de uma dessas áreas (ex.: a TI que mantém o formulário); o se_form_rules põe a regra no "carregar" sozinho.
    Id reservado: auxvisivel. Ocultar não protege: nada sigiloso na área auxiliar.
    Confira o resultado com se_preview_form antes de importar.
    """
    doc = form_builder.build_form(seform.loads(_read(template_seform)), idform, name, table, sections, header_fields,
                                  width, theme, auxiliary)
    Path(save_to).expanduser().write_bytes(seform.dumps(doc))
    return f"Formulário {idform} gerado em {save_to}. Confira com se_preview_form e importe com se_import_form."


@tool(annotations=READ_ONLY)
def se_preview_form(path: str, save_to: str, theme: dict | None = None) -> str:
    """Gera uma página HTML com o desenho do formulário (.seform), na posição e tamanho de cada item, sem acessar
    o SE. Use para revisar o layout de um formulário gerado ou exportado antes de importar ou atualizar."""
    Path(save_to).expanduser().write_text(preview.form_html(seform.loads(_read(path)), theme=theme), encoding="utf-8")
    return f"Prévia salva em {save_to}."


@tool(annotations=READ_ONLY)
def se_preview_process(path: str, save_to: str) -> str:
    """Desenha um processo (.procx gerado ou exportado) em HTML/SVG: raias, etapas, decisões, links e fluxos nas
    posições gravadas, sem acessar o SE. Use para revisar o desenho antes de importar."""
    Path(save_to).expanduser().write_text(preview.process_html(procx.loads(_read(path))), encoding="utf-8")
    return f"Desenho salvo em {save_to}."


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Salvar o layout novo no formulário {Path(a['form_seform']).name} no SE?")
async def se_update_form_layout(form_seform: str, new_layout_seform: str) -> dict[str, Any]:
    """Aplica um layout novo a um formulário que já existe no SE, sem criar outro formulário.

    form_seform: o export do formulário existente (salvo por se_import_form); é SOBRESCRITO com o export depois da
    gravação (copie antes se precisar do anterior). new_layout_seform: o mesmo formulário gerado de novo por
    se_build_form, com os mesmos identificadores de campos e seções. Posição, tamanho e fonte são gravados pelo
    designer do próprio SE; o formulário precisa estar em revisão (se_open_revision). Itens novos não são criados:
    para incluir, renomear ou tirar campos use se_patch_form. Itens sem identificador com o mesmo rótulo não dá
    para distinguir: ficam onde estão e voltam em repeated_keys.
    """
    refs = seform.form_refs(seform.loads(_read(form_seform)))
    r = await designer.update_layout(session(), refs["revisionformoid"], seform.loads(_read(new_layout_seform)))
    _save_export(await api.export_form(session(), refs["revisionformoid"], refs["oidentity"]), form_seform)
    return {**r, "saved": form_seform}


@tool(annotations=DESTRUCTIVE, confirm=lambda a: (f"Substituir os itens da revisão em edição do formulário {a['into_form']} pelos do arquivo {Path(a['path']).name}?" if a['into_form'] else f"Criar no SE um formulário novo a partir de {Path(a['path']).name}?"))
async def se_import_form(path: str, save_imported_to: str, into_form: str | None = None) -> dict[str, Any]:
    """Importa um .seform e salva o export do formulário já gravado no SE (use esse arquivo em
    se_build_process, se_form_rules e se_document_form).

    Sem into_form: cria um formulário novo. into_form="<identificador>": substitui os itens da revisão EM EDIÇÃO
    desse formulário (abra antes com se_open_revision) pelos do arquivo — é assim que se incluem, tiram ou mudam
    campos de um formulário existente. A tabela continua a mesma: colunas de mesmo identificador são
    reaproveitadas (os dados ficam) e as novas são criadas. As regras da revisão são substituídas pelas do arquivo,
    e colunas de grade e parâmetros de consulta são regravados depois: para mudar campos de um formulário existente
    prefira se_patch_form(identifier=...), que altera no lugar sem esvaziar a revisão; se gerar de novo com
    se_build_form, regrave as regras com se_form_rules. Colunas que já
    existem não mudam (rótulo da coluna e dica ficam como estão).
    Campo de lista: liga tabela, coluna e relacionamento pelo identificador antes de mexer na revisão (tabela ou
    coluna inexistente dá erro sem gravar nada). O import do SE não cria o relacionamento: se faltar, o MCP cria
    "rel<id do campo>" na tabela do formulário (mudança de esquema que fica no SE, mesmo que o campo saia depois).
    Grade: cria o relacionamento na tabela filha se faltar, liga o subformulário (o único formulário daquela tabela)
    e grava as colunas depois do import (o import do SE não grava as colunas da grade).
    """
    s = session()
    into = None
    if into_form:
        form = await revision.find_form(s, into_form)
        if not form["editing"]:
            raise SEError(f"o formulário {into_form} não tem revisão em edição: abra com se_open_revision")
        into = {"oidrevisionform": form["oidrevisionform"], "oidentity": form["oidentity"]}
    r = await api.import_form(s, seform.loads(_read(path)), into)
    _save_export(await api.export_form(s, r["oidrevisionform"], r["oidentity"]), save_imported_to)
    return {**r, "saved": save_imported_to}


@tool(annotations=DESTRUCTIVE, confirm=lambda a: a["identifier"] and f"Alterar no SE, no lugar, a revisão em edição do formulário {a['identifier']}?")
async def se_patch_form(changes: list[dict], identifier: str | None = None, form_seform: str | None = None,
                        save_to: str | None = None) -> dict[str, Any]:
    """Altera um formulário sem gerar de novo: o layout (inclusive o feito à mão no SE) e as regras ficam.

    identifier="<id do formulário>" (o caminho para formulário existente): muda NO LUGAR a revisão em edição (abra
    antes com se_open_revision), pelo designer do próprio SE, como quem edita na tela: nada é apagado nem
    reimportado (regras, eventos, colunas de grade, consultas e o que o export não carrega ficam). Colunas novas são
    criadas na tabela e "help" grava a dica da coluna. Confere pelo export depois: "differences" vazio = no SE mudou
    só o pedido. save_to (opcional) recebe esse export; "backup" é o export de antes. Libere com se_release_form.
    Incluir campo de lista ou de grade ainda não é feito no lugar: use o modo arquivo.
    form_seform + save_to (sem identifier): não acessa o SE; grava o .seform alterado em save_to (prévia com
    se_preview_form; aplicar com se_import_form(save_to, ..., into_form), que esvazia e reimporta a revisão).
    changes, em ordem (campo = identificador da coluna, do item ou rótulo):
      {"add": {"after": "area" | "section": "secCard", "field": {spec de campo do se_build_form, sem group}}}
        linha nova logo abaixo da linha do campo (ou no fim da seção); desce o que está abaixo e as seções seguintes.
        Identificador novo, até 16 caracteres. Lista e grade (type "list" ou "grid") só no modo arquivo.
      {"rename": {"area": "Área solicitante"}}   rótulo na tela (seção: legenda; grupo de opções: legenda); o rótulo
        da coluna na tabela não muda
      {"set": {"estimativa": {"required": true, "readonly": false, "help": "dica"}}}
      {"remove": "motivobloqueio"}   coluna e dados ficam na tabela; regras do próprio item saem junto
      {"options": {"tipo": ["Melhoria", "Bug", "Tarefa", "Suporte", "Dúvida"]}}   o SE grava o número da opção:
        só troca textos e inclui no fim (tirar ou reordenar é recusado)
    Devolve os avisos (regras que citam o que mudou); recusa o que sobreporia itens.
    """
    if identifier:
        r = await designer.edit_form(session(), identifier, changes)
        export = r.pop("export")
        return {**r, **({"saved": str(_save_export(export, save_to))} if save_to else {})}
    if not (form_seform and save_to):
        raise ValueError("informe identifier (alterar no SE, no lugar) ou form_seform e save_to (só o arquivo)")
    doc, warnings = form_patch.patch_form(seform.loads(_read(form_seform)), changes)
    Path(save_to).expanduser().write_bytes(seform.dumps(doc))
    return {"saved": save_to, "warnings": warnings}


@tool(annotations=READ_ONLY)
async def se_export_form(identifier: str, save_to: str) -> dict[str, Any]:
    """Exporta um formulário existente (pelo identificador) para .seform: a revisão em edição, se houver, senão
    a vigente. Use o arquivo em se_form_rules, se_update_form_layout, se_document_form e se_build_process."""
    s = session()
    form = await revision.find_form(s, identifier)
    _save_export(await api.export_form(s, form["oidrevisionform"], form["oidentity"]), save_to)
    return {k: form[k] for k in ("idform", "nmform", "status", "editing", "cdrevision")} | {"saved": save_to}


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Abrir uma revisão nova do {'formulário' if a['kind'] == 'form' else 'processo'} {a['identifier']}?")
async def se_open_revision(kind: str, identifier: str, save_to: str | None = None) -> dict[str, Any]:
    """Abre uma revisão nova de um formulário ou processo homologado (o botão "Revisar" do SE); se já houver uma
    em edição, usa a mesma. A versão vigente continua valendo até a nova ser liberada.

    kind: "form" ou "process". Formulário: mude no lugar com se_patch_form(identifier=...), se_form_rules ou
    se_update_form_layout (se_import_form(into_form=...) substitui tudo); save_to recebe o export da revisão em
    edição; depois libere com se_release_form.
    Processo: a revisão aberta serve para editar na modelagem do SE; para mudar pelo MCP, gere de novo com
    se_build_process e importe (o import já cria a revisão; com uma revisão aberta ele é recusado).
    Libere com se_release_process.
    """
    s = session()
    if kind == "process":
        return await revision.open_process_revision(s, identifier)
    if kind != "form":
        raise ValueError('kind deve ser "form" ou "process"')
    form = await revision.open_form_revision(s, identifier)
    out = {k: form[k] for k in ("idform", "nmform", "cdrevision", "opened")}
    if save_to:
        _save_export(await api.export_form(s, form["oidrevisionform"], form["oidentity"]), save_to)
        out["saved"] = save_to
    return out


@tool(annotations=READ_ONLY)
async def se_find_instances(process: str | None = None, status: str | list[str] | None = None,
                            title: str | None = None, identifier: str | None = None,
                            started_after: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """Busca instâncias de workflow, em andamento ou já encerradas, da mais nova para a mais antiga (a mesma
    consulta da tela Workflow do SE; só mostra o que o usuário logado pode ver nela).

    process: identificador do processo (ex.: "ZZ-TCLAUDE-DS"). status: "em andamento", "suspensa", "cancelada"
    ou "encerrada" (um ou lista; a encerrada traz em workflow_status se terminou finalizada ou cancelada).
    title / identifier: trecho do título ou do identificador (ex.: "SPE-0024" acha várias). started_after:
    "AAAA-MM-DD". Cada item: identifier, record_key, title, process, status, workflow_status, started, finished,
    starter e enabled_steps (etapa e executor). Se vierem `limit` itens, pode haver mais.

    Serve para achar instâncias de teste a limpar com se_delete(kind="instance", identifier=<record_key>), que
    exclui uma por vez e sem volta: confira o identificador exato e o título "(pode excluir)" de cada uma antes,
    e confirme com o usuário qualquer instância que não seja de teste.
    """
    return await instances.find_instances(session(), process, status, title, identifier, started_after, limit)


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"EXCLUIR de vez ({a['kind']}) {a['identifier']}? Não tem volta.")
async def se_delete(kind: str, identifier: str, justification: str = "Excluído pelo sesuite-mcp") -> dict[str, Any]:
    """EXCLUI de verdade, sem volta: kind "instance" (identifier = record_key da instância, ver se_find_instances ou o
    retorno de se_start_workflow; exige justificativa e a permissão de excluir instâncias), "process" (pelo
    identificador; o SE recusa se ainda houver instâncias: exclua-as antes), "form" (pelo identificador; o SE
    recusa se estiver em uso) ou "rest_source" (fonte de dados REST pelo identificador; recusa se estiver em uso). Use para limpar artefatos de teste; para qualquer outra coisa, confirme com o
    usuário o item exato antes de chamar."""
    s = session()
    if kind == "instance":
        return await revision.delete_instance(s, identifier, justification)
    if kind == "process":
        return await revision.delete_process(s, identifier)
    if kind == "form":
        return await revision.delete_form(s, identifier)
    if kind == "rest_source":
        return await datasource.delete_rest_source(s, identifier)
    raise ValueError('kind deve ser "instance", "process", "form" ou "rest_source"')


@tool(annotations=READ_ONLY)
async def se_process_security(identifier: str) -> dict[str, Any]:
    """Lista de segurança do processo: quem inicia e vê as instâncias ("controls") e quem acessa o processo
    ("process"), com tipo de acesso e perfis. "entries" serve de entrada para se_set_process_security; linhas que
    ela não sabe regravar (responsável e área/função/líder do responsável, perfil com controles desconhecidos) vêm em
    "untouched" e não são mexidas. exportable_by_me: o usuário logado consegue exportar o .procx."""
    return await security.process_security(session(), identifier)


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Gravar a nova lista de segurança do processo {a['identifier']} ({len(a['entries'])} entrada(s))?")
async def se_set_process_security(identifier: str, entries: list[dict], allow_lockout: bool = False) -> dict[str, Any]:
    """Troca a lista de segurança do processo (grava na hora, sem revisão; vale para o processo e novas instâncias).

    entries: [{"team": "<equipe>", "controls": ["iniciar", "visualizar"], "process": ["visualizar"]},
              {"starter": true, "controls": ["visualizar"]}].
    Quem: "team" (equipe), "area" (unidade organizacional), "role" (função), "area" + "role" juntos (área/função:
    só pares cadastrados), "user" (usuário). Todos aceitam identificador, nome ou "ID - Nome", com resultado exato e
    único; ambíguo ou inexistente dá erro com os parecidos. Também: "all": true (todos, só com pedido explícito),
    "starter": true (iniciador), "starter_leader": true (líder do iniciador). A área entra sem subníveis, como na tela.
    "controls" (instâncias): iniciar, visualizar, alterar, excluir, cancelar, suspender, reativar. Quem tem
    "iniciar" pode abrir a solicitação. "process" (o processo em si): visualizar, alterar, excluir, incluir,
    conhecimento, revisar, imprimir, cancelar, salvar_localmente. Exportar o processo exige "salvar_localmente"
    (vem junto com visualizar e imprimir).
    Cada lista só muda se alguma entrada a citar, e uma lista trocada perde as linhas que não vierem nas entradas:
    para acrescentar, parta de se_process_security. A herança do tipo de processo é desligada se estiver ligada.
    Recusa deixar a lista do processo sem ninguém com "alterar" (allow_lockout=true para forçar, só com pedido
    explícito). O retorno traz startable_by_me, exportable_by_me e avisos quando a gravação tira do usuário logado o
    direito de iniciar ou de exportar. Confirme com o usuário antes de usar em processo que não seja de teste."""
    return await security.set_process_security(session(), identifier, entries, allow_lockout)


@tool(annotations=READ_ONLY)
async def se_rest_sources(identifier: str | None = None) -> list[dict] | dict[str, Any]:
    """Fontes de dados REST do SE (menu DI001). Sem identifier: todas (oid, identificador, nome, método, quantos
    parâmetros). Com identifier (exato): a fonte e os parâmetros de envio (REQUEST_BODY, PATH, QUERY, HEADER) e de
    retorno (RESPONSE_BODY), que a atividade de sistema do processo usa."""
    if identifier:
        return await datasource.rest_source(session(), identifier)
    return await datasource.rest_sources(session())


@tool(confirm=lambda a: f"Cadastrar no SE a fonte REST {a['identifier']} ({a['method']} {a['url']})?")
async def se_create_rest_source(identifier: str, name: str, url: str, method: str = "POST",
                                request_example: dict | list | None = None, response_example: dict | list | None = None,
                                timeout: int = 1) -> dict[str, Any]:
    """Cadastra uma fonte de dados REST no SE, como o assistente do menu DI001 (configuração, requisição e resposta).
    Os parâmetros do corpo e do retorno saem dos exemplos JSON (ex.: {"numero": "SPE-00001", "valor": 1500.5}), com
    os tipos deduzidos pelo SE. Sem credencial: não ponha token nem senha na URL nem nos exemplos (credencial é
    cadastrada à parte, no DI004). timeout em minutos (1-120). Mudança de configuração do SE: peça ao usuário a URL,
    o método, os exemplos de envio e de retorno, o identificador e o nome (não invente nenhum deles) e confirme
    antes de cadastrar. Devolve a fonte com os parâmetros lidos de volta."""
    return await datasource.create_rest_source(session(), identifier, name, url, method, request_example,
                                               response_example, timeout)


@tool(annotations=READ_ONLY)
async def se_modeling_access() -> dict[str, Any]:
    """Diz se o usuário logado tem acesso às telas de modelagem de processo (PM022) e de formulário (FO005).
    Sem acesso, o import vai falhar; com acesso, a operação ainda depende do perfil do usuário."""
    return await security.modeling_menus(session())


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Liberar a revisão em edição do formulário {a['identifier']}? Os processos passam a usá-la.")
async def se_release_form(identifier: str, name: str | None = None) -> dict[str, Any]:
    """Libera a revisão em edição do formulário (o mesmo que "Aceitar revisão" > Confirmar). Os processos que
    usam o formulário passam a abrir a revisão nova nas próximas etapas. name: novo nome do formulário (o import
    na revisão não muda o nome)."""
    form = await revision.release_form(session(), identifier, name)
    return {k: form[k] for k in ("idform", "nmform", "status", "cdrevision")}


@tool(annotations=DESTRUCTIVE, confirm=lambda a: None if a['dry_run'] else f"Gravar {len(a['rules'])} regra(s) no formulário {Path(a['form_seform']).name} no SE (substitui as do mesmo evento/campo)?")
async def se_form_rules(form_seform: str, rules: list[dict], dry_run: bool = False) -> list[dict]:
    """Cria as regras do formulário a partir de uma descrição declarativa (sem escrever fórmula).

    form_seform: o arquivo salvo por se_import_form, se_export_form ou se_open_revision; o formulário precisa
    estar em edição (homologado: abra uma revisão com se_open_revision e libere depois com se_release_form).
    Cada regra:
    {"on": "carregar|alterar|clique|salvar", "field": "<campo ou botão, para alterar/clique>",
     "when": <condição, opcional>, "then": <ações>, "else": <ações, opcional>}
    Condição: {"field": "Prioridade", "equals": "Alta"} | "not_equals" | "in": [...] | "not_in": [...] |
    "empty": true/false | "checked": true/false (caixa de seleção) | "before"/"after": "hoje" | {"field": "<data>"}
    (datas) | "gt"/"lt": número; {"step": "Triagem"} ou {"step": [...]}
    (etapa atual do workflow = nome da etapa criada por se_build_process); {"all": [...]} e {"any": [...]}.
    Ações: "enable", "disable", "require", "optional", "show", "hide", "clear" (listas de campos ou de seções;
    ocultar também tira a obrigatoriedade), "fill": {"Campo": "texto" | {"field": "Outro campo"} |
    {"from": "usuario|usuario_login|usuario_matricula|iniciador|iniciador_login|iniciador_matricula|etapa|etapa_nome|instancia|titulo|hoje|agora"}}
    ("hoje" para campo de data; "agora" = data e hora em texto), "fill_once": {...} (igual a fill, só se o campo
    estiver vazio), "append": {"historico": [{"from": "agora"}, " - ", {"from": "etapa"}]} (nova linha num texto
    longo),
    "text": {"idDoRotulo": "texto"}, "alert": "mensagem", "run": ["idDoBotao"],
    "theme": true | {"brand": "#hex", "accent": "#hex"} (aplica o tema visual com as cores da marca — gravadas pelo
    se_build_form(theme=...) ou passadas aqui; sem cores, azul padrão; use no "carregar"; veja sesuite://design-visual).
    "salvar" roda antes de gravar (bom para preencher ou avisar), mas não impede a gravação: para exigir
    um campo use "require".
    Campos são achados pelo identificador da coluna, identificador do item ou rótulo (campo vence seção de
    mesmo nome); seções pelo "id". Grupo de opções: compare pelo texto da opção ("equals": "Outros") e
    "alterar" vale para o clique em qualquer opção. Lista já existente no formulário: lida com VALORLISTA e
    aceita ações (exibir, exigir...), mas não "fill".
    Regras do mesmo evento/campo viram uma fórmula só, que substitui a anterior do evento ("alterar" e "clique" na
    mesma caixa de seleção ou opção são o mesmo evento do SE). Todas passam pelo compilador do SE antes de gravar:
    se uma não compila, nenhuma é gravada.
    Matriz por etapa (item da mesma lista, sem "on", na ordem do processo): {"stages": {"Backlog": {"edit":
    ["secPlanejamento"], "require": ["prazo"]}, ...}, "readonly_others": true, "hide_future": true} — a etapa
    edita só as suas seções, as anteriores ficam só leitura e as seguintes ocultas; regras "carregar" depois dela
    ajustam o resultado. Numa mesma regra, ações de seção vêm antes das de campo (o campo prevalece).
    dry_run=true só devolve as fórmulas geradas, sem gravar.
    Formulário gerado com auxiliary.visible_to: o "carregar" termina com a regra que mostra a área auxiliar só para
    as áreas configuradas. Campo ou botão auxiliar que nenhuma regra usa vira um aviso no fim ({"avisos": [...]}).
    """
    doc = seform.loads(_read(form_seform))
    built = formrules.build_rules(doc, rules)
    warn = formrules.unused_auxiliary(doc, built)
    if dry_run:
        return built + ([{"avisos": warn}] if warn else [])
    saved = await formrules.save_rules(session(), doc, built)
    return [{**res, "source": r["source"]} for res, r in zip(saved, built)] + ([{"avisos": warn}] if warn else [])


@tool(annotations=DESTRUCTIVE, confirm=lambda a: f"Gravar a regra de {a['event']} no formulário {Path(a['form_seform']).name} no SE?")
async def se_form_rule(form_seform: str, event: str, rule: str, field: str | None = None) -> dict[str, Any]:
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


@tool(annotations=READ_ONLY)
def se_document_process(path: str) -> str:
    """Gera a documentação em Markdown de um processo exportado (.procx)."""
    return docs.process_markdown(procx.loads(_read(path)))


@tool(annotations=READ_ONLY)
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


@mcp.resource("sesuite://design-visual", name="design-visual",
              description="Skill de design visual dos formulários (tema da marca, o que evitar, checklist)",
              mime_type="text/markdown")
def recurso_design_visual() -> str:
    text = (Path(__file__).parent / "skill_design" / "SKILL.md").read_text(encoding="utf-8")
    return text.split("---", 2)[2].strip() if text.startswith("---") else text


def main():
    mcp.run()


if __name__ == "__main__":
    main()
