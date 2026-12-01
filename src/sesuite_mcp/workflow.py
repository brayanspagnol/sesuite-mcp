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
from urllib.parse import unquote, unquote_plus

from playwright.async_api import TimeoutError as PlaywrightTimeout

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


async def process_page(s: Session, cdactivity) -> str:
    """Tela de dados do processo sem revisão escolhida: mostra a revisão mais nova (a em andamento, se houver)."""
    r = await s.request("POST", f"{await legacy_prefix(s)}pmapping/pm_activity_ribbon/activity_main_frame.php",
                        form={"action": "2", "cdactivity": str(cdactivity), "cdacttype": "6", "cdrev": "",
                              "fgtype": "1", "visins": "1"})
    return r["body"]


def _alerts(body: str) -> list[str]:
    """Mensagens de alert(...) numa resposta de tela legada (as recusas vêm assim, com HTTP 200), sem as de sucesso."""
    return [m for m in re.findall(r"alert\(\s*['\"]([^'\"]{3,300})", body) if "com sucesso" not in m]


async def release_process(s: Session, identifier: str) -> dict:
    """Libera a revisão em andamento do processo (o mesmo que 'Aceitar revisão' na tela) e confere na tela que ela
    deixou de estar em andamento; recusa vira erro com a mensagem do SE."""
    from .revision import _rev_info  # revision importa este módulo
    info = await process_info(s, identifier)
    pre = await legacy_prefix(s)
    cd = str(info["cdactivity"])
    # abrir a tela do processo registra o contexto da liberação
    page = await process_page(s, cd)
    rev_m = re.search(r"var cdrevision = '(\d+)'", page)
    rev = rev_m.group(1) if rev_m else str(info["cdrevision"])
    before = _rev_info(page)
    if before and "approv" not in before:
        raise SEError(f"o processo {identifier} não tem revisão em andamento para liberar (a {rev} já está liberada?)")
    m = re.search(r"id = 'formSave'[^>]*action = '([^']*)'", page.replace("\\'", "'"))
    if not m:
        raise SEError("tela do processo não trouxe o formulário de liberação (sem permissão ou revisão já liberada?)")
    rev_info = {"approuve": "1", "cdrevision": int(rev), "cdmemberindex": -1,
                "specificactionsid": "ProcessSpecificActions", "cdchecklist": None, "cdfield": cd,
                "isApproved": True, "time": datetime.now().strftime("%H:%M:%S")}
    url = f"{pre}pmapping/pm_activity_ribbon/{html.unescape(m.group(1))}&fgtype=1_1&type=2&executeRevisionOnly=1"
    r = await s.request("POST", url, form={"executeRevInfo": json.dumps(rev_info)})
    if r["status"] != 200:
        raise SEError(f"liberação recusada: HTTP {r['status']}")
    now = None
    for i in range(10):  # a tela legada responde 200 também quando recusa: confere de verdade
        if i:
            await asyncio.sleep(1)
        now = _rev_info(await process_page(s, cd))
        if now and "approv" not in now:
            return {"process": identifier, "cdproc": info["cdactivity"], "revision": int(rev)}
    why = " ".join(_alerts(r["body"])) or (f"a revisão {rev} continua em andamento" if now else
                                           "a tela do processo não trouxe o controle de revisão para conferir")
    raise SEError(f"liberação do processo {identifier} não confirmada: {why}")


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


_FORM_TOKEN = re.compile(r"function load_iframe_frame_form_(\w+)\(\) \{\s*var Param = new Array\(\);\s*"
                         r"Param\.push\(\{name:'ZOOM', value: '([^']+)'\}\)")


async def _save_forms(s: Session, pre: str, task_html: str, values: dict) -> list[str]:
    """Preenche e salva os formulários da etapa. values: {rótulo do campo: valor}. Retorna rótulos não achados."""
    pending = dict(values)
    for oidrev, token in _FORM_TOKEN.findall(task_html):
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


_TASK_READY = """code => { try {
    const r = ribbonFrame, forms = r.listFormsIframe || [];
    return typeof window['executeActivityAction_btnAction_' + code] === 'function' && r.document.readyState === 'complete'
        && typeof r.verify === 'function' && forms.every(f => {
            const div = r.document.getElementById('div_frame_' + f.idframe), doc = r.document.getElementById('frame_' + f.idframe).contentDocument;
            return !div || div.getAttribute('loaded') != 1 || (doc.URL !== 'about:blank' && doc.readyState === 'complete');
        });
} catch (e) { return false } }"""

# lê os campos pelos rótulos e preenche disparando os eventos que as regras de "alterar" escutam
_TASK_FILL = """async values => {
    const wins = (window.listFormsIframe || []).filter(f => f.fgenabled != 1)
        .map(f => document.getElementById('frame_' + f.idframe)).filter(w => w && w.contentWindow).map(w => w.contentWindow);
    for (const w of wins) {  // aviso de regra (op.getAlert) e janela aberta por regra iriam para window.top, o workspace
        if (w.op) w.op.getAlert = m => w.alert(m);
        w.open = url => w.alert('a regra tentou abrir outra janela: ' + url);
    }
    const fields = wins.flatMap(w => [...w.document.querySelectorAll('input[label], textarea[label], select[label]')]);
    const name = e => e.getAttribute('label').trim(), loaded = {}, unknown = [], readonly = [], badopt = [];
    const opts = e => [...e.options].filter(o => o.value).map(o => o.text.trim());
    for (const e of fields) {
        if (e.tagName === 'SELECT') loaded[name(e)] = e.selectedOptions[0]?.value ? e.selectedOptions[0].text.trim() : '';
        else if (e.type !== 'radio') loaded[name(e)] = e.type === 'checkbox' ? e.checked : e.value;
        else if (e.checked) loaded[name(e)] = true;
    }
    for (const [label, text, on] of values) {
        const e = fields.find(x => name(x) === label);
        if (!e) unknown.push(label);
        else if (e.disabled || e.readOnly) readonly.push(label);
        else if (e.type === 'checkbox' || e.type === 'radio') { if (e.checked !== on) e.click(); }
        else if (e.tagName === 'SELECT') {  // lista: as opções (registros da tabela) chegam por AJAX
            const want = String(text).trim();
            for (let i = 0; i < 25 && !opts(e).includes(want); i++) {
                if (i === 0) for (const t of ['focus', 'mousedown', 'click']) e.dispatchEvent(new Event(t, {bubbles: true}));
                await new Promise(r => setTimeout(r, 200));
            }
            const o = [...e.options].find(x => x.value && x.text.trim() === want);
            if (!o) { badopt.push([label, opts(e)]); continue; }
            e.value = o.value;
            for (const t of ['input', 'change', 'blur']) e.dispatchEvent(new Event(t, {bubbles: t !== 'blur'}));
        }
        else {
            e.value = text;
            for (const t of ['input', 'change', 'blur']) e.dispatchEvent(new Event(t, {bubbles: t !== 'blur'}));
        }
    }
    return {loaded, unknown, readonly, badopt};
}"""

# aciona o botão da ação como a faixa faz; o que a tela faria em window.top (no iframe, o workspace) fica aqui
_TASK_RUN = """([code, ms]) => new Promise(done => {
    const f = document.getElementById('form');
    if (verifyCounterSignRequired()) return done({error: 'a etapa pede contrassenha, que só a tela do SE confirma'});
    window.counterSign = {verify: (reason, op, next) => next()};  // sem contrassenha o original só chama next
    window.open = parent.open = url => done({error: 'a tela tentou abrir outra janela: ' + url});
    f.submit = () => {  // envio final como fetch: a resposta é feita para a janela própria da tela
        const save = (f.action.match(/[?&]save=(\\d)/) || [])[1];
        fetch(f.action, {method: 'POST', body: new URLSearchParams(new FormData(f)), credentials: 'include'})
            .then(async r => done({save, status: r.status, body: await r.text()}), e => done({error: String(e)}));
    };
    window.registerAction = (call, name) => {
        parent.executedAction = name;
        if (!/^verify\\('0'/.test(call)) return done({error: 'a ação pede escolher o executor da próxima etapa (outra janela)'});
        try { window.lastAction = call; if (!eval(call)) done({refused: true}); } catch (e) { done({error: String(e)}); }
    };
    parent['executeActivityAction_btnAction_' + code]();
    setTimeout(() => done({error: 'a tela não concluiu a execução em ' + ms / 1000 + ' s'}), ms);
})"""


async def _execute_ui(s: Session, pre: str, record_key: str, task: str, act: dict, values: dict) -> tuple[dict, str]:
    """Executa pela tela da tarefa num iframe invisível: as regras do formulário rodam como para o usuário."""
    vals = [[k, str(v), _truthy(v)] for k, v in values.items()]
    msgs = []
    try:
        async with s.legacy_frame(f"{pre}workflow/wf_gen_instance/wf_gen_instance_data.php?oid={task}"
                                  f"&idprocess={record_key}&typeScreen=2&REF=3") as (outer, msgs):
            try:
                await outer.wait_for_function(_TASK_READY, arg=act["code"], polling=500, timeout=60000)
            except PlaywrightTimeout:
                raise SEError("a tela da etapa não carregou em 60 s (sessão expirada ou etapa sem a ação?)")
            await outer.wait_for_timeout(1000)  # regras de carregar que terminam depois do load
            ribbon = next(f for f in outer.child_frames if f.name == "ribbonFrame")
            form = await ribbon.evaluate(_TASK_FILL, vals)
            if form["readonly"]:
                raise SEError(f"campos só leitura nesta etapa: {form['readonly']}")
            if form["badopt"]:
                raise SEError("; ".join(f"'{lab}' não tem a opção pedida; opções: {ops}" for lab, ops in form["badopt"]))
            res = await ribbon.evaluate(_TASK_RUN, [act["code"], 90000])
    finally:  # a tela monta o apontamento de horas no window.top, que aqui é o workspace
        try:
            await s.page.evaluate("() => document.getElementById('timesheetByActivityContainer')?.remove()")
        except Exception:  # página principal navegando ou fechada
            pass
    why = " ".join(m for m in msgs if m) or "sem mensagem"
    if res.get("error"):
        raise SEError(f"{res['error']}; mensagens: {why}")
    if res.get("refused"):
        raise SEError(f"o SE recusou a ação '{act['name']}': {why}")
    if res["status"] != 200:
        raise SEError(f"execução recusada: HTTP {res['status']}")
    if res["save"] != "2":
        raise SEError(f"a etapa não foi executada, só os dados foram salvos: {why}")
    return {"loaded": form["loaded"], "unknown_fields": form["unknown"], "messages": msgs}, res["body"]


async def _task_page(s: Session, pre: str, record_key: str, task: str) -> str:
    return (await s.request("GET", f"{pre}workflow/wf_task/task_open_activity.php?oid={task}&idprocess={record_key}"
                            f"&typeScreen=2&REF=3&classPath=workflow/wf_instance/class.wf_activity_data.inc&cdprod=39"
                            f"&key=instance&className=wf_activity_data&idProcess={record_key}"))["body"]


def _grid_lines(page: str) -> int:
    return sum(v != "-1" for v in re.findall(r'<tr[^>]*\bvalue="([^"]*)"', page))


async def _grid_rows(s: Session, pre: str, record_key: str, task: str, values: dict) -> tuple[dict, dict]:
    """Linhas de grade em values ({"<título ou id da grade>": [{"<rótulo>": valor}, ...]}): cada linha é gravada
    pelo subformulário da grade, como o botão Novo + Salvar, antes da etapa. Devolve values sem as grades e quantas
    linhas entraram em cada uma."""
    grids = {k: v for k, v in values.items() if isinstance(v, list)}
    if not grids:
        return values, {}
    done = {}
    for _, token in _FORM_TOKEN.findall(await _task_page(s, pre, record_key, task)):
        form = (await s.request("POST", f"{pre}form/efms_exec_html/form_application.php", form={"ZOOM": token}))["body"]
        for ident, title, src in re.findall(r"id='grid_title_(\w+)'>(.*?)</div><iframe[^>]*src='(efms_grid\.php[^']*)'", form, re.S):
            title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
            name = title if title in grids else ident if ident in grids else None
            if name is None:
                continue
            src = f"{pre}form/efms_exec_html/{html.unescape(src)}"
            grid = (await s.request("GET", src))["body"]
            new = re.search(r"efms_exec_frame\.php\?action='\+action\+'(&fgpreview=-1&fgapplication='\+fgapplication\+'[^']*)'", grid)
            keys = [re.search(p, grid) for p in (r"oidreferencegrid=(\w+)';", r"oidentityregowner=(\w+)';", r"oidRevisionForm=(\w+)")]
            if not new or not all(keys):
                raise SEError(f"a grade '{title}' não aceita linhas nesta etapa (só leitura?)")
            ref, owner, sub = (k.group(1) for k in keys)
            before = _grid_lines(grid)
            for row in grids.pop(name):
                frame = (await s.request("GET", f"{pre}form/efms_exec_html/efms_exec_frame.php?action=1"
                                         + new.group(1).replace("'+fgapplication+'", "sesubworkflow")
                                         + f"&fgread=2&oidentityreg=-1&oidreferencegrid={ref}&oidentityregowner={owner}"
                                         f"&oidrevisionform={sub}"))["body"]
                app = re.search(r"/form/efms_exec_html/(form_application\.php\?[^\"'\\ ]+)", frame)
                page = (await s.request("GET", f"{pre}form/efms_exec_html/{app.group(1)}"))["body"] if app else ""
                act = re.search(r"form_application_action\.php\?[^\"' ]+", page)
                if not act:
                    raise SEError(f"o subformulário da grade '{title}' não abriu para incluir linha")
                inputs = _inputs(page)
                fields = [f for f in inputs if re.fullmatch(r"(field|radiogroup)_[0-9a-f]{32}", f["name"])]
                labels = {(f["label"] or "").strip() for f in fields}
                if set(row) - labels:
                    raise SEError(f"grade '{title}': campos {sorted(set(row) - labels)} não existem no subformulário "
                                  f"(campos: {sorted(labels - {''})})")
                body = {f["name"]: str(row[(f["label"] or "").strip()]) if (f["label"] or "").strip() in row
                        else html.unescape(f["value"]) for f in fields}
                listed = next((f["value"] for f in inputs if f["name"] == "item_list"), None)
                body.update(dataset_list="", reference_combobox_list="", reference_zoom_list="", item_file_list="",
                            item_list=listed if listed is not None else ",".join(f["name"].split("_", 1)[1] for f in fields))
                await s.request("POST", f"{pre}form/efms_exec_html/{html.unescape(act.group(0))}&type=2", form=body)
                done[title] = done.get(title, 0) + 1
            if _grid_lines((await s.request("GET", src))["body"]) < before + done[title]:
                raise SEError(f"a grade '{title}' não ficou com as linhas novas (obrigatório vazio no subformulário?)")
    if grids:
        raise SEError(f"grades não achadas no formulário da etapa: {sorted(grids)}")
    return {k: v for k, v in values.items() if not isinstance(v, list)}, done


async def _execute_api(s: Session, pre: str, record_key: str, task: str, act: dict, values: dict) -> tuple[dict, str]:
    """Grava o formulário e posta a ação direto, sem a tela: as regras do formulário não rodam."""
    page = await _task_page(s, pre, record_key, task)
    form = re.search(r'<form name="form" id="form"[^>]*action="([^"]+)"', page)
    suffix = re.search(r"action\+='(&oidprocess=[^']*&save=)'\+type_save", page)
    where = re.search(r"action\+='&_whereautomation=([^']*)'", page)
    if not (form and suffix and where):
        raise SEError("tela da etapa não tem o formato esperado (versão do SE diferente?)")
    missing = await _save_forms(s, pre, page, values)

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
    return {"unknown_fields": missing}, r["body"]


async def execute_step(s: Session, record_key: str, step: str | None = None, action: str = "Avançar",
                       values: dict | None = None, ui: bool = True) -> dict:
    """Executa uma etapa habilitada da instância (preenchendo o formulário) e devolve as próximas etapas.

    step: nome ou identificador da etapa; se omitido, usa a única etapa habilitada.
    values: {rótulo: valor}; grade: {"<título da grade>": [{"<rótulo no subformulário>": valor}, ...]} — as linhas
    são incluídas pelo subformulário antes da etapa (ficam gravadas mesmo se a etapa for recusada).
    ui: executa pela tela da tarefa (num iframe invisível, sem abrir aba), com as regras do formulário, a validação
    dos obrigatórios e o retorno "loaded" (valores depois das regras de carregar). ui=False grava direto pela API,
    sem as regras (reserva para quando a tela não serve).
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
    values, rows = await _grid_rows(s, pre, record_key, task, values or {})
    out, body = await (_execute_ui if ui else _execute_api)(s, pre, record_key, task, act, values)
    if rows:
        out["grid_rows"] = rows
    after = []
    for i in range(10):  # o motor habilita a etapa seguinte de forma assíncrona (alguns segundos)
        await asyncio.sleep(2)
        after = await enabled_steps(s, record_key)
        if not any(x["code"] == st["code"] for x in after) and (after or i >= 4):
            break
    if any(x["code"] == st["code"] for x in after):
        # a mesma etapa de novo (erro de integração indo para o on_error, retorno para ela mesma): a tarefa executada
        # sai da central e vem outra; só a MESMA tarefa ainda pendente quer dizer que a ação não andou
        for _ in range(5):
            if not any(t["task"] == task for t in await my_tasks(s)):
                break
            await asyncio.sleep(2)
        else:
            raise SEError(f"a etapa '{st['name']}' continua habilitada; mensagem do SE: "
                          f"{' '.join(out.get('messages') or _alerts(body)) or 'nenhuma'}")
    return {"executed": st["name"], "action": action, **out,
            "next_steps": [{"name": x["name"], "actions": [a["name"] for a in x["actions"]]} for x in after]}


async def reassign_step(s: Session, record_key: str, step: str, to="me",
                        justification: str = "Reatribuída pelo sesuite-mcp") -> dict:
    """Troca o executor de uma etapa habilitada, como o gestor do workflow faz em Gestão de workflow (WF004) >
    atividade habilitada > Alterar executor. to: "me" (usuário logado) | {"user": "<matrícula>"} |
    {"team": "<identificador da equipe>"}. Exige ser gestor do workflow do processo; confere depois pelo executor
    atual da etapa e, com "me", pela central de tarefas."""
    record_key = str(record_key).strip()
    if to == "me":
        kind, who = "user", "me"
    elif isinstance(to, dict) and len(to) == 1:
        kind, who = next(iter(to.items()))
    else:
        kind, who = None, ""
    who = str(who).strip()
    if kind not in ("user", "team") or not who:
        raise ValueError(f'to inválido: {to!r}; use "me", {{"user": "<matrícula>"}} ou {{"team": "<equipe>"}}')
    steps = [x for x in await enabled_steps(s, record_key) if step in (x["name"], x["identifier"], x["code"])]
    if len(steps) != 1:
        raise SEError("etapa ambígua ou não habilitada; habilitadas: "
                      f"{[x['name'] for x in await enabled_steps(s, record_key)]}")
    st, pre = steps[0], await legacy_prefix(s)
    # o link "Alterar executor" da coluna de atividades do WF004 traz o oid da tarefa
    cols = _json(await s.request("POST", f"{pre}workflow/app/defaultframe/wf_defaultframe_activity_column.php",
                                 form={"records[]": record_key}), "atividades da instância")
    grid = ((cols or {}).get("results") or [{}])[0].get(record_key, {}).get("gridColumns") or "{}"
    links = html.unescape(json.loads(grid).get("activityEnabled") or "")
    m = re.search(rf'idactivity="{st["code"]}"[^>]*?oidtask="(\w+)"[^>]*changeExecutor', links)
    if not m:
        raise SEError(f"a Gestão de workflow não oferece 'Alterar executor' para a etapa '{st['name']}' (só o "
                      "gestor do workflow do processo pode trocar o executor)")
    q = f"idobject={st['code']}&idprocess={record_key}&idtask={m.group(1)}"
    page = (await s.request("GET", f"{pre}workflow/wf_gen_instance/wf_gen_instance_executor_data.php"
                                   f"?id=activityExecutor&{q}"))["body"]
    if "wf_gen_instance_executor_action.php" not in page:
        raise SEError(f"a tela Alterar executor não abriu para a etapa '{st['name']}': "
                      f"{' '.join(_alerts(page)) or 'sem permissão?'}")
    if to == "me":  # o botão "seus dados" do campo usuário traz o código do logado
        me = re.search(r"function fillZoom_nmuser.*?decodeURIComponent\('([^']*)'\)"
                       r".*?getElementById\('cduser'\)\.value = (\d+);", page, re.S)
        if not me:
            raise SEError("a tela Alterar executor não trouxe o usuário logado")
        label, code = unquote(me.group(1)), me.group(2)
    else:  # o mesmo autocompletar do campo, pela matrícula ou identificador da equipe ("ID - Nome")
        tok = re.search(rf"function get_suggsnm{kind}\(bc_value.*?&ZOOM=([^\"]+)\"", page, re.S)
        r = await s.request("POST", f"{pre}common/baseclass/zoom_rpc.php",
                            form={"search": who, "ZOOM": unquote(tok.group(1)) if tok else "", "is_safe_zoom": "2"})
        rows = [(c, unquote_plus(v)) for c, v, *_ in (x.split("|") for x in r["body"].split(";") if "|" in x)]
        hit = [x for x in rows if x[1].split(" - ")[0].strip().upper() == who.upper()]
        if len(hit) != 1:
            raise SEError(f"o SE não achou {'o usuário' if kind == 'user' else 'a equipe'} '{who}' (busca: {len(rows)} "
                          "resultado(s), nenhum com esse identificador exato)")
        code, label = hit[0]
    typ = "3" if kind == "user" else "1"
    body = {f"{p}{k}": "" for k in ("user", "team", "dept", "position")
            for p in ("cd", "nm", "hidden_field_to_reset_name_nm")}
    body.update({f"cd{kind}": code, f"nm{kind}": label, f"hidden_field_to_reset_name_nm{kind}": label,
                 "typeexecutor": typ, "fgtypeexecutor": typ, "justifActivityExecutor": justification,
                 "elms_filters": "", "elms_allfilters": "{}"})
    r = await s.request("POST", f"{pre}workflow/wf_gen_instance/wf_gen_instance_executor_action.php?action=2&type=2"
                                f"&savetype=activityExecutor&{q}&caption=Atividade+habilitada+%3E+Alterar+executor",
                        form=body)
    # executor atual, como a tela Alterar executor carrega: "tipo;cduser;nome;cdteam;..."
    now = (await s.request("POST", f"{pre}workflow/wf_cafe/modal_rpc.php",
                           form={"type": "activityExecutor", "idobject": st["code"]}))["body"].strip().split(";")
    if len(now) < 4 or now[0] != typ or now[1 if kind == "user" else 3] != code:
        why = " ".join(_alerts(r["body"])) or f"HTTP {r['status']}, sem mensagem"
        raise SEError(f"o SE não trocou o executor da etapa '{st['name']}': {why}")
    if to == "me":
        for _ in range(8):  # a central de tarefas é atualizada de forma assíncrona
            if any(t["step"] == st["code"] for t in await my_tasks(s)):
                break
            await asyncio.sleep(2)
        else:
            raise SEError(f"o executor da etapa '{st['name']}' mudou, mas a tarefa não apareceu na central do "
                          "usuário logado")
    return {"step": st["name"], "to": to}
