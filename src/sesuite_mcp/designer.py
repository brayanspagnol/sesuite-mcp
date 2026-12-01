"""Altera um formulário que já existe no SE, no lugar: sem criar outro formulário e sem esvaziar a revisão.

Usa o designer do próprio SE (form/efms_cafe) carregado num iframe invisível da página do MCP. Os itens são
alterados, incluídos e excluídos no cafeItems do designer e gravados de uma vez pela mesma chamada do botão Salvar
(o SE compara a lista com o que está gravado). Coluna nova e dica de coluna vão pela tela de coluna da tabela, com o
botão Salvar dela. Regras, eventos, colunas de grade, consultas e o que o export não carrega ficam como estão.
"""
import time
from contextlib import asynccontextmanager
from pathlib import Path

from . import api, form_patch, revision
from .api import SEError
from .browser import Session
from .formats import seform
from .workflow import legacy_prefix

# campos do item que o designer grava; o resto do item é do SE e tem de ficar igual
FIELDS = ("vlposx", "vlposy", "vlwidth", "vlheight", "nmlabel", "fgrequired", "fgenabled", "fghidden", "nrtaborder",
          "vlfontsize", "nmvalue", "idstruct")
EVENT = {"3": "input", "2": "checkbox", "6": "radiobutton", "17": "textarea", "14": "datepicker", "15": "hour",
         "7": "fieldset", "10": "label", "23": "button"}  # fgtype -> paleta do designer (lista e grade: pelo import)
COLUMN = {"0": ("1", "1"), "1": ("1", "2"), "2": ("1", "3"), "11": ("1", "4"), "3": ("2", None), "13": ("9", None),
          "4": ("3", None), "6": ("4", None), "5": ("5", None), "7": ("6", None)}  # fgtypeattribute -> (tipo, tamanho)
KEEP = ("formulaList", "efstructformEventList", "gridForm", "queryList", "queryParamsList", "referenceList",
        "refSubForm", "entityList")  # partes do export que a edição no lugar não muda
TOL = 2.5  # px: o SE normaliza alturas (campo de texto de 40 volta 38)


def _key(it: dict) -> str:
    return f"id:{it['idstruct']}" if it.get("idstruct") else f"{it.get('fgtype')}:{(it.get('nmlabel') or '').strip()}"


def geometry(doc: dict) -> tuple[dict, list[str]]:
    """Posição, tamanho e fonte de cada item, pela chave identificador/rótulo, e as chaves repetidas (itens sem
    identificador com o mesmo rótulo), que ficam de fora: não dá para saber qual item é qual."""
    out, dup = {}, set()
    for it in doc["form"]["itemList"].values():
        k = _key(it)
        if k in out:
            dup.add(k)
        out[k] = {f: float(it[f]) for f in ("vlposx", "vlposy", "vlwidth", "vlheight", "vlfontsize") if it.get(f)}
    return {k: g for k, g in out.items() if k not in dup}, sorted(dup)


@asynccontextmanager
async def _designer(s: Session, oidrevisionform: str):
    """Frame da tela do designer (cafe_webmodeler.php) com os itens e o conector de gravação carregados."""
    async with s.legacy_frame(f"{await legacy_prefix(s)}form/efms_cafe/main_frame.php?oidrevisionform={oidrevisionform}") as (main, _):
        center = None
        for _ in range(60):
            center = next((f for f in s.page.frames if "cafe_webmodeler.php" in f.url), None)
            try:
                if center and await center.evaluate("() => typeof cafeItems !== 'undefined' && cafeItems.length > 0"):
                    break
            except Exception:  # designer ainda carregando
                pass
            await main.wait_for_timeout(500)
        else:
            raise SEError("o designer do formulário não abriu (permissão ou formulário fora de revisão?)")
        # o conector de gravação do designer carrega depois dos itens
        await center.wait_for_function("() => typeof PMConnector !== 'undefined' && !!PMConnector", polling=500,
                                       timeout=30000)
        if await center.evaluate("() => typeof CAFE_VIEW_MODE !== 'undefined' && !!CAFE_VIEW_MODE"):
            raise SEError("o formulário está só para visualização no designer: abra uma revisão com se_open_revision")
        yield center


# grava como o saveForm do designer, mas sem as funções de window.top (no iframe, top é o workspace)
_SAVE = """new Promise(ok => CafeSaveAndReturnPromise('form/efms_cafe/cafe_action.php',
    {oidentity, oidrevisionform, showDevMode: getStorageItem('showDevMode')}, false,
    {success: (b, st, x) => ok({status: x.status, body: typeof b === 'string' ? b : JSON.stringify(b)}),
     error: x => ok({status: x.status, body: String(x.responseText)})}))"""


def _saved(r: dict) -> None:
    if r["status"] != 200:
        raise SEError(f"o designer recusou a gravação: HTTP {r['status']}")
    if "ERROR" in r["body"]:
        raise SEError(f"o designer recusou a gravação: {r['body'][:300]}")


_LAYOUT = """target => {
    const key = it => it.idstruct ? 'id:' + it.idstruct : it.fgtype + ':' + String(it.nmlabel || '').trim();
    const done = [], missing = [], dup = [], items = cafeItems.filter(i => i.cafeClass === 'cafeItem');
    const count = {};
    for (const it of items) count[key(it)] = (count[key(it)] || 0) + 1;
    for (const it of items) {
        if (count[key(it)] > 1) { dup.push(key(it)); continue; }  // repetida no SE: não move nenhuma
        const g = target[key(it)];
        if (!g) { missing.push(key(it)); continue; }
        const fmt = v => v.toFixed(12);
        // data e hora (tipos 14 e 15): o designer soma 34 px dos ícones ao carregar e tira ao gravar
        const extra = [14, 15].includes(Number(it.fgtype)) ? 34 : 0;
        it.cafeX = g.vlposx; it.cafeY = g.vlposy; it.cafeWidth = g.vlwidth + extra; it.cafeHeight = g.vlheight;
        it.vlposx = fmt(g.vlposx); it.vlposy = fmt(g.vlposy); it.vlwidth = fmt(g.vlwidth); it.vlheight = fmt(g.vlheight);
        if (g.vlfontsize) { it.cafeFontSize = g.vlfontsize; it.vlfontsize = fmt(g.vlfontsize); }
        done.push(key(it));
    }
    return """ + _SAVE + """.then(r => ({done, missing, dup, ...r}));
}"""


async def update_layout(s: Session, oidrevisionform: str, new_doc: dict) -> dict:
    """Aplica o layout de new_doc (gerado por se_build_form com os mesmos identificadores) ao formulário existente."""
    target, dup = geometry(new_doc)
    async with _designer(s, oidrevisionform) as center:
        result = await center.evaluate(_LAYOUT, target)
    _saved(result)
    repeated = set(dup) | set(result["dup"])
    return {"updated": len(result["done"]), "not_in_new_layout": [k for k in result["missing"] if k not in repeated],
            "not_in_form": sorted(set(target) - set(result["done"]) - repeated),
            "repeated_keys": sorted(repeated)}  # itens sem identificador com o mesmo rótulo: ficaram onde estavam


def _events(F: dict) -> dict:
    ev = F.get("efstructformEventList") or {}
    return ev if isinstance(ev, dict) else dict(enumerate(ev))


def plan(old: dict, new: dict) -> dict:
    """O que muda do export (old) para o resultado do form_patch (new): itens a excluir, alterar e incluir, colunas
    novas e dicas de coluna. Recusa o que o designer não faz por aqui (lista, grade, relacionamento ou tabela nova)."""
    O, N = old["form"], new["form"]
    oi, ni = O["itemList"], N["itemList"]
    if any((N.get(k) or None) != (O.get(k) or None) for k in KEEP[2:]):
        raise ValueError("incluir lista ou grade num formulário existente ainda não é feito no lugar: use o arquivo "
                         "(form_seform + save_to) e se_import_form(into_form)")
    add = [it for o, it in ni.items() if o not in oi]
    bad = sorted({it["fgtype"] for it in add} - set(EVENT))
    if bad:
        raise ValueError(f"incluir item do tipo {bad} no lugar ainda não é suportado")
    upd, other = {}, []
    for o, it in ni.items():
        if o in oi:
            c = {k: it.get(k) for k in FIELDS if it.get(k) != oi[o].get(k)}
            if c:
                upd[o] = c
            other += [f"{it.get('idstruct') or o}.{k}" for k in set(it) | set(oi[o])
                      if k not in FIELDS and it.get(k) != oi[o].get(k)]
    if other:
        raise ValueError(f"mudança fora do que o designer grava: {other[:5]}")
    used = {it.get("oidattributemodel") for it in add}
    old_attrs = O["AttListData"]
    return {"delete": [o for o in oi if o not in ni], "update": upd, "add": add,
            "columns": [a for k, a in N["AttListData"].items() if k not in old_attrs and k in used],
            "help": {k: a.get("dshelp") or "" for k, a in N["AttListData"].items()
                     if k in old_attrs and (a.get("dshelp") or "") != (old_attrs[k].get("dshelp") or "")}}


def check(expected: dict, after: dict) -> list[str]:
    """Diferenças entre o export depois da gravação e o esperado (o resultado do form_patch); vazio = no SE mudou só
    o pedido. Itens novos são achados pelo tipo e identificador (ou rótulo)."""
    E, A = expected["form"], after["form"]
    key = lambda it: (it["fgtype"], it.get("idstruct") or (it.get("nmlabel") or "").strip(), it.get("nmvalue") or "")
    by_key, seen, out = {}, set(), []
    for it in A["itemList"].values():
        by_key.setdefault(key(it), []).append(it)
    cols = {a["idname"]: k for k, a in A["AttListData"].items()}
    for o, it in E["itemList"].items():
        got = A["itemList"].get(o) or next(iter(by_key.get(key(it)) or []), None)
        if not got:
            out.append(f"item não está no SE: {key(it)}")
            continue
        seen.add(got["oid"])
        for k in FIELDS:
            a, b = it.get(k), got.get(k)
            if k.startswith("vl") and a is not None and b is not None:
                if abs(float(a) - float(b)) > TOL:
                    out.append(f"{key(it)} {k}: esperado {a}, ficou {b}")
            elif (a or "") != (b or "") and not (k == "nrtaborder" and it["fgtype"] in (seform.PANEL, seform.LABEL)):
                out.append(f"{key(it)} {k}: esperado {a!r}, ficou {b!r}")
        want = E["AttListData"].get(it.get("oidattributemodel") or "")
        if want and cols.get(want["idname"]) != got.get("oidattributemodel"):
            out.append(f"{key(it)}: ligado à coluna errada (esperado '{want['idname']}')")
    out += [f"item a mais no SE: {key(it)}" for o, it in A["itemList"].items() if o not in seen]
    out += [f"item sem camada (nrzindex): {key(it)}" for it in A["itemList"].values() if not it.get("nrzindex")]
    if sorted(map(str, _events(A).values())) != sorted(map(str, _events(E).values())):
        out.append(f"eventos de regra: {len(_events(E))} esperados, {len(_events(A))} no SE")
    out += [f"'{k}' mudou" for k in KEEP if k != "efstructformEventList" and (A.get(k) or None) != (E.get(k) or None)]
    used = {it.get("oidattributemodel") for it in E["itemList"].values()}
    for k, a in E["AttListData"].items():
        b = A["AttListData"].get(k) or A["AttListData"].get(cols.get(a["idname"]) or "")
        if not b:  # o export só traz as colunas que o formulário usa: a do item removido fica na tabela, fora dele
            out += [f"coluna '{a['idname']}' não está no SE"] if k in used else []
        elif (b.get("dshelp") or "") != (a.get("dshelp") or ""):
            out.append(f"dica da coluna '{a['idname']}': esperado {a.get('dshelp')!r}, ficou {b.get('dshelp')!r}")
    return out


async def _column_page(s: Session, path: str, fill: str, arg) -> list[str]:
    """Abre a tela de coluna da tabela num iframe invisível, preenche com o JS fill e grava pelo save(2) dela."""
    async with s.legacy_frame(f"{await legacy_prefix(s)}{path}") as (frame, msgs):
        await frame.wait_for_function("() => typeof save === 'function' && typeof btnsave !== 'undefined'"
                                      " && !!document.getElementById('tipo')", polling=300, timeout=30000)
        await frame.evaluate(fill, arg)
        async with frame.expect_navigation(timeout=60000):
            await frame.evaluate("() => save(2)")
        await frame.wait_for_load_state()
        return list(msgs)


_NEW_COLUMN = """a => {
    const $ = id => document.getElementById(id);
    const put = (id, v) => { const o = window[id + '_']; if (o && o.setValue) o.setValue(v); else $(id).value = v; };
    $('idAttibute').value = a.id; $('nmAttibute').value = a.label; $('textHelp').value = a.help;
    $('tipo').value = a.tipo; change(a.tipo);
    if (a.character) { $('character' + a.character).checked = true; $('character').value = a.character;
                       setMaxLength($('character' + a.character)); }
    if (a.text != null) $('defaultValue').value = a.text;
    if (a.integer != null) put('defaultValueInteger', a.integer);
    if (a.precision != null) put('precisionValueDecimal', a.precision);
    if (a.decimal != null) put('defaultValueDecimal', a.decimal);
    if (a.bool) { $('defaultValueBoolean').checked = true; $('defaultValueBoolean_state').value = '1'; }
}"""


async def create_column(s: Session, oidentity: str, a: dict) -> str:
    """Cria na tabela a coluna do atributo a (gerado pelo form_builder), pela tela de coluna; devolve o oid real."""
    tipo, size = COLUMN[a["fgtypeattribute"]]
    arg = {"id": a["idname"], "label": a["nmlabel"], "help": a.get("dshelp") or "", "tipo": tipo, "character": size,
           "text": a.get("dsdata") or None, "integer": a.get("bndefaultvalue"), "bool": a.get("fgdefaultvalue") == "1",
           "precision": a.get("qtdatalength") if tipo == "3" else None,
           "decimal": float(a["vldefaltvalue"]) if a.get("vldefaltvalue") else None}
    msgs = await _column_page(s, f"form/entity/attribute_data.php?action=1&view=2&oidentity={oidentity}&atributo=1",
                              _NEW_COLUMN, arg)
    oid = (await revision.table_info(s, oidentity))["columns"].get(a["idname"])
    if not oid:
        raise SEError(f"o SE não criou a coluna '{a['idname']}': {' '.join(msgs)[:300] or 'sem mensagem'}")
    return oid


async def set_column_help(s: Session, oidentity: str, oidattr: str, text: str) -> None:
    """Grava a dica (dshelp) de uma coluna que já existe, pela tela de edição da coluna."""
    rows = await revision._rows(s, f"form/entity/entity_attribute_list.php?view=2&oidentity={oidentity}&fgstatus=2")
    value = next((v for v, _ in rows if v.split(";")[0] == oidattr), None)
    if not value:
        raise SEError(f"a coluna {oidattr} não está na tabela do formulário")
    await _column_page(s, f"form/entity/attribute_data.php?action=2&view=2&oidentity={oidentity}&oid={oidattr}"
                          f"&atributo={value.split(';')[1]}",
                       "t => { document.getElementById('textHelp').value = t; }", text)


_APPLY = """p => {
    const byOid = Object.fromEntries(cafeItems.filter(i => i.cafeClass === 'cafeItem').map(i => [i.oid, i]));
    const missing = [...p.delete, ...Object.keys(p.update)].filter(o => !byOid[o]);
    if (missing.length) return {missing};
    const fmt = v => Number(v).toFixed(12);
    const icons = it => [14, 15].includes(Number(it.fgtype)) ? 34 : 0;  // o designer soma 34 px e tira ao gravar
    const set = (it, c) => {
        for (const [k, v] of Object.entries(c)) {
            if (k === 'vlposx') { it.cafeX = Number(v); it.vlposx = fmt(v); }
            else if (k === 'vlposy') { it.cafeY = Number(v); it.vlposy = fmt(v); }
            else if (k === 'vlwidth') { it.cafeWidth = Number(v) + icons(it); it.vlwidth = fmt(v); }
            else if (k === 'vlheight') { it.cafeHeight = Number(v); it.vlheight = fmt(v); }
            else if (k === 'vlfontsize') { it.cafeFontSize = Number(v); it.vlfontsize = fmt(v); }
            else if (k === 'nmlabel') { it.cafeName = v || ''; it.nmlabel = v || ''; }
            else if (k === 'fgrequired') { it.cafeRequired = v === '1'; it.fgrequired = v; }
            else if (k === 'fgenabled') { it.cafeEnabled = v !== '2'; it.fgenabled = v; }
            else if (k === 'fghidden') { it.cafeHidden = v === '1'; it.fghidden = v; }
            else if (k === 'nrtaborder') { it.cafeTab = Number(v) || 0; it.nrtaborder = v; }
            else it[k] = v == null ? '' : v;  // nmvalue, idstruct, oidattributemodel, qtdatalength
        }
    };
    for (const [o, c] of Object.entries(p.update)) set(byOid[o], c);
    const kept = p.delete.filter(o => !cafeDeleteItemByCafeId(byOid[o].cafeId));
    if (kept.length) return {kept};
    for (const a of p.add) {
        const it = cafeCreateItemByName({event: a.event, name: a.fields.nmlabel || ''});
        it.cafeId = cafeGetCafeId(); it.cafeClass = 'cafeItem';
        set(it, a.fields);
        cafeAddItem(it);
    }
    cafeItems.forEach((it, i) => { it.cafeZindex = i; });  // como o redesenho: o SE grava a camada (nrzindex) daqui
    return """ + _SAVE + """;
}"""


def _items_js(p: dict, columns: dict) -> dict:
    """Plano no formato do _APPLY: cada inclusão com o item da paleta e a coluna real."""
    add = []
    for it in p["add"]:
        fields = {k: it.get(k) for k in FIELDS}
        fields.update(idstruct=it.get("idstruct") or "", nmvalue=it.get("nmvalue") or "",
                      oidattributemodel=columns.get(it.get("oidattributemodel"), it.get("oidattributemodel")) or "",
                      qtdatalength=it.get("qtdatalength") or "2")  # o painel de propriedades sempre manda
        add.append({"event": EVENT[it["fgtype"]], "fields": fields})
    return {"delete": p["delete"], "update": p["update"], "add": add}


async def edit_items(s: Session, oidrevisionform: str, p: dict, columns: dict) -> None:
    """Aplica o plano (plan) no cafeItems do designer e grava como o botão Salvar. columns: oid provisório -> real."""
    async with _designer(s, oidrevisionform) as center:
        r = await center.evaluate(_APPLY, _items_js(p, columns))
    if "missing" in r or "kept" in r:
        raise SEError(f"o designer não tem os itens do export (a revisão mudou?): {r}")
    _saved(r)


async def edit_form(s: Session, idform: str, changes) -> dict:
    """Aplica as mudanças do form_patch na revisão em edição de idform, no lugar. Devolve avisos, contagens, as
    diferenças entre o export depois e o pedido (vazio = só mudou o pedido) e o backup do export anterior."""
    form = await revision.find_form(s, idform)
    if not form["editing"]:
        raise SEError(f"o formulário {idform} não tem revisão em edição: abra com se_open_revision")
    rev, ent = form["oidrevisionform"], form["oidentity"]
    raw = await api.export_form(s, rev, ent)
    old = seform.loads(raw)
    new, warnings = form_patch.patch_form(old, changes, in_place=True)
    p = plan(old, new)
    backup = Path.home() / ".cache" / "sesuite-mcp" / "backups" / f"{idform}-{int(time.time())}.seform"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(raw)
    columns = {a["oidattrmodel"]: await create_column(s, ent, a) for a in p["columns"]}
    for oid, text in p["help"].items():
        await set_column_help(s, ent, oid, text)
    await edit_items(s, rev, p, columns)
    after = await api.export_form(s, rev, ent)
    return {"warnings": warnings, "added": len(p["add"]), "updated": len(p["update"]), "removed": len(p["delete"]),
            "new_columns": sorted(a["idname"] for a in p["columns"]), "help_changed": len(p["help"]),
            "differences": check(new, seform.loads(after)), "backup": str(backup), "export": after}
