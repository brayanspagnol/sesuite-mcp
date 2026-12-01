"""Altera um formulário exportado (.seform) no lugar: o layout (inclusive o feito à mão no SE) e as regras ficam.

Ao contrário de gerar o formulário de novo com o form_builder, mexe só no que foi pedido. O SE decide pela posição
quem pertence a cada seção, então a hierarquia sai da geometria: o item pertence ao menor quadro (seção ou
subgrupo) que contém o centro dele. Incluir um campo abre espaço: o que está abaixo na seção desce, a seção cresce
e o que vem abaixo dela desce o mesmo tanto; na página só se move a faixa horizontal da seção (a área auxiliar à
direita fica). Ao fim, nenhum par de itens pode passar a se sobrepor.
"""
import copy
import re
import secrets
from collections import defaultdict

from . import form_builder, layout, rules
from .formulas import _find, _group, _items
from .formats import seform

EPS, TOL = 1.0, 8.0  # TOL: item que invade a borda de baixo do quadro em até 8 px ainda conta como abaixo dele
ICONS = {seform.DATE: 34, "15": 34}  # calendário e relógio ficam fora da caixa
NATURAL = {"1": seform.TEXT, "3": seform.TEXT, "4": seform.TEXT, "2": seform.TEXTAREA, "6": seform.DATE, "5": "15",
           "7": seform.CHECKBOX}  # tipo do atributo -> item comum desse tipo
SETTABLE = ("required", "readonly", "help")


def _num(it: dict, k: str) -> float:
    return float(it.get(k) or 0)


def _rect(it: dict, icons: bool = False) -> tuple:
    x, y = _num(it, "vlposx"), _num(it, "vlposy")
    return x, y, x + _num(it, "vlwidth") + (ICONS.get(it["fgtype"], 0) if icons else 0), y + _num(it, "vlheight")


def _union(rects) -> tuple:
    rects = list(rects)
    return min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects)


def _inside(a: tuple, b: tuple) -> bool:
    return b[0] <= a[0] + EPS and b[1] <= a[1] + EPS and a[2] <= b[2] + EPS and a[3] <= b[3] + EPS


def _parents(items: dict) -> dict:
    """Quadro de cada item: o menor quadro maior que ele que contém o centro dele (None = página)."""
    panels = [(o, _rect(it)) for o, it in items.items() if it["fgtype"] == seform.PANEL]
    out = {}
    for o, it in items.items():
        x0, y0, x1, y1 = _rect(it)
        cx, cy, area = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) * (y1 - y0)
        best = min((((p[2] - p[0]) * (p[3] - p[1]), k) for k, p in panels if k != o and p[0] <= cx <= p[2]
                    and p[1] <= cy <= p[3] and (p[2] - p[0]) * (p[3] - p[1]) > area), default=None)
        out[o] = best and best[1]
    return out


def _kids(parent: dict) -> dict:
    kids = defaultdict(list)
    for o, p in parent.items():
        kids[p].append(o)
    return kids


def _subtree(kids: dict, o: str) -> list:
    out, todo = [], [o]
    while todo:
        out.append(todo.pop())
        todo += kids.get(out[-1], [])
    return out


def overlaps(doc: dict) -> set:
    """Pares de itens que se sobrepõem (item dentro de um quadro não conta)."""
    rs = sorted(((_rect(it, True), o) for o, it in doc["form"]["itemList"].items()), key=lambda r: r[0][1])
    out = set()
    for i, (a, oa) in enumerate(rs):
        for b, ob in rs[i + 1:]:
            if b[1] >= a[3] - EPS:
                break
            if b[0] < a[2] - EPS and a[0] < b[2] - EPS and not _inside(a, b) and not _inside(b, a):
                out.add(frozenset((oa, ob)))
    return out


def _vcross(r: tuple, top: float, bot: float) -> bool:
    return r[1] < bot - EPS and r[3] > top + EPS


def _members(items: dict, kids: dict, container, near: tuple) -> list:
    """Filhos diretos do quadro; na página, só os da mesma faixa horizontal."""
    return [o for o in kids[container] if container or (_rect(items[o])[0] < near[2] and _rect(items[o])[2] > near[0])]


def _row(items: dict, members: list, top: float, bot: float) -> tuple:
    """Faixa vertical da linha: junta quem cruza a faixa até ninguém mais cruzar (nada fica pela metade)."""
    grew = True
    while grew:
        grew = False
        for o in members:
            r = _rect(items[o])
            if _vcross(r, top, bot) and (r[1] < top or r[3] > bot):
                top, bot, grew = min(top, r[1]), max(bot, r[3]), True
    return top, bot


def _make_room(items: dict, parent: dict, container, line: float, dy: float, column: tuple):
    """Desloca dy o que começa abaixo de line no quadro; o quadro cresce dy e, subindo, o que vem abaixo de cada
    quadro pai também se desloca. dy negativo fecha espaço."""
    kids = _kids(parent)
    skip, cur = None, container
    while True:
        for c in kids[cur]:
            r = _rect(items[c])
            if c != skip and r[1] >= line - TOL and (cur or (r[0] < column[1] and r[2] > column[0])):
                for o in _subtree(kids, c):
                    items[o]["vlposy"] = layout._fmt(_num(items[o], "vlposy") + dy)
        if cur is None:
            return
        p = items[cur]
        line = _rect(p)[3]
        p["vlheight"] = layout._fmt(_num(p, "vlheight") + dy)
        skip, cur = cur, parent[cur]
        if cur is None:
            column = _rect(p)[0], _rect(p)[2]


def _rule_refs(doc: dict, needles=(), labels=()) -> list[tuple]:
    """[(evento, item da regra, linha)] das regras que citam um identificador (coluna, seção, botão) ou rótulo
    (o rótulo diferencia maiúsculas: 'Status' no texto, não a coluna 'status')."""
    F = doc["form"]
    ev = F.get("efstructformEventList") or {}
    out = []
    for e, r in zip(ev.values() if isinstance(ev, dict) else ev, rules.existing_rules(doc)):
        for line in r["source"].splitlines():
            if any(n and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", line, re.I) for n in needles) or \
                    any(lb and re.search(rf"(?<!\w){re.escape(lb)}(?!\w)", line) for lb in labels):
                out.append((e, f"{r['event']}{' ' + r['field'] if r['field'] else ''}", line.strip()[:160]))
                break
    return out


def _caption(items: dict, options: list, label: str):
    """Legenda de um grupo de opções gerado (título com o rótulo logo acima da primeira opção), se houver."""
    first = min((_rect(items[o]) for o in options), key=lambda r: (r[1], r[0]))
    near = [(abs(first[1] - _rect(it)[3]) + abs(first[0] - _rect(it)[0]), o) for o, it in items.items()
            if it["fgtype"] == seform.LABEL and (it.get("nmlabel") or "").strip() == (label or "").strip()
            and _rect(it)[3] <= first[1] + 6]
    best = min(near, default=None)
    return best[1] if best and best[0] < 60 else None


def _target(doc: dict, name: str) -> tuple[dict, list[str], dict | None]:
    """Item achado pelo nome (coluna, identificador ou rótulo), os itens dele (opções e legenda) e o atributo."""
    F = doc["form"]
    info = _items(doc)[1]
    it = _find(info, name)
    oids = [g["oid"] for g in _group(info, it)]
    attr = F["AttListData"].get(F["itemList"][it["oid"]].get("oidattributemodel") or "")
    if it["type"] == seform.RADIO and len(oids) > 1 and attr:
        cap = _caption(F["itemList"], oids, attr.get("nmlabel"))
        oids += [cap] if cap else []
    return it, oids, attr


def _clone(doc: dict, spec: dict) -> tuple[layout.Node, list[dict], dict | None]:
    """Itens e atributo do campo novo, gerados pelo form_builder com o próprio formulário como modelo."""
    F = doc["form"]
    shown = {it.get("oidattributemodel"): it["fgtype"] for it in F["itemList"].values() if it.get("fghidden") != "1"}
    # o form_builder clona o primeiro atributo de cada tipo: primeiro os ligados a um campo comum e visível
    attrs = sorted(F["AttListData"].items(), key=lambda kv: shown.get(kv[1]["oidattrmodel"]) != NATURAL.get(kv[1]["fgtypeattribute"]))
    tpl = {**doc, "form": {**F, "AttListData": dict(attrs), "formulaList": [], "efstructformEventList": []}}
    field = {k: v for k, v in spec.items() if k not in ("hidden", "newline")}
    try:
        G = form_builder.build_form(tpl, "PATCH", "patch", "patch",
                                    [{"title": "x", "id": "secPatchTmp", "fields": [field]}])["form"]
    except ValueError as e:
        raise ValueError(str(e).replace("formulário-modelo", "formulário (os tipos são copiados dos campos dele)")) from None
    order = list(G["itemList"].values())  # ordem do layout: seção temporária, itens do campo, área auxiliar
    start = next(i for i, it in enumerate(order) if it.get("idstruct") == "secPatchTmp")
    end = next(i for i, it in enumerate(order) if it.get("idstruct") == "secAuxiliar")
    new = order[start + 1:end]
    rev = next(iter(F["formData"].values()))["oid"]
    kind = spec.get("type", "text")
    foreign = kind in ("list", "grid")
    for it in new:
        it.update(oidrevisionform=rev, fghidden="1" if spec.get("hidden") else "2", oiddatasetmodel=None,
                  **({} if foreign else {"oidreference": None, "oidattmodeltoview": None, "oidsubform": None}))
    if kind == "radio":
        new[0]["idstruct"] = None  # a legenda herdaria o identificador do título que serviu de modelo
    if foreign:
        _merge_foreign(F, G, new[0])
        return layout.Node(kind, new, size=spec.get("size"), height=spec.get("height"), label=spec.get("label") or ""), new, None
    attr = next(iter(G["AttListData"].values()), None)
    if attr:
        attr["oidentity"] = F["oidentity"]
    node = layout.Node(kind, new, size=spec.get("size"), height=spec.get("height"), columns=spec.get("options_columns"),
                       label=spec.get("label") or spec.get("text") or "", font=spec.get("font"))
    return node, new, attr


def _merge_foreign(F: dict, G: dict, item: dict):
    """Lista ou grade nova: traz do formulário gerado o relacionamento, a outra tabela, as colunas usadas e (grade) as
    colunas da grade, reaproveitando tabela e colunas que o formulário já tem. O import liga tudo aos OIDs reais."""
    ref = G["referenceList"][item["oidreference"]]
    refs = F.get("referenceList") or {}  # export sem lista traz []
    if any(r["idname"] == ref["idname"] for r in refs.values()):
        raise ValueError(f"o formulário já tem o relacionamento '{ref['idname']}': use outro identificador no campo")
    grid = item["fgtype"] == seform.GRID
    table = G["entityList"][ref["oidentityto"] if grid else ref["oidentityfrom"]]
    ent = next((k for k, e in F["entityList"].items() if k != F["oidentity"] and e["idname"] == table["idname"]), table["oid"])
    F["entityList"].setdefault(ent, table)

    def column(oid: str) -> str:
        c = G["AttListData"][oid]
        k = next((k for k, a in F["AttListData"].items() if a["oidentity"] == ent and a["idname"] == c["idname"]), oid)
        F["AttListData"].setdefault(k, {**c, "oidentity": ent})
        return k
    src, dst = (F["oidentity"], ent) if grid else (ent, F["oidentity"])
    F["referenceList"] = {**refs, ref["oid"]: {**ref, "oidentityfrom": src, "oidentityto": dst}}
    if grid:
        cols = {k: {**c, "oidentitymodel": ent, "oidattributemodel": column(c["oidattributemodel"])}
                for k, c in G["gridForm"].items() if c["oidstructform"] == item["oid"]}
        F["gridForm"] = {**(F.get("gridForm") or {}), **cols}
        F["refSubForm"] = {**(F.get("refSubForm") or {}), item["oidsubform"]: F["referenceList"][ref["oid"]]}
    else:
        item["oidattmodeltoview"] = column(item["oidattmodeltoview"])
    for k, cfg in (("referenceConfigFromList", ref["oidconfigfrom"]), ("referenceConfigToList", ref["oidconfigto"])):
        F[k] = {**(F.get(k) or {}), cfg: G[k][cfg]}


def _tabbable(it: dict) -> bool:
    return bool(it.get("oidattributemodel") or it.get("oidreference")) or it["fgtype"] == seform.BUTTON


def _tab(it: dict) -> int:
    v = str(it.get("nrtaborder") or "")
    return int(v) if v.isdigit() else 0


def _insert(F: dict, new: list[dict], after_tab: int, z: str):
    """Põe os itens novos na tabulação logo depois de after_tab e na camada z."""
    n = sum(map(_tabbable, new))
    for it in F["itemList"].values():
        if _tabbable(it) and _tab(it) > after_tab:
            it["nrtaborder"] = str(_tab(it) + n)
    for it in new:
        if _tabbable(it):
            after_tab += 1
            it["nrtaborder"] = str(after_tab)
        it["nrzindex"] = z
        F["itemList"][it["oid"]] = it


def _add(doc: dict, spec: dict, warn: list):
    F, items = doc["form"], doc["form"]["itemList"]
    field = spec.get("field") or {}
    if field.get("type") == "group":
        raise ValueError("incluir subgrupo não é suportado: inclua os campos um a um")
    taken = {a["idname"].casefold() for a in F["AttListData"].values()} | \
        {(it.get("idstruct") or "").casefold() for it in items.values()}
    if (field.get("id") or "").casefold() in taken:
        raise ValueError(f"'{field.get('id')}' já existe no formulário (coluna ou item); escolha outro identificador")
    shown = {(it.get("nmlabel") or "").strip().casefold() for it in items.values()
             if it.get("fghidden") != "1" and it["fgtype"] not in (seform.PANEL, seform.LABEL)}
    if field.get("hidden") and (field.get("label") or "").strip().casefold() in shown:
        raise ValueError(f"campo auxiliar com o rótulo de um campo visível ('{field.get('label')}'): nas regras use o "
                         "campo visível (auxiliar é só o que não aparece na tela)")
    node, new, attr = _clone(doc, field)
    if field.get("type") == "radio" and any((it.get("idstruct") or "").casefold() in taken for it in new[1:]):
        raise ValueError(f"os identificadores das opções de '{field['id']}' ({field['id']}1...) já existem no formulário")
    parent = _parents(items)
    kids = _kids(parent)
    if "after" in spec:
        _, anchor, _ = _target(doc, spec["after"])
        container = parent[anchor[0]]
        while container and set(kids[container]) <= set(anchor):  # campo sozinho no próprio quadro: o quadro é o campo
            anchor = [container, *_subtree(kids, container)]
            container = parent[container]
        a = _union(_rect(items[o]) for o in anchor)
        members = _members(items, kids, container, a)
        _, bot = _row(items, members, a[1], a[3])
        after_tab = max((_tab(items[o]) for o in anchor if _tabbable(items[o])), default=0)
        z = max((items[o].get("nrzindex") or "0" for o in anchor if items[o]["fgtype"] != seform.PANEL), key=int, default=None)
    elif "section" in spec:
        sec = _find(_items(doc)[1], spec["section"])
        if sec["type"] != seform.PANEL:
            raise ValueError(f"'{spec['section']}' não é uma seção (quadro)")
        container = sec["oid"]
        members = kids[container]
        bot = max((_rect(items[o])[3] for o in members), default=None)
        sub = _subtree(kids, container)
        after_tab = max((_tab(items[o]) for o in sub if _tabbable(items[o])), default=0)
        z = max((items[o].get("nrzindex") or "0" for o in members), key=int, default=None)
    else:
        raise ValueError('"add" precisa de "after": "<campo>" ou "section": "<id da seção>"')
    c = _rect(items[container]) if container else None
    if members:
        gx0 = min(_rect(items[o])[0] for o in members)
        gx1 = c[2] - (gx0 - c[0]) if c else max(_rect(items[o], True)[2] for o in members)
        below = [_rect(items[o])[1] for o in members if _rect(items[o])[1] >= bot - EPS]
        y, gap = (min(below), min(below) - bot) if below else (bot + layout.ROW_GAP, layout.ROW_GAP)
    else:  # seção vazia
        gx0, gx1 = c[0] + layout.PAD, c[2] - layout.PAD
        y, gap = c[1] + (layout.LEGEND if items[container].get("nmlabel") else layout.PAD), layout.PAD
    col_w = (gx1 - gx0 - (layout.COLS - 1) * layout.GAP) / layout.COLS
    span = layout.span_of(node, col_w)
    h = layout._place(node, gx0, y, span * col_w + (span - 1) * layout.GAP)
    dy = h + gap if members else max(0.0, y + h + gap - c[3])
    if dy:
        _make_room(items, parent, container, y, dy, (gx0, gx1))
    _insert(F, new, after_tab, z or (str(int(items[container].get("nrzindex") or 0) + 1) if container else "5"))
    if attr:
        F["AttListData"][attr["oidattrmodel"]] = attr


def _remove(doc: dict, name: str, warn: list):
    F, items = doc["form"], doc["form"]["itemList"]
    it, gone, attr = _target(doc, name)
    if it["type"] == seform.PANEL:
        raise ValueError(f"'{name}' é uma seção: tire os campos dela (a seção vazia pode ficar ou sair pelo SE)")
    parent = _parents(items)
    kids = _kids(parent)
    container = parent[gone[0]]
    while container and set(kids[container]) <= set(gone):  # quadro que só tinha este campo sai junto
        gone.append(container)
        container = parent[container]
    gone = set(gone)
    needles = [attr["idname"]] if attr else []
    needles += [items[o].get("idstruct") for o in gone if items[o].get("idstruct")]
    ev = F.get("efstructformEventList") or {}
    for e, r in zip(ev.values() if isinstance(ev, dict) else ev, rules.existing_rules(doc)):
        if e.get("oidstructform") in gone:
            warn.append(f"regra '{r['event']} {r['field']}' era do item removido e saiu junto")
    for e, where, line in _rule_refs(doc, needles):
        if e.get("oidstructform") not in gone:
            warn.append(f"regra '{where}' cita '{name}', que saiu do formulário (a coluna continua na tabela): {line}")
    keep = {k: e for k, e in (ev.items() if isinstance(ev, dict) else enumerate(ev)) if e.get("oidstructform") not in gone}
    if len(keep) != len(ev):
        F["efstructformEventList"] = keep if isinstance(ev, dict) else list(keep.values())
        used = {str(e["cdformula"]) for e in keep.values()}
        fl = F.get("formulaList") or {}
        F["formulaList"] = {k: f for k, f in fl.items() if str(k) in used} if isinstance(fl, dict) else \
            [f for f in fl if str(f["cdformula"]) in used]
    r = _union(_rect(items[o]) for o in gone)
    for o in gone:
        del items[o]
    parent = _parents(items)
    members = _members(items, _kids(parent), container, r)
    if any(_vcross(_rect(items[o]), r[1], r[3]) for o in members):
        return  # dividia a linha com outros itens: fica o espaço vazio na linha
    below = [_rect(items[o])[1] for o in members if _rect(items[o])[1] >= r[3] - EPS]
    above = [_rect(items[o])[3] for o in members if _rect(items[o])[3] <= r[1] + EPS]
    if not (below or above):
        return
    line, dy = (min(below), r[1] - min(below)) if below else (r[3], max(above) - r[3])
    before, saved = overlaps(doc), {o: (i["vlposy"], i["vlheight"]) for o, i in items.items()}
    _make_room(items, parent, container, line, dy, (r[0], r[2]))
    if overlaps(doc) - before:
        for o, (y, h) in saved.items():
            items[o].update(vlposy=y, vlheight=h)
        warn.append(f"o espaço de '{name}' ficou vazio: fechar sobreporia outros itens")


def _rename(doc: dict, name: str, label: str, warn: list):
    items = doc["form"]["itemList"]
    it, oids, attr = _target(doc, name)
    group = it["type"] == seform.RADIO and sum(items[o]["fgtype"] == seform.RADIO for o in oids) > 1
    old = attr["nmlabel"] if group else it["label"]
    if attr:
        attr["nmlabel"] = label
    targets = [o for o in oids if items[o]["fgtype"] != seform.RADIO] if group else [it["oid"]]
    if group and not targets:
        warn.append(f"'{name}': legenda do grupo não achada; renomeie a legenda pelo SE")
    for o in targets:
        items[o]["nmlabel"] = label
        if items[o]["fgtype"] not in (seform.PANEL, seform.LABEL, seform.RADIO) and \
                layout._text_w(label) > _num(items[o], "vlwidth") + ICONS.get(items[o]["fgtype"], 0):
            warn.append(f"'{label}' é mais largo que o campo: o SE corta o rótulo com reticências")
    for _, where, line in _rule_refs(doc, labels=[old]):
        warn.append(f"regra '{where}' usa o rótulo antigo '{old}' em texto (não muda sozinha): {line}")


def _set(doc: dict, name: str, props: dict, warn: list, in_place: bool = False):
    items = doc["form"]["itemList"]
    if not isinstance(props, dict) or not props or set(props) - set(SETTABLE):
        raise ValueError(f"'set' de '{name}' aceita {list(SETTABLE)}: {props}")
    it, oids, attr = _target(doc, name)
    fields = [o for o in oids if items[o].get("oidattributemodel")]
    if not fields:
        raise ValueError(f"'{name}' não é um campo")
    for o in fields:
        if "required" in props:
            items[o]["fgrequired"] = "1" if props["required"] else "2"
        if "readonly" in props:
            items[o]["fgenabled"] = "2" if props["readonly"] else "1"
    if "help" in props:
        if not attr:
            raise ValueError(f"'{name}' não tem coluna para receber dica")
        attr["dshelp"] = props["help"] or ""
        if not in_place:
            warn.append(f"a dica de '{name}' é da coluna da tabela: o import numa revisão existente não muda colunas "
                        "que já existem (verificado), então pelo arquivo ela só vale importando como formulário novo; "
                        "no formulário existente, aplique no lugar (se_patch_form com identifier)")
    if attr and {"required", "readonly"} & set(props):
        for _, where, line in _rule_refs(doc, [attr["idname"]]):
            warn.append(f"regra '{where}' também mexe em '{name}' durante a execução: {line}")


def _options(doc: dict, name: str, labels: list, warn: list):
    F, items = doc["form"], doc["form"]["itemList"]
    it, oids, attr = _target(doc, name)
    opts = sorted((o for o in oids if items[o]["fgtype"] == seform.RADIO), key=lambda o: int(items[o].get("nmvalue") or 0))
    if it["type"] != seform.RADIO or len(opts) < 2 or not all(str(items[o].get("nmvalue") or "").isdigit() for o in opts):
        raise ValueError(f"'{name}' não é um grupo de opções com uma coluna só (opções em colunas separadas: use rename)")
    old = [items[o]["nmlabel"] for o in opts]
    if len(labels) < len(old) or len(set(labels)) < len(labels) or \
            any(lb in old and (i >= len(old) or lb != old[i]) for i, lb in enumerate(labels)):
        raise ValueError(f"'{name}': o SE grava o número da opção; tirar ou reordenar opções muda o significado dos "
                         f"registros já gravados. Mantenha {old} na ordem (pode trocar o texto e incluir no fim)")
    for i, (o, lb) in enumerate(zip(opts, labels), 1):
        if lb != items[o]["nmlabel"]:
            warn.append(f"opção {i} de '{name}': '{items[o]['nmlabel']}' passa a '{lb}' (o que já foi gravado com {i} "
                        "mostra o texto novo)")
            items[o]["nmlabel"] = lb
            r = _rect(items[o])
            # alarga até o próximo item da linha; o SE corta o texto que não cabe
            limit = min((q[0] for q in map(_rect, items.values()) if q[0] >= r[2] - EPS and _vcross(q, r[1], r[3])),
                        default=r[2]) - layout.OPT_GAP / 2
            need = layout._text_w(lb) + 30
            if need > r[2] - r[0]:
                items[o]["vlwidth"] = layout._fmt(max(r[2] - r[0], min(need, limit - r[0])))
                if need > limit - r[0]:
                    warn.append(f"opção '{lb}' não cabe no espaço da opção antiga: o SE corta o texto")
    extra = labels[len(old):]
    if not extra:
        return
    parent = _parents(items)
    container = parent[opts[0]]
    c = _rect(items[container]) if container else None
    first, prev, last = (_rect(items[o]) for o in (opts[0], opts[-2], opts[-1]))
    box = _union(_rect(items[o]) for o in oids)
    _, bot = _row(items, _members(items, _kids(parent), container, box), box[1], box[3])
    caps = [_rect(items[o]) for o in oids if items[o]["fgtype"] != seform.RADIO]
    right = caps[0][2] if caps else c[2] - (first[0] - c[0]) if c else box[2]  # largura do grupo: a da legenda
    inline = abs(last[1] - prev[1]) < 2
    step = max(last[0] - prev[2], layout.OPT_GAP) if inline else last[1] - prev[1]
    stem = re.sub(r"\d+$", "", items[opts[-1]].get("idstruct") or "")
    new = []
    for n, lb in enumerate(extra, len(old) + 1):
        if inline:  # opções em linha: segue à direita e quebra a linha no fim do grupo
            x, y, w = last[2] + step, last[1], layout._text_w(lb) + 30
            if x + w > right:
                x, y = first[0], y + layout.LINE_H
        else:  # opções empilhadas: mesma coluna, mesmo passo
            x, y, w = last[0], last[1] + step, last[2] - last[0]
        op = copy.deepcopy(items[opts[-1]])
        op.update(oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16), nmlabel=lb, nmvalue=str(n),
                  idstruct=f"{stem}{n}" if stem else None, vlposx=layout._fmt(x), vlposy=layout._fmt(y),
                  vlwidth=layout._fmt(w))
        last = _rect(op)
        new.append(op)
    grow = max(_rect(o)[3] for o in new) - bot
    if grow > 0:
        _make_room(items, parent, container, bot, grow, box[::2])
    _insert(F, new, max(_tab(items[o]) for o in opts), items[opts[-1]].get("nrzindex") or "5")
    for _, where, line in _rule_refs(doc, [attr["idname"]] if attr else []):
        warn.append(f"regra '{where}' usa '{name}' (compara o número da opção): {line}")


def patch_form(doc: dict, changes: list[dict] | dict, in_place: bool = False) -> tuple[dict, list[str]]:
    """Aplica mudanças num formulário exportado, sem gerar de novo: o resto do layout e as regras ficam como estão.

    changes: lista aplicada em ordem; cada item tem uma das chaves (campo = coluna, identificador ou rótulo):
      {"rename": {"<campo>": "Novo rótulo"}}   rótulo na tela (seção: a legenda; grupo de opções: a legenda dele)
      {"set": {"<campo>": {"required": true, "readonly": true, "help": "dica"}}}
         "help" é a dica da coluna: no lugar (in_place, designer.edit_form) é gravada; pelo import numa revisão
         existente colunas que já existem não mudam. O rótulo da coluna não muda nos dois (o da tela muda).
      {"add": {"after": "<campo>" | "section": "<seção>", "field": {spec de campo do se_build_form}}}
         depois do campo: numa linha nova logo abaixo da linha dele; na seção: no fim dela. Abre espaço (desce o
         que está abaixo, a seção cresce, as seções seguintes descem). Identificador: até 16 caracteres, novo.
      {"remove": "<campo>"}   tira o item (a coluna e os dados ficam na tabela) e fecha o espaço se a linha era só
         dele; regras ligadas ao item saem junto.
      {"options": {"<campo>": ["Op 1", "Op 2", "Nova"]}}   grupo de opções de uma coluna: troca textos e inclui
         no fim; tirar ou reordenar é recusado (o SE grava o número da opção).
    Devolve (doc novo, avisos). Avisos listam as regras que citam o que mudou. Erro se algo passaria a se sobrepor.
    """
    doc = copy.deepcopy(doc)
    before = overlaps(doc)
    warn: list[str] = []
    ops = {"rename": _rename, "set": lambda d, n, v, w: _set(d, n, v, w, in_place), "options": _options}
    for change in [changes] if isinstance(changes, dict) else changes:
        for kind, arg in change.items():
            if kind in ops:
                if not isinstance(arg, dict):
                    raise ValueError(f"'{kind}' espera {{\"<campo>\": valor}}: {arg!r}")
                for name, value in arg.items():
                    ops[kind](doc, name, value, warn)
            elif kind == "add":
                for spec in [arg] if isinstance(arg, dict) else arg:
                    _add(doc, spec, warn)
            elif kind == "remove":
                for name in [arg] if isinstance(arg, str) else arg:
                    _remove(doc, name, warn)
            else:
                raise ValueError(f"mudança desconhecida '{kind}': use rename, set, add, remove ou options")
    items = doc["form"]["itemList"]
    new = [p for p in overlaps(doc) - before if all(o in items for o in p)]
    if new:
        names = [" x ".join(items[o].get("idstruct") or items[o].get("nmlabel") or o for o in p) for p in new[:5]]
        raise ValueError(f"o layout ficaria com itens sobrepostos: {names}")
    return doc, list(dict.fromkeys(warn))  # regras repetidas (eventos órfãos de imports) dariam o mesmo aviso várias vezes
