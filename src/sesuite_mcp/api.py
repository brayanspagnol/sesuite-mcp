"""Chamadas à API REST interna do SE Suite (as mesmas que a interface web usa).

Verificado no SE Suite 2.2.4 (export 2.02.04). Não é a API pública documentada: pode mudar entre
versões, por isso toda resposta inesperada vira erro com o status e o corpo recebidos.
"""
import asyncio
import base64
import json

from .browser import NotLoggedIn, Session

READ = "/softexpert/rest-read"
IN_PROGRESS = {"CREATING", "IMPORTING", "EXPORTING"}


class SEError(RuntimeError):
    pass


def _json(r: dict, what: str):
    if r["status"] in (401, 403):
        raise NotLoggedIn("sessão do SE Suite expirou: use se_login")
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
    if final["status"] not in ("FINISHED", "FINISHED_WITH_WARNINGS"):
        raise SEError(f"import de {kind} terminou em {final['status']}: {details}")
    return {"status": final["status"], "details": details}


async def import_process(s: Session, data: bytes, name: str = "processo.procx") -> dict:
    # releaseRevision=True foi testado e não cria o processo; a revisão é liberada depois
    return await import_package(s, "process", data, name, {"editForm": False, "editTable": False, "releaseRevision": False})


async def find_process(s: Session, identifier: str) -> dict | None:
    r = _json(await s.request("GET", f"/softexpert/rest/v1/process?id={identifier}"), "busca de processo")
    return next((p for p in r or [] if p.get("id") == identifier), None)


async def export_process(s: Session, cdproc: int | str) -> tuple[str, bytes]:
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
