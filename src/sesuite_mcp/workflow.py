"""Operação de processos e instâncias: liberar revisão, listar etapas e executar etapas.

Reproduz as mesmas requisições que a interface web faz (verificado no SE Suite 2.2.4). As telas
legadas devolvem HTML; daqui só se extraem os parâmetros que o próprio servidor gera.
"""
import asyncio
import html
import json
import re
from datetime import datetime
from html.parser import HTMLParser

from .api import SEError, _json
from .browser import Session

EXEC_TASK_TYPE = 207825  # "Execução de atividade" na central de tarefas


async def legacy_prefix(s: Session) -> str:
    """Prefixo versionado das telas legadas, ex.: /se/v60887/ (muda a cada atualização do SE)."""
    if not getattr(s, "_prefix", None):
        r = await s.request("GET", "/softexpert/workspace")
        m = re.search(r"/se/v\d+/", r["body"])
        if not m:
            raise SEError("não foi possível descobrir o prefixo /se/vNNNNN/ da instalação")
        s._prefix = m.group(0)
    return s._prefix


async def process_info(s: Session, identifier: str) -> dict:
    r = await s.request("POST", "/softexpert/rest/strpc/getPmactrevisionActivityById", json={"idactivity": identifier})
    info = _json(r, "consulta do processo")
    if not info:
        raise SEError(f"processo {identifier} não encontrado")
    return info


async def release_process(s: Session, identifier: str) -> dict:
    """Libera a revisão vigente do processo (o mesmo que 'Aceitar revisão' na tela)."""
    info = await process_info(s, identifier)
    pre = await legacy_prefix(s)
    cd = str(info["cdactivity"])
    # abrir a tela do processo (sem revisão) registra o contexto da liberação e mostra a revisão mais nova,
    # que é a em andamento quando o processo foi reimportado
    page = await s.request("POST", f"{pre}pmapping/pm_activity_ribbon/activity_main_frame.php",
                           form={"action": "2", "cdactivity": cd, "cdacttype": "6", "cdrev": "", "fgtype": "1", "visins": "1"})
    rev_m = re.search(r"var cdrevision = '(\d+)'", page["body"])
    rev = rev_m.group(1) if rev_m else str(info["cdrevision"])
    m = re.search(r"id = 'formSave'[^>]*action = '([^']*)'", page["body"].replace("\\'", "'"))
    if not m:
        raise SEError("tela do processo não trouxe o formulário de liberação (sem permissão ou revisão já liberada?)")
    rev_info = {"approuve": "1", "cdrevision": int(rev), "cdmemberindex": -1,
                "specificactionsid": "ProcessSpecificActions", "cdchecklist": None, "cdfield": cd,
                "isApproved": True, "time": datetime.now().strftime("%H:%M:%S")}
    url = f"{pre}pmapping/pm_activity_ribbon/{html.unescape(m.group(1))}&fgtype=1_1&type=2&executeRevisionOnly=1"
    r = await s.request("POST", url, form={"executeRevInfo": json.dumps(rev_info)})
    if r["status"] != 200:
        raise SEError(f"liberação recusada: HTTP {r['status']}")
    return {"process": identifier, "cdproc": info["cdactivity"], "revision": int(rev)}


async def enabled_steps(s: Session, record_key: str) -> list[dict]:
    r = await s.request("GET", f"/softexpert/rest/v1/workflow/{record_key}/enabled-items")
    return _json(r, "etapas habilitadas") or []


async def _machete(s: Session, path: str, body: dict):
    tok = (await s.request("POST", "/softexpert/rest-read/platform/token"))["body"].strip('"')
    r = await s.request("POST", f"/machete/{path}", json=body, headers={"Authorization": f"Bearer user#{tok}"})
    return _json(r, f"machete {path}")


async def my_tasks(s: Session) -> list[dict]:
    """Etapas de workflow pendentes para o usuário logado."""
    body = {"filters": [{"field": "nrTaskType", "filter": [{"operator": "nin", "value": [109577, 100471]}]}],
            "columns": ["cdTask", "idTask", "idTaskAux", "fgStatus", "nrTask"], "orders": {"cdTask": "ASC"},
            "offset": 0, "pageSize": 500}
    rows = (await _machete(s, "workspace/tasks/search", body)).get("results", [])
    return [{"step": t["idTask"], "record_key": t["idTask"].split("w")[0], "task": t["idTaskAux"]}
            for t in rows if (t.get("nrTask") or {}).get("code") == EXEC_TASK_TYPE]


class _Inputs(HTMLParser):
    """Coleta inputs/textarea/select (nome, valor, atributo label) de um trecho de HTML."""

    def __init__(self):
        super().__init__()
        self.fields, self._text = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input" and a.get("name"):
            self.fields.append({"name": a["name"], "value": a.get("value", ""), "label": a.get("label"),
                                "type": a.get("type"), "checked": "checked" in a})
        elif tag == "textarea" and a.get("name"):
            self._text = {"name": a["name"], "value": "", "label": a.get("label")}
            self.fields.append(self._text)

    def handle_data(self, data):
        if self._text is not None:
            self._text["value"] += data

    def handle_endtag(self, tag):
        if tag == "textarea" and self._text is not None:
            # pelo HTML, a quebra de linha logo após <textarea> não faz parte do valor
            v = self._text["value"]
            self._text["value"] = v[2:] if v.startswith("\r\n") else v[1:] if v.startswith("\n") else v
            self._text = None


def _truthy(v) -> bool:
    return v is True or str(v).strip().lower() in ("1", "true", "sim", "s", "on", "x", "yes")


def _inputs(fragment: str) -> list[dict]:
    p = _Inputs()
    p.feed(fragment)
    return p.fields


async def _save_forms(s: Session, pre: str, task_html: str, values: dict) -> list[str]:
    """Preenche e salva os formulários da etapa. values: {rótulo do campo: valor}. Retorna rótulos não achados."""
    pending = dict(values)
    for oidrev, token in re.findall(r"function load_iframe_frame_form_(\w+)\(\) \{\s*var Param = new Array\(\);\s*"
                                    r"Param\.push\(\{name:'ZOOM', value: '([^']+)'\}\)", task_html):
        page = (await s.request("POST", f"{pre}form/efms_exec_html/form_application.php", form={"ZOOM": token}))["body"]
        m = re.search(r"form_application_action\.php\?[^\"' ]+", page)
        if not m:
            raise SEError("não achei a ação de salvar do formulário da etapa")
        inputs = _inputs(page)
        fields = [f for f in inputs if re.fullmatch(r"(field|radiogroup)_[0-9a-f]{32}", f["name"])]
        body = {}
        for f in fields:
            label = (f["label"] or "").strip()
            if f.get("type") == "checkbox":  # o SE lê o estado do campo oculto <nome>_state (1/0)
                on = _truthy(pending.pop(label)) if label in pending else f["checked"]
                body[f["name"] + "_state"] = "1" if on else "0"
                if on:
                    body[f["name"]] = "on"
            elif f.get("type") == "radio":  # grupo: cada opção tem o próprio rótulo; vale a marcada
                on = _truthy(pending.pop(label)) if label in pending else f["checked"] and f["name"] not in body
                if on:
                    body[f["name"]] = f["value"]
            else:
                body[f["name"]] = str(pending.pop(label)) if label in pending else html.unescape(f["value"])
        listed = next((f["value"] for f in inputs if f["name"] == "item_list"), None)
        body.update(dataset_list="", reference_combobox_list="", reference_zoom_list="", item_file_list="",
                    item_list=listed if listed is not None else ",".join(f["name"].split("_", 1)[1] for f in fields))
        url = f"{pre}form/efms_exec_html/{html.unescape(m.group(0))}&type=2&nrform=form_{oidrev}"
        r = await s.request("POST", url, form=body)
        if r["status"] != 200:
            raise SEError(f"formulário não salvo: HTTP {r['status']}")
    return list(pending)


async def execute_step(s: Session, record_key: str, step: str | None = None, action: str = "Avançar",
                       values: dict | None = None) -> dict:
    """Executa uma etapa habilitada da instância (preenchendo o formulário) e devolve as próximas etapas.

    step: nome ou identificador da etapa; se omitido, usa a única etapa habilitada.
    """
    steps = await enabled_steps(s, record_key)
    if step:
        steps = [x for x in steps if step in (x["name"], x["identifier"], x["code"])]
    if len(steps) != 1:
        raise SEError(f"etapa ambígua ou não habilitada; habilitadas: {[x['name'] for x in await enabled_steps(s, record_key)]}")
    st = steps[0]
    act = next((a for a in st["actions"] if a["name"] == action), None)
    if not act:
        raise SEError(f"a etapa '{st['name']}' não tem a ação '{action}'; ações: {[a['name'] for a in st['actions']]}")
    task = None
    for _ in range(5):  # a central de tarefas é atualizada de forma assíncrona após a etapa ser habilitada
        task = next((t["task"] for t in await my_tasks(s) if t["step"] == st["code"]), None)
        if task:
            break
        await asyncio.sleep(2)
    if not task:
        raise SEError(f"a etapa '{st['name']}' não está atribuída ao usuário logado")

    pre = await legacy_prefix(s)
    page = (await s.request("GET", f"{pre}workflow/wf_task/task_open_activity.php?oid={task}&idprocess={record_key}"
                            f"&typeScreen=2&REF=3&classPath=workflow/wf_instance/class.wf_activity_data.inc&cdprod=39"
                            f"&key=instance&className=wf_activity_data&idProcess={record_key}"))["body"]
    form = re.search(r'<form name="form" id="form"[^>]*action="([^"]+)"', page)
    suffix = re.search(r"action\+='(&oidprocess=[^']*&save=)'\+type_save", page)
    where = re.search(r"action\+='&_whereautomation=([^']*)'", page)
    if not (form and suffix and where):
        raise SEError("tela da etapa não tem o formato esperado (versão do SE diferente?)")
    missing = await _save_forms(s, pre, page, values or {})

    start, end = form.start(), page.find("</form>", form.start())
    body = {f["name"]: html.unescape(f["value"]) for f in _inputs(page[start:end])}
    pid = re.search(r"getElementById\('hidden_idprocess'\)\.value = '([^']*)'", page)
    pnm = re.search(r"getElementById\('hidden_nmprocess'\)\.value = '([^']*)'", page)
    cap = re.search(r"caption\.value = '([^']*)'", page)
    body.update(struct_action=act["code"], hidden_idprocess=pid.group(1) if pid else body.get("hidden_idprocess", ""),
                hidden_nmprocess=pnm.group(1) if pnm else body.get("hidden_nmprocess", ""),
                fgsendactionplanto="0", _windowTitle=cap.group(1) if cap else "")
    action_url = html.unescape(form.group(1)).replace("../../", pre, 1)
    url = f"{action_url}{suffix.group(1)}2&fgsendactionplanto=0&_whereautomation={where.group(1)}&saveIdentification=0"
    r = await s.request("POST", url, form=body)
    if r["status"] != 200:
        raise SEError(f"execução recusada: HTTP {r['status']}")
    after = []
    for i in range(10):  # o motor habilita a etapa seguinte de forma assíncrona (alguns segundos)
        await asyncio.sleep(2)
        after = await enabled_steps(s, record_key)
        if not any(x["code"] == st["code"] for x in after) and (after or i >= 4):
            break
    if any(x["code"] == st["code"] for x in after):
        alert = re.search(r"alert\(['\"]([^'\"]{3,300})", r["body"])
        raise SEError(f"a etapa '{st['name']}' continua habilitada; mensagem do SE: {alert.group(1) if alert else 'nenhuma'}")
    return {"executed": st["name"], "action": action, "unknown_fields": missing,
            "next_steps": [{"name": x["name"], "actions": [a["name"] for a in x["actions"]]} for x in after]}
