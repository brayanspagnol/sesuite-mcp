"""Regras de formulário (fórmulas do SE): compiladas e salvas pelo próprio editor do SE Suite.

O editor roda no navegador do MCP: o texto da regra é compilado pelo compilador do SE (o mesmo da tela) e
salvo pela função de salvar da página, que ainda passa pelo compilador do servidor. Assim a regra fica
idêntica à criada à mão, inclusive a tradução de identificadores de campo para os códigos internos.
"""
import asyncio
import re
import urllib.parse as up

from . import api
from .api import SEError
from .browser import Session
from .formats import seform
from .workflow import legacy_prefix

EVENTS = {"carregar": 5, "alterar": 2, "clique": 4}


def _target(doc: dict, field: str | None) -> str | None:
    """OID do item pelo rótulo ou pelo identificador da coluna."""
    if field is None:
        return None
    F = doc["form"]
    cols = {a["oidattrmodel"]: a["idname"] for a in F["AttListData"].values()}
    for oid, it in F["itemList"].items():
        if field in (it.get("nmlabel"), cols.get(it.get("oidattributemodel") or "")):
            return oid
    raise ValueError(f"campo '{field}' não existe no formulário")


async def save_rule(s: Session, form_doc: dict, event: str, source: str, field: str | None = None) -> dict:
    """Cria ou substitui a regra do evento (carregar | alterar <campo> | clique <botão>) do formulário."""
    if event not in EVENTS:
        raise ValueError(f"evento deve ser um de {sorted(EVENTS)}")
    if event != "carregar" and not field:
        raise ValueError(f"o evento '{event}' precisa do campo")
    code, item = EVENTS[event], _target(form_doc, field if event != "carregar" else None)
    refs = seform.form_refs(form_doc)
    rev, ent = refs["revisionformoid"], refs["oidentity"]
    # regra que já existe para o mesmo evento/campo é substituída, não duplicada
    current = seform.loads(await api.export_form(s, rev, ent))["form"]
    events = current["efstructformEventList"]
    existing = next((e for e in (events.values() if isinstance(events, dict) else events)
                     if str(e["fgevent"]) == str(code) and (e.get("oidstructform") or None) == item), None)
    cdformula, event_oid = (existing["cdformula"], existing["oid"]) if existing else ("", "")
    q = {"cdprod": "49", "cdformula": cdformula, "oidstructform": item or "", "oidrevisionform": rev,
         "classname": "formeditor", "idfield": str(code), "cdfield": f"{code},{cdformula},{event_oid},{item or ''},{rev}",
         "view": "2"}
    url = f"{s.base_url}{await legacy_prefix(s)}generic/gn_editor/1.0/editor_data.php?&{up.urlencode(q)}"

    page = await s._ctx.new_page()
    page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))  # alert do SE bloquearia a página
    try:
        await page.goto(url, wait_until="domcontentloaded")  # a tela do editor pode nunca disparar "load"
        await page.wait_for_function("() => window.frames[0] && window.frames[0].seEditor && window.frames[0].seEditor.getCompiler()", timeout=30000)
        await page.evaluate("src => { window.frames[0].document.getElementById('preEditor_tx').value = src }", source)
        # salvar pela própria função do editor: ela chama o compilador do servidor e, se aprovar, grava e
        # recarrega o editor com cdformula=<número>; se reprovar, mostra a mensagem num modal (seAlert)
        save = """() => { window.__seMsg = null;
            window.seAlert = (m, t, cb) => { window.__seMsg = String(m); if (typeof cb === 'function') cb(); };
            const f = window.frames[0];
            f.counterSignParams = typeof getURLParamsToCounterSign === 'function' ? getURLParamsToCounterSign() : '';
            return f.saveForm(2, 2) ? '' : (window.__seMsg || 'o editor recusou a gravação'); }"""
        async with page.expect_response(lambda r: "editor_data.php" in r.url and re.search(r"cdformula=\d+", r.url),
                                        timeout=30000) as reloaded:
            refused = await page.evaluate(save)
            if refused:
                raise SEError("compilador do SE: " + refused.replace("\n", " "))
        cd = re.search(r"cdformula=(\d+)", (await reloaded.value).url).group(1)
        return {"event": event, "field": field, "cdformula": cd, "replaced": bool(existing)}
    finally:
        try:
            await asyncio.wait_for(page.close(), 10)
        except Exception:  # página presa não pode segurar a ferramenta
            pass
