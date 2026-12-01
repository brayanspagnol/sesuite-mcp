"""Revisões de formulários e processos: localizar, abrir uma revisão nova e liberar.

Usa o controle de revisão genérico do SE (o mesmo dos botões "Revisar" e "Aceitar revisão" das telas de dados
do formulário e do processo). Um formulário ou processo homologado só muda numa revisão nova; a versão vigente
continua valendo até a nova ser liberada.
"""
import asyncio
import html
import json
import re
from datetime import datetime

from . import api
from .api import SEError
from .formats import procx
from .browser import Session
from .workflow import _alerts, legacy_prefix, process_info, process_page

_FORM_LIST = ("generic/gn_defaultframe/2.0/defaultframe_list.php?1=1&executionortrack=false&classname=form_frame"
              "&cdprod=49&cdmenu=103267&oid=menu,103267,49,-1,-1")
_ROW = re.compile(r'<tr[^>]*\bvalue="([^"]*)"[^>]*>(.*?)</tr>', re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def _text(cell: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>|&nbsp;?", " ", cell)).strip()


async def _form_row(s: Session, idform: str) -> dict:
    r = await s.request("POST", f"{await legacy_prefix(s)}{_FORM_LIST}",
                        form={"cdview": "-1", "showChild": "", "cdTypeEntity": "", "elms_filters": "",
                              "elms_allfilters": "{}", "bc_quick_filter": idform})
    if r["status"] != 200:
        hint = (" — o login atual não tem acesso à modelagem de formulário (confira com se_modeling_access; numa "
                "licença flutuante sem modelagem, troque em 'Alterar licença de acesso' no SE)") if r["status"] == 401 else ""
        raise SEError(f"listagem de formulários: HTTP {r['status']}{hint}")
    for value, row in _ROW.findall(r["body"]):
        cells = _CELL.findall(row)
        if len(cells) < 8 or _text(cells[5]).upper() != idform.upper():
            continue
        oidrev, oidentity, oidform, cdrev = value.split(";")[:4]
        status = re.search(r'title="([^"]+)"', cells[2])
        return {"idform": _text(cells[5]), "nmform": _text(cells[6]), "status": status.group(1) if status else "",
                "oidrevisionform": oidrev, "oidentity": oidentity, "oidform": oidform, "cdrevision": int(cdrev)}
    raise SEError(f"formulário {idform} não encontrado (ou sem permissão)")


async def find_form(s: Session, idform: str) -> dict:
    """Formulário pelo identificador. oidrevisionform é a revisão em edição, se houver; senão a vigente.

    A listagem (FO005) mostra a revisão vigente; a revisão aberta vem do controle de revisão da tela de dados.
    """
    form = await _form_row(s, idform)
    info = _rev_info(await _form_page(s, form["oidrevisionform"]))
    editing = bool(info and "approv" in info)
    if editing:
        form.update(oidrevisionform=info["objectCode"], cdrevision=int(info["cdrevision"]))
    return {**form, "editing": editing, "_rev": info}


_TABLE_LIST = ("generic/gn_defaultframe/2.0/defaultframe_list.php?1=1&executionortrack=false&classname=entity_frame"
               "&cdprod=49&cdmenu=201417&oid=menu,201417,49,-1,-1")


async def _rows(s: Session, path: str, form: dict | None = None) -> list[tuple[str, list[str]]]:
    """Linhas (value, células) de uma lista legada do SE, sem a linha de "nenhum registro"."""
    r = await s.request("POST" if form else "GET", f"{await legacy_prefix(s)}{path}", form=form)
    if r["status"] != 200:
        raise SEError(f"{path.split('?')[0]}: HTTP {r['status']}")
    return [(v, [_text(c) for c in _CELL.findall(row)]) for v, row in _ROW.findall(r["body"]) if v != "-1"]


async def table_info(s: Session, oidentity: str) -> dict:
    """Colunas {identificador: oidattrmodel}, os rótulos delas e os relacionamentos em que a tabela tem a chave
    estrangeira (listas dela, ou ela como filha de uma grade): [{"oid", "idname", "origin", "destination"}] (origem e
    destino pelo identificador da tabela)."""
    q = f"view=2&oidentity={oidentity}&fgstatus=2"
    cols = await _rows(s, f"form/entity/entity_attribute_list.php?{q}")
    rels = await _rows(s, f"form/entity/entity_relationship_list.php?{q}")
    return {"columns": {c[4]: v.split(";")[0] for v, c in cols if len(c) > 4},
            "labels": {c[4]: c[5] for v, c in cols if len(c) > 5},
            "relationships": [{"oid": v.split(";")[0], "idname": c[3], "origin": c[6], "destination": c[7]}
                              for v, c in rels if len(c) > 7]}


async def find_table(s: Session, ident: str) -> dict:
    """Tabela de formulário pelo identificador exato (o filtro da tela FO014 é "contém"): oidentity e table_info."""
    rows = await _rows(s, _TABLE_LIST, {"cdview": "-1", "elms_filters": "", "elms_allfilters": "{}", "bc_quick_filter": ident})
    hit = next((v.split(";")[0] for v, c in rows if len(c) > 3 and c[3].casefold() == ident.casefold()), None)
    if not hit:
        raise SEError(f"a tabela '{ident}' não existe no SE (ou o usuário não a vê): confira o identificador exato")
    return {"oidentity": hit, **await table_info(s, hit)}


async def table_forms(s: Session, oidentity: str) -> list[dict]:
    """Formulários cuja tabela principal é esta (aba Formulário da tabela): [{"oidform", "idform", "nmform"}]."""
    rows = await _rows(s, f"form/entity/ef_preview_list.php?view=2&oid={oidentity}&fgstatus=2")
    return [{"oidform": v.split(";")[1], "idform": c[3], "nmform": c[4]} for v, c in rows if len(c) > 4 and ";" in v]


async def create_relationship(s: Session, oidentity: str, ident: str, name: str, to_oid: str, to_ident: str) -> str:
    """Cria na tabela oidentity, que fica com a chave estrangeira, o relacionamento com a tabela to_oid (Tabela >
    Relacionamento > Incluir) e devolve o oid. Lista: na tabela do formulário, para a tabela-lista; grade: na tabela
    filha, para a do formulário. O import de formulário não cria relacionamento."""
    pre = await legacy_prefix(s)
    chk = await s.request("POST", f"{pre}form/request/dynamicTableValidator.php", form={"oidEntity": oidentity})
    try:
        allowed = json.loads(chk["body"]).get("results") == [True]
    except (ValueError, AttributeError):
        allowed = False
    if not allowed:
        raise SEError(f"o SE não deixa criar relacionamento na tabela (limite de colunas?): {chk['body'][:200]}")
    r = await s.request("POST", f"{pre}form/entity/entity_relationship_action.php?&caption=Configura%C3%A7%C3%A3o"
                                f"&oidentity={oidentity}&fgstatus=2&action=1&fgmodeler=null&type=2",
                        form={"idrelationship": ident, "nmdescription": name, "configfrom": to_oid, "destination": to_ident,
                              "hidden_field_to_reset_name_destination": to_ident, "elms_filters": "", "elms_allfilters": "{}"})
    rel = next((x for x in (await table_info(s, oidentity))["relationships"] if x["idname"] == ident), None)
    if not rel:
        why = html.unescape(" ".join(_alerts(r["body"]))) or f"HTTP {r['status']}"
        raise SEError(f"o SE não criou o relacionamento '{ident}' com a tabela '{to_ident}': {why}")
    return rel["oid"]


_JS = re.compile(r"""\s*('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[{}\[\],:]|[^\s{}\[\],:'"]+)""", re.S)
_ESC = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


def _js_object(text: str, pos: int):
    """Literal de objeto JS a partir de text[pos] ('{'): chaves sem aspas, textos com ' ou " (com escapes, ':' e
    '};' dentro), vírgula sobrando e nome de variável como valor (vira texto)."""
    out, depth = [], 0
    while True:
        m = _JS.match(text, pos)
        if not m:
            raise ValueError("objeto JS incompleto")
        pos, tok = m.end(), m.group(1)
        if tok[0] in "'\"":
            tok = json.dumps(re.sub(r"\\(u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)", lambda e: chr(int(e[1][1:], 16))
                                    if len(e[1]) > 1 else _ESC.get(e[1], e[1]), tok[1:-1], flags=re.S))
        elif tok in ("}", "]"):
            depth -= 1
            if out and out[-1] == ",":
                out.pop()
        elif tok in ("{", "["):
            depth += 1
        elif tok not in (",", ":", "true", "false", "null") and not re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", tok):
            tok = json.dumps(tok)
        out.append(tok)
        if depth <= 0:
            return json.loads("".join(out))


def _rev_info(page: str) -> dict | None:
    """revInfo do botão de revisão da tela: com 'approv' é revisão aberta; com 'specificActionsClassPath', revisar."""
    for m in re.finditer(r"var revInfo\s*=\s*(?=\{)", page):
        try:
            info = _js_object(page, m.end())
        except ValueError:
            continue
        if isinstance(info, dict):
            return info
    return None


async def _new_revision(s: Session, info: dict) -> dict:
    r = await s.request("POST", f"{await legacy_prefix(s)}exp/generic/revision/revision.php",
                        form={"caption": "310383", "cdrevision": str(info["cdrevision"]), "objectCode": str(info["objectCode"]),
                              "specificActionsClass": info["specificActionsClassPath"], "cdProd": str(info["cdProd"]),
                              "cdisosystem": str(info["cdProd"]), "createNewRevision": "true",
                              "countersign_verification": "", "countersign_reason": ""})
    try:
        body = json.loads(r["body"])
    except ValueError:
        body = None
    if r["status"] != 200 or not body:
        raise SEError(f"o SE não abriu a revisão: HTTP {r['status']} {r['body'][:300]}")
    return body.get("response", {}).get("customParam") or {}


async def _form_page(s: Session, oidrevisionform: str) -> str:
    r = await s.request("GET", f"{await legacy_prefix(s)}form/efms_form_ribbon/form_main_frame.php?action=2"
                               f"&oidrevisionform={oidrevisionform}&fgresponsiveform=0&cdprod=49")
    return r["body"]


async def open_form_revision(s: Session, idform: str) -> dict:
    """Abre uma revisão nova do formulário homologado (ou devolve a que já está em edição)."""
    form = await find_form(s, idform)
    if form["editing"]:
        return {**form, "opened": False}
    if not form["_rev"]:
        raise SEError(f"a tela do formulário {idform} não trouxe o controle de revisão (sem permissão?)")
    await _new_revision(s, form["_rev"])
    new = await find_form(s, idform)
    if not new["editing"]:
        raise SEError("o SE respondeu, mas a revisão nova não apareceu")
    return {**new, "opened": True}


async def release_form(s: Session, idform: str, name: str | None = None) -> dict:
    """Libera a revisão aberta do formulário (o mesmo que 'Aceitar revisão' > Confirmar na tela).

    name: novo nome do formulário, gravado junto com a liberação (o import na revisão não muda o nome)."""
    form = await find_form(s, idform)
    if not form["editing"]:
        raise SEError(f"o formulário {idform} não tem revisão em edição para liberar")
    info = form["_rev"]
    async with s.legacy_frame(f"{await legacy_prefix(s)}form/efms_form_ribbon/form_main_frame.php?action=2"
                              f"&oidrevisionform={form['oidrevisionform']}&fgresponsiveform=0&cdprod=49") as (page, msgs):
        await page.wait_for_function("() => { try { return typeof saveAndExecuteRevision === 'function' &&"
                                     " typeof content_geral.frame_dataOverall.checkReqFields === 'function' &&"
                                     " typeof document.querySelector('#revisionFrame').contentWindow.tk109186 === 'string'"
                                     " } catch (e) { return false } }",
                                     polling=500, timeout=30000)  # raf para com a janela minimizada
        await page.wait_for_load_state("load")
        data = {"approuve": "1", "cdrevision": info["cdrevision"], "cdmemberindex": -1,
                "specificactionsid": info["specificActionsClass"], "cdchecklist": None,
                "cdfield": info["objectCode"], "isApproved": True, "time": datetime.now().strftime("%H:%M:%S")}
        # o que o botão faz depois da confirmação; o envio final vira fetch para a resposta (feita para uma janela
        # própria) não rodar no workspace, que é o window.top do iframe
        if name:
            await page.evaluate("n => { content_geral.frame_dataOverall.document.getElementById('nmform').value = n }", name)
        sent = await page.evaluate("""d => { const f = content_geral.document.getElementById('formSave'); let sent = null;
            f.submit = () => { sent = fetch(f.action, {method: 'POST', body: new URLSearchParams(new FormData(f)),
                credentials: 'include'}).then(async r => ({status: r.status, body: await r.text()})); };
            saveAndExecuteRevision(d);
            return sent || {status: 0, body: ''}; }""", data)
    if sent["status"] != 200:
        why = " ".join(m for m in msgs if m) or (f"HTTP {sent['status']}" if sent["status"] else "a tela não enviou a liberação")
        raise SEError(f"liberação recusada: {why}")
    for _ in range(60):
        now = await find_form(s, idform)
        if not now["editing"]:
            return now
        await asyncio.sleep(1)
    raise SEError("a liberação não terminou em 60 s; confira o formulário na tela")


async def open_process_revision(s: Session, identifier: str) -> dict:
    """Abre uma revisão nova do processo liberado (para editar na tela de modelagem do SE)."""
    info = await process_info(s, identifier)
    rev = _rev_info(await process_page(s, info["cdactivity"]))
    if rev is None:
        raise SEError(f"a tela do processo {identifier} não trouxe o controle de revisão (sem permissão?)")
    if "approv" in rev:
        return {"process": identifier, "cdrevision": rev["cdrevision"], "opened": False}
    await _new_revision(s, rev)
    now = await process_info(s, identifier)
    m = re.search(r"var cdrevision = '(\d+)'", await process_page(s, info["cdactivity"]))
    return {"process": identifier, "cdrevision": int(m.group(1)) if m else now["cdrevision"], "opened": True}


async def delete_instance(s: Session, record_key: str, justification: str) -> dict:
    """Exclui uma instância de workflow (Gestão de workflow > Excluir, com justificativa). Exige a permissão do SE."""
    record_key = str(record_key).strip()
    if not record_key.isdigit():  # a rota aceita vários separados por vírgula: uma por vez, só dígitos
        raise ValueError(f"record_key inválido: {record_key!r} (uma instância por vez, só o número)")
    pre = await legacy_prefix(s)

    async def identifier() -> str:
        page = (await s.request("POST", f"{pre}workflow/wf_management/management_justify_exclusion.php",
                                form={"oids": record_key, "caption": "Gestão de workflow"}))["body"]
        m = re.search(r'name="processId"[^>]*value="([^"]*)"', page)
        return m.group(1) if m else ""
    ident = await identifier()
    if not ident:
        raise SEError(f"instância {record_key} não encontrada (ou sem permissão para excluir)")
    await s.request("POST", f"{pre}workflow/wf_management/management_action.php?action=3"
                            "&caption=Gest%C3%A3o+de+workflow&referrerback=",
                    form={"oid": record_key, "justif": justification})
    if await identifier():  # a mesma tela que achou a instância antes não a acha mais
        raise SEError(f"o SE não excluiu a instância {ident} (sem permissão?)")
    return {"deleted": ident, "record_key": record_key}


async def delete_process(s: Session, identifier: str) -> dict:
    """Exclui o processo (todas as revisões). O SE recusa se o processo ainda tem instâncias."""
    info = await process_info(s, identifier)
    _, data = await api.export_process(s, info["cdactivity"])
    gen = procx.main_process(procx.loads(data))["processData"]["pmactivity"].get("cdgenactivity")
    r = await s.request("GET", f"{await legacy_prefix(s)}generic/gn_activity/1.0/genactivity_action.php?action=3"
                               f"&cdactivity={info['cdactivity']}&cdgenactivity={gen}&fgtype=1"
                               f"&cdrevision={info['cdrevision']}&classname=activity&cdprod=15")
    try:
        await process_info(s, identifier)
    except SEError as e:
        if "não encontrado" in str(e):
            return {"deleted": identifier}
        raise SEError(f"não deu para conferir a exclusão do processo {identifier}: {e}") from e
    why = re.findall(r"alert\(['\"]([^'\"]{0,200})", r["body"])
    raise SEError(f"o SE não excluiu o processo {identifier}: {' '.join(why) or 'veja se ainda há instâncias'}")


async def delete_form(s: Session, idform: str) -> dict:
    """Exclui o formulário. O SE recusa se ele ainda está em uso (ex.: por um processo)."""
    form = await _form_row(s, idform)
    rpc = f"{await legacy_prefix(s)}form/common/entity_action_rpc.php"
    check = await s.request("POST", rpc, form={"action": "7", "oidForm": json.dumps([form["oidform"]])})
    if check["body"].strip() != "SUCCESS":
        raise SEError(f"o SE não permite excluir o formulário {idform}: {check['body'][:200]}")
    r = await s.request("POST", rpc, form={"action": "3", "getFailCount": "1", "form": json.dumps(
        [{"oid": form["oidrevisionform"], "oidForm": form["oidform"], "responsive": False}])})
    if r["body"].strip() != "0":
        raise SEError(f"o SE não excluiu o formulário {idform}: {r['body'][:200]}")
    return {"deleted": form["idform"]}
