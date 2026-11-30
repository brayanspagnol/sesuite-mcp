"""Busca de instâncias de workflow, em andamento ou encerradas.

Usa a mesma consulta da tela Workflow > Consulta > Workflow (WF022) do SE Suite 2.2.4: POST
/machete/defaultframe/104/<menu>/search traz identificador, título, situação e datas; processo, iniciador,
situação do workflow e etapas habilitadas vêm de .../extra-fields, que só responde com o X-Request-Fingerprint
devolvido pela busca. Mostra as instâncias que o usuário logado pode ver nessa tela.
"""
from datetime import datetime, timezone

from .api import _json
from .browser import NotLoggedIn, Session
from .workflow import process_info

_ROUTE = "/machete/defaultframe/104/201206302/"  # cdIsosystem 104 (Workflow) e menu WF022 (oid "201206302,104")
_EXTRA = ["processModel", "userStart", "activities", "revision"]
_PAGE = 1000  # máximo que a busca devolve por página
STATUS = {"em andamento": 1, "suspensa": 2, "cancelada": 3, "encerrada": 4}
_LABEL = {v: k for k, v in STATUS.items()}

# como Session.request, mas devolve o cabeçalho do fingerprint, que o extra-fields exige
_FETCH = """async ([path, body, headers]) => {
  const r = await fetch(path, {method: 'POST', credentials: 'include', body: JSON.stringify(body),
    headers: Object.assign({'Content-Type': 'application/json'}, headers)});
  return {status: r.status, body: await r.text(), fingerprint: r.headers.get('X-Request-Fingerprint')};
}"""


async def _post(s: Session, path: str, body: dict, headers: dict) -> tuple:
    if not s.page or s.page.is_closed():
        raise NotLoggedIn("navegador do SE Suite não está aberto: use se_login")
    r = await s.page.evaluate(_FETCH, [f"{_ROUTE}{path}", body, headers])
    return _json(r, f"busca de instâncias ({path})"), r["fingerprint"]


def _when(ms) -> str | None:  # o SE manda a hora local do servidor como se fosse UTC
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if ms else None


async def find_instances(s: Session, process: str | None = None, status: str | list[str] | None = None,
                         title: str | None = None, identifier: str | None = None, started_after: str | None = None,
                         limit: int = 200) -> list[dict]:
    """Instâncias de workflow, da mais nova para a mais antiga, inclusive as encerradas.

    process: identificador do processo (ex.: "ZZ-TCLAUDE-DS"). status: "em andamento", "suspensa", "cancelada" ou
    "encerrada" (uma ou lista). title e identifier: trecho do título ou do identificador da instância (ex.: "SPE-0024").
    started_after: data "AAAA-MM-DD" (ou data e hora ISO) de início mínima. limit: no máximo 5000.
    """
    if not 1 <= limit <= 5000:
        raise ValueError("limit deve estar entre 1 e 5000")
    filters = []
    if process:
        cd = (await process_info(s, process))["cdactivity"]
        filters.append({"field": "category", "filter": [
            {"operator": "eq", "type": "activity", "value": {"code": "process", "value": int(cd)}}]})
    if status:
        wanted = [status] if isinstance(status, str) else status
        bad = [x for x in wanted if x.strip().lower() not in STATUS]
        if bad:
            raise ValueError(f"situação inválida {bad}; use {list(STATUS)}")
        filters.append({"field": "fgStatus", "filter": [
            {"operator": "in", "value": [STATUS[x.strip().lower()] for x in wanted]}]})
    for field, text in (("nmProcess", title), ("idProcess", identifier)):
        if text:
            filters.append({"field": field, "filter": [{"operator": "lk", "value": text}]})
    if started_after:
        ms = int(datetime.fromisoformat(started_after).replace(tzinfo=timezone.utc).timestamp() * 1000)
        filters.append({"field": "dhStart", "filter": [{"operator": "gte", "unixDate": ms}]})

    tok = (await s.request("POST", "/softexpert/rest-read/platform/token"))["body"].strip('"')
    auth = {"Authorization": f"Bearer user#{tok}"}
    out, offset = [], 0
    while len(out) < limit:
        page, fp = await _post(s, "search", {
            "filters": filters, "columns": ["idObject", "idProcess", "nmProcess", "fgStatus", "dhStart", "dhFinish"],
            "orders": {"cdProcess": "DESC"}, "offset": offset, "pageSize": min(_PAGE, limit - len(out))}, auth)
        rows = page.get("results") or []
        if not rows:
            break
        extra, _ = await _post(s, "extra-fields", {"columns": _EXTRA}, {**auth, "X-Request-Fingerprint": fp or ""})
        extra = {x["idObject"]: x for x in extra or []}
        for r in rows:
            x = extra.get(r["idObject"], {})
            rev = x.get("revision") or {}
            out.append({
                "identifier": r["idProcess"], "record_key": r["idObject"], "title": r["nmProcess"],
                "process": (x.get("processModel") or {}).get("idProcessModel"),
                "status": _LABEL.get(r["fgStatus"], str(r["fgStatus"])),
                "workflow_status": " - ".join(v.strip() for v in (rev.get("idRevisionStatus"), rev.get("nmRevisionStatus")) if v) or None,
                "started": _when(r["dhStart"]), "finished": _when(r["dhFinish"]),
                "starter": (x.get("userStart") or {}).get("nmUserStart"),
                "enabled_steps": [{"name": a["activityName"], "executor": a.get("executorName")}
                                  for a in x.get("activities") or []]})
        offset = page.get("nextPageOffset")
        if not offset:
            break
    return out
