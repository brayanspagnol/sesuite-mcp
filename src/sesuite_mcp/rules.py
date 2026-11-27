"""Regras de formulário (fórmulas do SE): geradas a partir de uma descrição declarativa ou escritas à mão,
compiladas e salvas pelo próprio editor do SE Suite.

O editor roda no navegador do MCP: o texto da regra é compilado pelo compilador do SE (o mesmo da tela) e
salvo pela função de salvar da página, que ainda passa pelo compilador do servidor. Assim a regra fica
idêntica à criada à mão, inclusive a tradução de identificadores de campo para os códigos internos.

Cada evento (ao carregar, ao salvar, ao alterar um campo, clique em um botão) guarda uma única fórmula; por
isso as regras declarativas do mesmo evento são juntadas em uma fórmula só.
"""
import asyncio
import json
import re
import urllib.parse as up
from pathlib import Path

from . import api
from .api import SEError
from .browser import Session
from .formats import seform
from .workflow import legacy_prefix

EVENTS = {"carregar": 5, "alterar": 2, "clique": 4, "salvar": 6}
CHANGE_EVENT = {seform.CHECKBOX: 4, seform.RADIO: 4, seform.SELECT: 3, "18": 3, "19": 3}  # caixa de seleção e opção usam clique; listas, "ao selecionar"
FIELD_OPS = ("enable", "disable", "require", "optional", "show", "hide", "clear")
# operações de ACAOGRUPO/ACAOITEMGRAFICO: o compilador do servidor só aceita os nomes (número vira vazio)
GROUP_OPS = {"enable": "Habilitar", "disable": "Desabilitar", "require": "Requerido", "optional": "Não requerido",
             "show": "Exibir", "hide": "Ocultar", "clear": "Limpar"}
GRAPHIC_OPS = {k: GROUP_OPS[k] for k in ("enable", "disable", "show", "hide")}
SOURCES = {  # valores do contexto do workflow; o compilador do servidor só aceita o nome da opção, não o número
    "usuario": "USUARIOLOGADO('Nome')", "usuario_login": "USUARIOLOGADO('Login')",
    "iniciador": "INICIADOR('Nome')", "iniciador_login": "INICIADOR('Login')",
    "etapa": "ATIVIDADE('Identificador')", "etapa_nome": "ATIVIDADE('Nome')",
    "instancia": "IDENTIFICADORSESUITE()", "titulo": "TITULOPROCESSO()", "hoje": "HOJE()",
}
CODES = json.loads((Path(__file__).parent / "data" / "formula_codes.json").read_text())


def _items(doc: dict) -> tuple[str, list[dict]]:
    F = doc["form"]
    cols = {a["oidattrmodel"]: a["idname"] for a in F["AttListData"].values()}
    return F["entityList"][F["oidentity"]]["idname"], [
        {"oid": oid, "type": it["fgtype"], "label": it.get("nmlabel"), "id": it.get("idstruct"),
         "column": cols.get(it.get("oidattributemodel") or "")} for oid, it in F["itemList"].items()]


def _find(items: list[dict], name: str) -> dict:
    """Item pelo identificador da coluna, identificador do item ou rótulo (nessa ordem)."""
    for match in (lambda i: name in (i["column"], i["id"]), lambda i: i["label"] == name,
                  lambda i: (i["label"] or "").strip().casefold() == name.strip().casefold()):
        found = [i for i in items if match(i)]
        if len(found) == 1:
            return found[0]
        if found:
            raise ValueError(f"'{name}' é ambíguo ({len(found)} itens); use o identificador da coluna ou da seção")
    raise ValueError(f"'{name}' não existe no formulário")


def _lit(value) -> str:
    s = "true" if value is True else "false" if value is False else str(value)
    if "\n" in s or ("'" in s and '"' in s):
        raise ValueError(f"valor não suportado numa regra (quebra de linha ou aspas simples e duplas): {s!r}")
    return f'"{s}"' if "'" in s else f"'{s}'"


class _Formula:
    """Monta o texto de uma fórmula: variáveis criadas no início (o SE exige variável inicializada antes do SE
    e valor de preenchimento em variável), blocos SE/SENAO/FIM e RETORNO VERDADEIRO no fim."""

    def __init__(self, table: str, items: list[dict]):
        self.table, self.items, self.pre, self.body, self.vars, self.field = table, items, [], [], {}, None

    def var(self, key, expr: str, prefix: str) -> str:
        if key not in self.vars:
            self.vars[key] = f"{prefix}{len(self.vars) + 1}"
            self.pre.append(f"{self.vars[key]} = {expr}")
        return self.vars[key]

    def column(self, name: str) -> str:
        it = _find(self.items, name)
        if not it["column"]:
            raise ValueError(f"'{name}' não é um campo com coluna na tabela")
        return it["column"]

    def read(self, name: str) -> str:
        col = self.column(name)
        return self.var(("campo", col), f"VALORCAMPO('{self.table}';'{col}')", "c")

    def value(self, v) -> str:
        if isinstance(v, dict):
            if "field" in v:
                return self.read(v["field"])
            if v.get("from") in SOURCES:
                return self.var(("ctx", v["from"]), SOURCES[v["from"]], "p")
            raise ValueError(f"valor inválido {v}: use texto, {{'field': campo}} ou {{'from': um de {sorted(SOURCES)}}}")
        return self.var(("lit", str(v)), _lit(v), "p")

    def cond(self, c: dict) -> str:
        if not isinstance(c, dict) or not c:
            raise ValueError(f"condição inválida: {c!r}")
        if "all" in c or "any" in c:
            parts = [self.cond(x) for x in (c.get("all") or c.get("any"))]
            return "(" + (" E " if "all" in c else " OU ").join(parts) + ")"
        if "step" in c:
            steps = c["step"] if isinstance(c["step"], list) else [c["step"]]
            v = self.var(("ctx", "etapa"), SOURCES["etapa"], "p")
            return "(" + " OU ".join(f"{v} = {_lit(s)}" for s in steps) + ")"
        if "field" not in c:
            raise ValueError(f"condição sem 'field', 'step', 'all' ou 'any': {c}")
        v = self.read(c["field"])
        if "equals" in c:
            return f"{v} = {_lit(c['equals'])}"
        if "not_equals" in c:
            return f"{v} <> {_lit(c['not_equals'])}"
        if "in" in c:
            return "(" + " OU ".join(f"{v} = {_lit(x)}" for x in c["in"]) + ")"
        if "not_in" in c:
            return "(" + " E ".join(f"{v} <> {_lit(x)}" for x in c["not_in"]) + ")"
        if "empty" in c:
            return f"({v} = NULO OU {v} = '')" if c["empty"] else f"({v} <> NULO E {v} <> '')"
        if "checked" in c:
            return f"{v} = 'true'" if c["checked"] else f"{v} <> 'true'"
        raise ValueError(f"condição do campo '{c['field']}' sem operador (equals, not_equals, in, not_in, empty, checked)")

    def actions(self, a: dict) -> list[str]:
        unknown = set(a) - {*FIELD_OPS, "fill", "text", "alert", "run"}
        if unknown:
            raise ValueError(f"ação desconhecida: {sorted(unknown)}")
        cols = {op: [] for op in FIELD_OPS}
        groups, graphics, lines = {}, {}, []
        for op in FIELD_OPS:
            for name in ([a[op]] if isinstance(a.get(op), str) else a.get(op) or []):
                it = _find(self.items, name)
                if it["column"]:
                    cols[op].append(it["column"])
                    if op == "hide" and it["column"] not in cols["require"]:  # campo oculto e obrigatório trava a etapa
                        cols["optional"].append(it["column"])
                elif it["id"] and it["type"] == seform.PANEL:
                    groups.setdefault(it["id"], set()).update({GROUP_OPS[op], *((GROUP_OPS["optional"],) if op == "hide" else ())})
                    if op in GRAPHIC_OPS:
                        graphics.setdefault(it["id"], set()).add(GRAPHIC_OPS[op])
                elif it["id"] and op in GRAPHIC_OPS:
                    graphics.setdefault(it["id"], set()).add(GRAPHIC_OPS[op])
                else:
                    raise ValueError(f"'{name}' não aceita '{op}' (seções e botões precisam de identificador)")
        fill_cols, fill_vals = [], []
        for name, v in (a.get("fill") or {}).items():
            fill_cols.append(self.column(name))
            fill_vals.append(self.value(v))
        if any(cols.values()) or fill_cols:
            args = [f"'{','.join(dict.fromkeys(cols[op]))}'" for op in FIELD_OPS] + ["''", f"'{','.join(fill_cols)}'"]
            lines.append(f"x = ACAO({';'.join(args + fill_vals)})")
        for gid, ops in groups.items():
            lines.append(f"x = ACAOGRUPO('{gid}';'{','.join(sorted(ops, key=list(GROUP_OPS.values()).index))}';'')")
        for gid, ops in graphics.items():
            lines.append(f"x = ACAOITEMGRAFICO('{gid}';'{','.join(sorted(ops, key=list(GROUP_OPS.values()).index))}';'')")
        for name, v in (a.get("text") or {}).items():
            it = _find(self.items, name)
            if not it["id"]:
                raise ValueError(f"'{name}' precisa de identificador para receber texto")
            lines.append(f"x = ACAOITEMGRAFICO('{it['id']}';'';{self.value(v)})")
        if a.get("alert"):
            lines.append(f"x = ALERT({_lit(a['alert'])})")
        for name in ([a["run"]] if isinstance(a.get("run"), str) else a.get("run") or []):
            it = _find(self.items, name)
            if it["type"] != seform.BUTTON or not it["id"]:
                raise ValueError(f"'{name}' não é um botão com identificador")
            lines.append(f"x = EXECUTESCRIPT('{it['id']}';'4')")
        return lines

    def add(self, rule: dict):
        then = self.actions(rule.get("then") or {})
        if not then:
            raise ValueError(f"regra sem ação em 'then': {rule}")
        if "when" not in rule:
            self.body += then + [""]
            return
        other = self.actions(rule.get("else") or {}) or ["x = 0"]  # o SE exige instrução no SENAO
        ind = lambda ls: ["     " + l for l in ls]
        self.body += [f"SE({self.cond(rule['when'])})", *ind(then), "SENAO", *ind(other), "FIM", ""]

    def text(self) -> str:
        return "\n".join(["// gerado pelo sesuite-mcp", *self.pre, "", *self.body, "RETORNO VERDADEIRO"])


def build_rules(doc: dict, rules: list[dict]) -> list[dict]:
    """Regras declarativas -> uma fórmula por evento/campo: [{"event", "field", "source"}]."""
    table, items = _items(doc)
    groups: dict[tuple, _Formula] = {}
    for r in rules:
        event = r.get("on")
        if event not in EVENTS:
            raise ValueError(f"'on' deve ser um de {sorted(EVENTS)}: {r}")
        field = r.get("field") if event in ("alterar", "clique") else None
        if event in ("alterar", "clique") and not field:
            raise ValueError(f"o evento '{event}' precisa de 'field': {r}")
        key = (event, _find(items, field)["oid"] if field else None)
        groups.setdefault(key, _Formula(table, items))
        groups[key].field = field
        groups[key].add(r)
    return [{"event": e, "field": f.field, "source": f.text()} for (e, _), f in groups.items()]


def decode(text: str, doc: dict | None = None) -> str:
    """Fórmula exportada (com códigos $NNNNNN e marcadores de campo) -> texto legível."""
    text = re.sub(r"\$(\d{6})", lambda m: CODES.get(m.group(1), m.group(0)), text or "")
    if doc:
        F = doc["form"]
        ex = F.get("exportFormula") or {}
        marks = {}
        for oid, mark in (ex.get("markAttribList") or {}).items():
            a = next((a for a in F["AttListData"].values() if oid in (a["oid"], a["oidattrmodel"])), None)
            if a:
                marks[mark] = a["idname"]
        for oid, mark in (ex.get("markEntityList") or {}).items():
            e = F["entityList"].get(oid)
            if e:
                marks[mark] = e["idname"]
        if marks:
            text = re.sub(r"[0-9a-f]{32}_\d+", lambda m: marks.get(m.group(0), m.group(0)), text)
    return text.replace("\r\n", "\n").strip()


def existing_rules(doc: dict) -> list[dict]:
    """Regras gravadas num formulário exportado, legíveis: [{"event", "field", "source"}]."""
    F = doc["form"]
    names = {v: k for k, v in EVENTS.items()}
    names.update({3: "alterar", 6: "salvar"})
    events = F.get("efstructformEventList") or []
    formulas = F.get("formulaList") or {}
    formulas = formulas if isinstance(formulas, dict) else {f["cdformula"]: f for f in formulas}
    out = []
    for e in (events.values() if isinstance(events, dict) else events):
        it = F["itemList"].get(e.get("oidstructform") or "", {})
        f = formulas.get(e["cdformula"]) or formulas.get(str(e["cdformula"])) or {}
        out.append({"event": names.get(int(e["fgevent"]), f"evento {e['fgevent']}"),
                    "field": it.get("nmlabel") or it.get("idstruct"), "source": decode(f.get("txformula"), doc)})
    return out


async def save_rule(s: Session, form_doc: dict, event: str, source: str, field: str | None = None) -> dict:
    """Cria ou substitui a fórmula do evento (carregar | salvar | alterar <campo> | clique <botão>)."""
    if event not in EVENTS:
        raise ValueError(f"evento deve ser um de {sorted(EVENTS)}")
    if event in ("alterar", "clique") and not field:
        raise ValueError(f"o evento '{event}' precisa do campo")
    item = _find(_items(form_doc)[1], field) if event in ("alterar", "clique") else None
    code = CHANGE_EVENT.get(item["type"], 2) if event == "alterar" else EVENTS[event]
    item = item and item["oid"]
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
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), asyncio.ensure_future(d.accept())))  # alert travaria a página
    try:
        await page.goto(url, wait_until="domcontentloaded")  # a tela do editor pode nunca disparar "load"
        await page.wait_for_function("() => window.frames[0] && window.frames[0].seEditor && window.frames[0].seEditor.getCompiler()", timeout=30000)
        await page.evaluate("src => { window.frames[0].document.getElementById('preEditor_tx').value = src }", source)
        # salvar pela própria função do editor: ela chama o compilador do servidor e, se aprovar, grava e
        # recarrega o editor com cdformula=<número>; se reprovar, mostra a mensagem num modal (seAlert)
        save = """() => { const msgs = [];
            const cap = (m, t, cb) => { msgs.push(String(m)); if (typeof cb === 'function') cb(); };
            for (const w of [window, window.frames[0]]) { w.seAlert = cap; w.alert = cap; }
            const f = window.frames[0];
            f.counterSignParams = typeof getURLParamsToCounterSign === 'function' ? getURLParamsToCounterSign() : '';
            return f.saveForm(2, 2) ? '' : (msgs.join(' ') || 'o editor recusou a gravação'); }"""
        async with page.expect_response(lambda r: "editor_data.php" in r.url and re.search(r"cdformula=\d+", r.url),
                                        timeout=30000) as reloaded:
            refused = await page.evaluate(save)
            if refused:
                raise SEError("compilador do SE: " + " ".join([refused, *dialogs]).replace("\n", " "))
        cd = re.search(r"cdformula=(\d+)", (await reloaded.value).url).group(1)
        return {"event": event, "field": field, "cdformula": cd, "replaced": bool(existing)}
    finally:
        try:
            await asyncio.wait_for(page.close(), 10)
        except Exception:  # página presa não pode segurar a ferramenta
            pass
