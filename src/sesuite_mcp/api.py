"""Chamadas à API REST interna do SE Suite (as mesmas que a interface web usa).

Verificado no SE Suite 2.2.4 (export 2.02.04). Não é a API pública documentada: pode mudar entre
versões, por isso toda resposta inesperada vira erro com o status e o corpo recebidos.
"""
import asyncio
import base64
import json
import time
from pathlib import Path

from .browser import NotLoggedIn, Session
from .formats import procx, seform

READ = "/softexpert/rest-read"
IN_PROGRESS = {"CREATING", "IMPORTING", "EXPORTING"}


class SEError(RuntimeError):
    pass


def _json(r: dict, what: str):
    if r["status"] == 401:
        raise NotLoggedIn("sessão do SE Suite expirou: use se_login")
    if r["status"] == 403:
        raise SEError(f"{what}: sem permissão no SE (HTTP 403)")
    if r["status"] >= 400:
        raise SEError(f"{what}: HTTP {r['status']} {r['body'][:300]}")
    try:
        return json.loads(r["body"]) if r["body"] else None
    except ValueError:
        raise SEError(f"{what}: resposta não é JSON (sessão expirada?): {r['body'][:200]}")


async def upload(s: Session, data: bytes, name: str) -> str:
    r = _json(await s.request("POST", "/softexpert/rest/v1/file/upload", file=("file", name, data)), "upload")
    if r.get("status") != "success":
        raise SEError(f"upload recusado: {r}")
    return r["filehash"]


async def _poll(s: Session, url: str, what: str, timeout: float = 300) -> dict:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        st = _json(await s.request("GET", url), what)
        if st["status"] not in IN_PROGRESS:
            return st
        if loop.time() > deadline:
            raise SEError(f"{what}: tempo esgotado no status {st['status']}")
        await asyncio.sleep(2)


async def import_package(s: Session, kind: str, data: bytes, name: str, options: dict) -> dict:
    """kind: 'process' ou 'responsiveform'. Retorna o status final e os detalhes do import."""
    base = f"{READ}/v1/{kind}/import"
    filehash = await upload(s, data, name)
    started = _json(await s.request("PUT", f"{base}/{filehash}", json=options), f"import de {kind}")
    final = await _poll(s, f"{base}/{started['oid']}/status", f"import de {kind}")
    details = _json(await s.request("GET", f"{base}/{started['oid']}/details"), "detalhes do import")
    if final["status"] == "WAITING_USER":
        deps = _json(await s.request("GET", f"{base}/{started['oid']}/dependencies"), "dependências do import")
        await s.request("PUT", f"{base}/{started['oid']}/cancel")
        raise SEError(f"o import precisa de mapeamento de dependências (ainda não suportado): {deps}")
    await s.request("PUT", f"{base}/{started['oid']}/finish")
    if details.get("type") == "PROCESS_REVISION_IN_PROGRESS":
        raise SEError(f"o processo {details.get('parameters')} já tem uma revisão em andamento (de um import anterior): "
                      "libere-a com se_release_process e importe de novo")
    if final["status"] not in ("FINISHED", "FINISHED_WITH_WARNINGS"):
        raise SEError(f"import de {kind} terminou em {final['status']}: {details}")
    return {"status": final["status"], "details": details}


async def import_process(s: Session, data: bytes, name: str = "processo.procx") -> dict:
    """Importa um .procx; o processo principal fica com a revisão em andamento (libere com release_process). Os
    processos filhos de subprocesso que vêm no pacote ganham uma revisão nova a cada import e são liberados aqui:
    "children" diz a revisão liberada de cada um (ou o erro, se a liberação falhou). As atividades de sistema com
    integração REST no arquivo são configuradas na revisão em andamento: "systems" = [{"step", "cdws"} |
    {"step", "error"}] (com erro, a etapa ficou sem integração: corrija antes de liberar)."""
    from .datasource import configure_system_steps  # datasource e workflow importam este módulo
    from .workflow import release_process
    doc = procx.loads(data)
    procx.check_children(doc)  # sem o export do filho o SE descartaria a etapa de subprocesso calado
    main = procx.main_process(doc)
    # releaseRevision=True foi testado e não cria o processo; a revisão é liberada depois
    out = await import_package(s, "process", data, name, {"editForm": False, "editTable": False, "releaseRevision": False})
    children = []
    for P in procx.processes(doc):
        if P is not main:
            ident = P["processData"]["pmactivity"].get("idactivity")
            try:
                children.append(await release_process(s, ident))
            except SEError as e:
                children.append({"process": ident, "error": str(e)})
    # a integração da atividade de sistema não sobrevive ao import do .procx gerado: refeita aqui, antes de liberar
    systems = await configure_system_steps(s, main["processData"]["pmactivity"].get("idactivity"), main)
    return {**out, **({"children": children} if children else {}), **({"systems": systems} if systems else {})}


async def find_process(s: Session, identifier: str) -> dict | None:
    r = _json(await s.request("GET", f"/softexpert/rest/v1/process?id={identifier}"), "busca de processo")
    return next((p for p in r or [] if p.get("id") == identifier), None)


async def export_process(s: Session, cdproc: int | str) -> tuple[str, bytes]:
    from .workflow import legacy_prefix  # workflow importa este módulo
    # a tela do SE confere antes de exportar; sem isso o job da API só termina em ERROR, sem o motivo
    chk = await s.request("GET", f"{await legacy_prefix(s)}pmapping/rest/ExportProcessCheck.php?cdProcess={cdproc}")
    if chk["status"] != 200:
        try:
            why = json.loads(chk["body"]).get("message")
        except (ValueError, AttributeError):
            why = None
        raise SEError(f"export do processo {cdproc} recusado: {why or 'HTTP ' + str(chk['status'])} (a lista 'process' "
                      "da segurança precisa dar ao usuário o controle 'salvar_localmente')")
    base = f"{READ}/v1/process/export"
    job = _json(await s.request("GET", f"{base}/{cdproc}"), "export de processo")
    st = await _poll(s, f"{base}/{job['oid']}/status", "export de processo")
    if st["status"] != "READY_TO_DOWNLOAD":
        raise SEError(f"export de processo terminou em {st['status']}")
    r = await s.request("GET", f"{base}/{cdproc}/download/{job['oid']}", binary=True)
    if r["status"] != 200:
        raise SEError(f"download do export: HTTP {r['status']}")
    name = (r["disposition"] or "").split("filename=")[-1].strip('"') or f"{cdproc}.procx"
    return name, base64.b64decode(r["body"])


async def start_workflow(s: Session, process_id: str, title: str) -> dict:
    r = await s.request("POST", "/softexpert/rest/v1/workflow", json={"processId": process_id, "workflowTitle": title})
    body = json.loads(r["body"]) if r["body"].startswith("{") else {"Detail": r["body"][:300]}
    if body.get("Status") != "SUCCESS":
        raise SEError(f"workflow não iniciado (código {body.get('Code')}): {body.get('Detail')}")
    return {"instance": body["RecordID"], "record_key": body["RecordKey"], "first_task": body.get("TaskKey")}


_IMPORT_WEBSERVICE = {"webserviceConfig": [], "itemWithWebservice": [], "struct": [], "entity": [], "reference": [], "attribute": [],
                      "dataSourceStrategy": {"restDataSource": {"dataSource": [], "method": []},
                                             "soapDataSource": {"dataSource": [], "method": []}},
                      "webserviceError": {"message": None, "requestParam": [], "responseParam": []}}


async def import_form(s: Session, doc: dict, into: dict | None = None) -> dict:
    """Importa um formulário (o mesmo que o assistente FO005 > Importar faz no último passo).

    Sem into: cria um formulário novo, com tabela e campos novos; a categoria da tabela precisa existir no ambiente
    (por isso o formulário-modelo deve ser exportado do próprio ambiente).
    into = {"oidrevisionform", "oidentity"} de uma revisão EM EDIÇÃO de um formulário existente ("Utilizar formulário
    existente" no assistente): os itens da revisão são apagados e substituídos pelos do doc; a tabela continua a
    mesma, as colunas de mesmo identificador são reaproveitadas (os dados ficam) e as novas são criadas.
    """
    F = json.loads(json.dumps(doc["form"]))
    rev = next(iter(F["formData"].values()))
    main = F["oidentity"]
    if F.get("gridForm") or any(it["fgtype"] == seform.GRID for it in F["itemList"].values()):
        raise SEError("import de formulário com grade ainda não é suportado (lista sim)")
    lists = await _list_targets(s, F, into)  # antes de esvaziar a revisão: tabela ou coluna errada para aqui
    own = {k: a for k, a in F["AttListData"].items() if a["oidentity"] == main}
    if into:
        raw = await export_form(s, into["oidrevisionform"], into["oidentity"])
        current = seform.loads(raw)["form"]
        columns = {a["idname"]: k for k, a in current["AttListData"].items()}
        # o import esvazia a revisão antes: guarda o export para restaurar se o import falhar
        backup = Path.home() / ".cache" / "sesuite-mcp" / "backups" / f"{rev['idform']}-{int(time.time())}.seform"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(raw)
        await _clear_form(s, into["oidrevisionform"])
        F["entityList"][main].update(newoidentity=into["oidentity"], newentityname=F["entityList"][main]["idname"])
        entity_to = {main: into["oidentity"]}
        att_to = {k: columns.get(a["idname"], "") for k, a in own.items()}
        target = {"operation": "exist", "oidrevisionform": into["oidrevisionform"]}
    else:
        e = F["entityList"][main]
        e.update(newoidentity="", newentityname=f"{e['idname']} - {e['nmdisplayname']}")
        entity_to = {main: ""}
        att_to = {k: "" for k in own}
        target = {"operation": "new", "oidrevisionform": ""}
    if lists:
        entity_to.update(lists["entities"])
        att_to.update(lists["columns"])
        F["refListTo"] = lists["relationships"]
    F.update(categoryListTo={k: k for k in F["categoryList"]}, entityListTo=entity_to, attListTo=att_to,
             importWebservice=_IMPORT_WEBSERVICE, newFormData={**target, "idform": rev["idform"], "nmform": rev["nmform"]})
    F["exportWebservice"]["di"] = []
    payload = base64.b64encode(json.dumps({"form": F}, ensure_ascii=False).encode()).decode()
    saved_at = f" A revisão foi esvaziada antes; o conteúdo anterior está em {backup}." if into else ""
    try:
        r = await s.request("POST", "/se/form/efms_import_wizard/import_form_action_save.php",
                            form={"json": json.dumps({"objectform": payload}), "onlyNewDataSet": "2"})
        body = _json(r, "import de formulário")
    except Exception as e:  # sessão caída, timeout ou recusa: diz onde ficou o conteúdo anterior
        raise SEError(f"{e}{saved_at}") from e
    if not body or body.get("status") != "SUCCESS":
        raise SEError(f"import de formulário recusado: {r['body'][:300]}{saved_at}")
    oidrev, oident = body.get("oidRevisionForm") or (into or {}).get("oidrevisionform"), \
        body.get("oidEntity") or (into or {}).get("oidentity")
    if not oidrev or not oident:
        raise SEError(f"o SE aceitou o import mas não devolveu o formulário criado: {r['body'][:200]}")
    if lists and "" in lists["relationships"].values():  # formulário novo: a tabela agora existe para ligar as listas
        return await import_form(s, doc, {"oidrevisionform": oidrev, "oidentity": oident})
    return {"form": rev["idform"], "oidrevisionform": oidrev, "oidentity": oident}


async def _list_targets(s: Session, F: dict, into: dict | None) -> dict | None:
    """Liga as tabelas-lista, as colunas exibidas e os relacionamentos do arquivo aos que existem no SE, pelo
    identificador; ajusta entityList (newoidentity) em F. O import não cria relacionamento: num formulário existente
    (into) o que falta é criado antes; num formulário novo vai vazio e import_form refaz o import depois de criar."""
    from .revision import create_list_relationship, find_table, table_info  # revision importa este módulo
    main = F["oidentity"]
    if len(F["entityList"]) == 1:
        return None
    ents, cols, rels = {}, {}, {}
    for k, e in F["entityList"].items():
        if k == main:
            continue
        t = await find_table(s, e["idname"])
        ents[k] = t["oidentity"]
        e.update(newoidentity=t["oidentity"], newentityname=e["idname"])
        for ak, a in F["AttListData"].items():
            if a["oidentity"] == k:  # coluna que falta seria criada na tabela-lista: recusa antes
                if a["idname"] not in t["columns"]:
                    raise SEError(f"a coluna '{a['idname']}' não existe na tabela '{e['idname']}' (colunas: "
                                  f"{', '.join(sorted(t['columns']))})")
                cols[ak] = t["columns"][a["idname"]]
    have = (await table_info(s, into["oidentity"]))["relationships"] if into else []
    for rk, r in (F.get("referenceList") or {}).items():
        if r["oidentityto"] != main or r["oidentityfrom"] not in ents:
            raise SEError(f"relacionamento '{r['idname']}' não é de lista (tabela-lista → tabela do formulário)")
        table = F["entityList"][r["oidentityfrom"]]["idname"]
        same = next((h for h in have if h["idname"].casefold() == r["idname"].casefold()), None)
        if same and same["destination"].casefold() != table.casefold():
            raise SEError(f"a tabela do formulário já tem o relacionamento '{r['idname']}' com a tabela "
                          f"'{same['destination']}': use outro identificador no campo de lista")
        if not same and into:
            same = {"oid": await create_list_relationship(s, into["oidentity"], r["idname"], r["nmdescription"] or r["idname"],
                                                          ents[r["oidentityfrom"]], table)}
        rels[rk] = same["oid"] if same else ""
    return {"entities": ents, "columns": cols, "relationships": rels}


async def _clear_form(s: Session, oidrevisionform: str) -> None:
    """Esvazia a revisão antes do import em formulário existente (o assistente exige e faz o mesmo)."""
    rpc = "/se/form/common/export_form_rpc.php"
    r = await s.request("POST", rpc, form={"type": "checkFormIsEmpty", "oidrevisionform": oidrevisionform})
    if r["body"].strip() == "1":
        return
    r = await s.request("POST", rpc, form={"type": "deleteDatasForm", "oidrevisionform": oidrevisionform})
    if r["body"].strip() != "1":
        raise SEError(f"o SE não esvaziou a revisão do formulário: {r['body'][:200]}")


async def export_form(s: Session, oidrevisionform: str, oidentity: str) -> bytes:
    r = await s.request("POST", "/se/form/efms_export/export_form.php", binary=True,
                        form={"oidrevisionform": oidrevisionform, "oidentity": oidentity})
    if r["status"] != 200:
        raise SEError(f"export de formulário: HTTP {r['status']}")
    return base64.b64decode(r["body"])
