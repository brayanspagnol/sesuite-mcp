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
