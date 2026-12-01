"""Fontes de dados REST do SE (menu DI001): listar, ler o esquema e cadastrar pelo assistente da tela, sem abri-lo."""
import html
import json
import re

from .browser import Session
from .api import SEError
from .workflow import _alerts, legacy_prefix

_DIR = "administration/ad_datasource_rest/"
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH")


def _fields(page: str, form: str) -> dict:
    """Campos de um formulário da tela, com os valores que a tela mandaria (como o submit do navegador)."""
    i = page.find(f'id="{form}"')
    if i < 0:
        raise SEError(f"a tela do SE não trouxe o formulário {form}: {' '.join(_alerts(page)) or 'sem mensagem'}")
    out = {}
    for tag, a in re.findall(r"<(input|select)\b([^>]*)>", page[i:page.find("</form>", i)]):
        name = re.search(r"\bname\s*=\s*['\"]([^'\"]*)", a)
        kind = (re.search(r"\btype\s*=\s*['\"]([^'\"]*)", a) or [None, ""])[1]
        if not name or kind in ("file", "checkbox") or name[1].startswith(("bc_", "elms_")):
            continue
        val = re.search(r"\bvalue\s*=\s*(['\"])(.*?)\1", a)
        out[name[1]] = html.unescape(val[2]) if val and tag == "input" else ""
    return out


async def _token(s: Session) -> str:
    return (await s.request("POST", "/softexpert/rest-read/katana/token"))["body"].strip().strip('"')


async def rest_sources(s: Session) -> list[dict]:
    """Fontes REST do ambiente: oid, identificador, nome, método e quantos parâmetros de envio e de retorno."""
    r = await s.request("GET", "/katana/responsive/webservices/rest/datasources?size=1000",
                        headers={"Authorization": f"Bearer {await _token(s)}"})
    if r["status"] != 200:
        raise SEError(f"lista de fontes REST: HTTP {r['status']}")
    data = json.loads(r["body"])
    return data.get("content", data) if isinstance(data, dict) else data


async def rest_source(s: Session, identifier: str) -> dict:
    """Uma fonte pelo identificador exato, com os parâmetros (esquema que a atividade de sistema usa)."""
    src = next((d for d in await rest_sources(s) if d.get("identifier") == identifier), None)
    if not src:
        raise SEError(f"fonte REST '{identifier}' não existe (ou o usuário não a vê)")
    r = await s.request("GET", f"/katana/responsive/webservices/rest/datasources/{src['oid']}/parameters",
                        headers={"Authorization": f"Bearer {await _token(s)}"})
    if r["status"] != 200:
        raise SEError(f"parâmetros da fonte '{identifier}': HTTP {r['status']}")
    # o método (cada fonte tem um) só aparece no campo oculto da tela de configuração, aberta só para ver
    page = (await s.request("GET", f"{await legacy_prefix(s)}{_DIR}datasource_configuration_frame.php?action=2"
                                   f"&oiddatasource={src['oid']}&editPerm=1&view=1"))["body"]
    m = re.search(r"""name\s*=\s*["']methodoid["'][^>]*value\s*=\s*["']([0-9a-fA-F]{32})""", page) or \
        re.search(r"""value\s*=\s*["']([0-9a-fA-F]{32})["'][^>]*name\s*=\s*["']methodoid""", page)
    return {**src, "method_oid": m and m[1], "parameters": json.loads(r["body"])}


async def _step(s: Session, pre: str, name: str, form: str, oid: str, values: dict) -> str:
    page = (await s.request("GET", f"{pre}{_DIR}datasource_{name}_frame.php?action=2&oiddatasource={oid}&editPerm=1"))["body"]
    fields = {**_fields(page, form), **values}
    r = await s.request("POST", f"{pre}{_DIR}datasource_{name}_action.php?action=2&type=2&oiddatasource={oid}&editPerm=1",
                        form=fields)
    if r["status"] != 200 or _alerts(r["body"]):
        raise SEError(f"passo '{name}' da fonte REST: {' '.join(_alerts(r['body'])) or 'HTTP ' + str(r['status'])}")
    return r["body"]


async def create_rest_source(s: Session, identifier: str, name: str, url: str, method: str = "POST",
                             request_example: dict | list | None = None, response_example: dict | list | None = None,
                             timeout: int = 1) -> dict:
    """Cadastra uma fonte REST como o assistente da tela (configuração, requisição e resposta), sem credencial.
    Os parâmetros do corpo e do retorno saem dos exemplos JSON, como na tela. Devolve a fonte com o esquema lido."""
    method = method.upper()
    if method not in METHODS:
        raise ValueError(f"método '{method}' inválido; use {list(METHODS)}")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", identifier):
        raise ValueError("identificador: letras, números, '_' ou '-'")
    if not 1 <= timeout <= 120:
        raise ValueError("timeout: de 1 a 120 minutos")
    if not url.startswith(("http://", "https://")):
        raise ValueError("url: endereço completo com http(s)://")
    pre = await legacy_prefix(s)
    chk = await s.request("POST", f"{pre}{_DIR}datasource_rest_rpc.php?", form={
        "type": "checkid", "table": "EMRESTDATASOURCE", "idwhere": "IDDATASOURCE", "value": identifier, "oiddatasource": ""})
    if chk["body"].strip() == "exist":
        raise SEError(f"já existe uma fonte REST '{identifier}'")
    page = (await s.request("GET", f"{pre}{_DIR}datasource_configuration_frame.php?action=1&oiddatasource=-1&editPerm=1"))["body"]
    fields = {**_fields(page, "fmdatasource"), "iddatasource": identifier, "nmdatasource": name, "dsurl": url,
              "nrtimeout": str(timeout), "fgenabled": "1", "oidcredential": "", "nmcredential": "", "filebox": "",
              "fgupdatephoto": "2"}
    r = await s.request("POST", f"{pre}{_DIR}datasource_configuration_action.php?action=1&type=2&oiddatasource=-1&editPerm=1",
                        form=fields)
    oid = re.search(r"callbackLoad\w*\(\s*['\"]?([0-9a-fA-F]{32})", r["body"])
    if not oid:
        raise SEError(f"o SE não criou a fonte REST: {' '.join(_alerts(r['body'])) or 'HTTP ' + str(r['status'])}")
    oid = oid[1]
    await _step(s, pre, "request", "fmrequest", oid, {
        "methodtype": method, "attribute-list": "[]", "delete-attribute-list": "[]", "loaded-attribute-list": "[]",
        "txrequestbodyexample": json.dumps(request_example, ensure_ascii=False) if request_example is not None else ""})
    await _step(s, pre, "response", "fmresponse", oid, {
        "methodtype": method,
        "txresponsebodyexample": json.dumps(response_example, ensure_ascii=False) if response_example is not None else ""})
    return await rest_source(s, identifier)


# atividade de sistema: o import descarta a integração do .procx gerado (a de um export do SE ele mantém); por isso
# ela é refeita depois do import, na revisão em andamento, com as chamadas do assistente "Utilização de dados externos"
_WIZ = "form/efms_ws_wizard/"
_VALUE = ("value", "fgtypeto", "fgtypefrom", "oidstructform", "oidreference", "oidattribute", "oidentity", "cdattribute",
          "fgmultivalued", "oidreferencegrid", "oidentitygrid", "fgvaluetype", "cdtemplate", "cdindex", "fgfilename")


def system_steps(P: dict) -> list[dict]:
    """Integrações REST das atividades de sistema de um processo do .procx: [{"step", "source", "method", "send",
    "receive", "on_error"}], com as linhas do exportWebservice (envio: campo ou valor fixo; retorno: campo)."""
    E = P.get("exportWebservice") or {}
    cfg, attrs = E.get("webserviceConfig") or {}, E.get("attribute") or {}
    rows = lambda k, cd: sorted((r for r in (E.get(k) or {}).values() if str(r.get("cdws")) == cd),
                                key=lambda r: int(r.get("nrfield03") or 0))
    out = []
    for n in P["itemList"].values():
        w = cfg.get(str(n.get("cdwsconfig"))) if n.get("fgsystemactivity") == "1" else None
        if not w or w.get("fgtype") != "2":
            continue
        cd = str(n["cdwsconfig"])
        line = lambda r: {"param": r.get("oidrestattribute"), "name": r.get("dsobjectpath"), "value": r.get("nmvalue"),
                          "attribute": r.get("oidattribute"), "column": (attrs.get(r.get("oidattribute")) or {}).get("idname")}
        out.append({"step": n.get("idstruct"), "source": w.get("oidrestdatasource"), "method": w.get("oidrestmethod"),
                    "send": [line(r) for r in rows("requestParamConfig", cd)],
                    "receive": [line(r) for r in rows("responseParamConfig", cd)],
                    "on_error": {"1": "ignore", "2": "stop", "3": "event"}.get(n.get("fgexceptionaction"), "ignore")})
    return out


async def _step_codes(s: Session, identifier: str) -> dict:
    """{identificador da etapa: cdstruct} na revisão EM ANDAMENTO do processo (a do import ainda não liberado)."""
    from .workflow import process_info, process_page  # workflow importa api, que este módulo usa
    info = await process_info(s, identifier)
    rev = re.search(r"var cdrevision = '(\d+)'", await process_page(s, info["cdactivity"]))
    if not rev:
        raise SEError(f"{identifier}: revisão em andamento não encontrada")
    wm = (await s.request("GET", f"{await legacy_prefix(s)}pmapping/pm_cafe/cafe_webmodeler.php?cdprocess="
                                 f"{info['cdactivity']}&cdrevision={rev[1]}&fromReact=1&read=1"))["body"]
    out = {}
    for m in re.finditer(r"cafeMergeObjects\(\w+, (\{.*?\})\);", wm):
        d = dict(re.findall(r"'(\w+)':\"?([^\",}]*)\"?", m[1]))
        if d.get("fgsystemactivity") == "1" and d.get("id"):
            out[d["id"]] = d["cdstruct"]
    return out


async def configure_system_step(s: Session, key: str, spec: dict) -> str:
    """Refaz no SE a integração de uma atividade de sistema já importada (cdstruct key): fonte e método, envio,
    retorno e o que fazer no erro, como o assistente grava. Devolve o cdws criado."""
    pre = await legacy_prefix(s) + _WIZ
    post = lambda path, form: s.request("POST", pre + path, form={"fgapplication": "seprocess", "keycode": key, **form})
    r = await post("ws_datasource_method_rpc.php", {"oiddatasource": spec["source"], "oidmethod": spec["method"] or "",
                                                   "fgtype": "2"})
    if r["body"].strip() != "success":
        raise SEError(f"a fonte não foi ligada à etapa: {' '.join(_alerts(r['body'])) or r['body'][:200]}")
    for fgtype, lines in (("1", spec["send"]), ("2", spec["receive"])):
        if not lines:
            continue
        cfg = json.loads((await post("webserviceparamconfig_rpc.php", {"fgType": fgtype}))["body"])
        params = [p for g in cfg["params"] for p in g["params"]]
        for ln in lines:
            p = next((p for p in params if p["oidparam"] == ln["param"]), None) or \
                next((p for p in params if p["nmparam"] == ln["name"]), None)
            if p is None:
                raise SEError(f"a fonte não tem mais o parâmetro '{ln['name']}' (tem: {sorted(p['nmparam'] for p in params)})")
            v = dict.fromkeys(_VALUE)
            if ln["attribute"]:
                opts = json.loads((await post("webserviceparamvalueconfig_rpc.php", {
                    "fgtypeparam": str(p["fgtypeparam"]), "oidattributews": p["oidparam"], "fgType": fgtype,
                    "canSelectGrid": "0", "filterByOidReferenceGrid": "", "canSelectMultivaluedAttribute": "0",
                    "filterByCdAttribute": ""}))["body"])
                fields = [c for t in opts["tabs"] if t["type"] == 3 for root in t["data"] for c in root["child"]]
                c = next((c for c in fields if c["oidattribute"] == ln["attribute"]), None) or \
                    next((c for c in fields if c["label"].split(" - ")[0] == ln["column"]), None)
                if c is None:
                    raise SEError(f"o campo '{ln['column']}' não aparece como opção para '{ln['name']}'")
                v.update(value=c["value"], oidattribute=c["oidattribute"], oidentity=c["oidentity"],
                         fgvaluetype=c.get("fgvaluetype"), fgtypefrom=3 if fgtype == "1" else 1, fgtypeto=1 if fgtype == "1" else 3)
            else:  # valor fixo (só no envio)
                v.update(value=ln["value"], fgtypefrom=2, fgtypeto=1)
            p.update(v, change=True)
        body = {"cdWebserviceConfig": cfg["cdWebserviceConfig"], "webserviceType": cfg["dataSource"]["type"],
                "params": cfg["params"], "deletedParams": [], "paramsPresentationToSave": [], "onlyStrings": cfg["onlyString"]}
        r = await s.request("POST", pre + "webserviceparamconfig_action.php", form={"json": json.dumps(body)})
        if r["status"] != 200 or _alerts(r["body"]):
            raise SEError(f"{'envio' if fgtype == '1' else 'retorno'} não gravado: "
                          f"{' '.join(_alerts(r['body'])) or 'HTTP ' + str(r['status'])}")
    page = (await s.request("GET", pre + f"ws_errorhandling_data.php?fgapplication=seprocess&keycode={key}"))["body"]
    flow = re.search(r"id\s*=\s*['\"]cdexceptionflow['\"][^>]*value\s*=\s*['\"](\d*)", page)
    cdws = re.search(r'cdws:\s*"(\d+)"', page)
    if not cdws:
        raise SEError("a configuração da integração não apareceu na etapa depois de gravada")
    action = {"ignore": "1", "stop": "2", "event": "3"}[spec["on_error"]]
    if action == "3" and not (flow and flow[1]):
        raise SEError("o caminho de erro (on_error) não veio no import: a etapa ficaria sem saída de erro")
    r = await post("ws_errorhandling_action.php", {"fgexceptionaction": action, "cdexceptionflow": flow[1] if flow else "",
                                                  "cdws": cdws[1]})
    if r["status"] != 200 or _alerts(r["body"]):
        raise SEError(f"tratamento de erro não gravado: {' '.join(_alerts(r['body'])) or 'HTTP ' + str(r['status'])}")
    return cdws[1]


async def configure_system_steps(s: Session, identifier: str, P: dict) -> list[dict]:
    """Depois do import (revisão em andamento, antes de liberar): refaz as integrações REST das atividades de sistema
    do processo P (o do .procx importado). [{"step", "cdws"} | {"step", "error"}]: um erro não para as outras."""
    specs = system_steps(P)
    if not specs:
        return []
    codes = await _step_codes(s, identifier)
    out = []
    for spec in specs:
        try:
            key = codes.get(spec["step"])
            if not key:
                raise SEError("a atividade de sistema não está na revisão importada")
            page = (await s.request("GET", f"{await legacy_prefix(s)}{_WIZ}ws_errorhandling_data.php?fgapplication=seprocess"
                                           f"&keycode={key}"))["body"]
            kept = re.search(r'cdws:\s*"(\d+)"', page)
            if kept:  # export do próprio SE: o import manteve a integração
                out.append({"step": spec["step"], "cdws": kept[1], "kept": True})
                continue
            out.append({"step": spec["step"], "cdws": await configure_system_step(s, key, spec)})
        except (SEError, ValueError, KeyError) as e:
            out.append({"step": spec["step"], "error": str(e)})
    return out


async def delete_rest_source(s: Session, identifier: str) -> dict:
    """Exclui uma fonte REST pelo identificador exato, como a tela do DI001; recusa se o SE disser que está em uso."""
    src = next((d for d in await rest_sources(s) if d.get("identifier") == identifier), None)
    if not src:
        raise SEError(f"fonte REST '{identifier}' não existe (ou o usuário não a vê)")
    body = {"json": json.dumps([{"oids": [src["oid"]]}])}
    used = json.loads((await s.request("POST", "/softexpert/json2/RestDataSourceLogic/countDataSourcesByOids",
                                       form=body))["body"]).get("results") or ["0"]
    if used[0] not in ("0", 0):  # a tela pede confirmação extra nesse caso
        raise SEError(f"a fonte REST '{identifier}' está em uso ({used[0]}); não excluída")
    await s.request("POST", "/softexpert/json2/RestDataSourceLogic/deleteDataSourcesByIds", form=body)
    if any(d.get("identifier") == identifier for d in await rest_sources(s)):
        raise SEError(f"o SE não excluiu a fonte REST '{identifier}'")
    return {"deleted": identifier}
