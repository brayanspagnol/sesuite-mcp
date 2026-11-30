"""Altera um processo exportado (.procx) no lugar: o desenho (inclusive o feito à mão no SE) e o resto ficam.

Ao contrário de gerar de novo com o process_builder, mexe só no que foi pedido; o resultado é importado como nova
revisão do mesmo identificador. Etapa é achada pelo nome (ou identificador), botão pelo nome, ramo de decisão pelo
rótulo ou destino. Ligação nova segue o padrão do process_builder: fluxo ortogonal direto quando passa limpo, senão
par de links (envio junto à origem; recebimento junto ao destino, reaproveitado se já existir). Etapa nova entra
logo abaixo da anterior; sem espaço, o que está abaixo desce (só na raia, se nenhum fluxo horizontal cruzar a borda
dela; senão em todas). Códigos novos (cd*) ficam acima de todos os existentes; o import renumera.
"""
import copy
import itertools
import json
import re

from . import process_builder as pb
from . import rules
from .formats import seform

ACT, START, END, XOR, SEND, RECV, MSG = pb.ACT, pb.START, pb.END, pb.XOR, pb.LINK_SEND, pb.LINK_RECV, pb.MSG
LINKS, GAP, INF = (pb.LINK_SEND, pb.LINK_RECV), pb.ROW_H - pb.AH, float("inf")
CONTAINERS = ("itemList", "eventList", "elmStructList")
ALERT = ("qtminutesduedate", "fgduedateunit", "fgdelayreoccur", "qtminutesdelayreo", "fgdelayunitreo", "qtdelaynotific")
SETTABLE = {"executor", "deadline", "description", "notify"}
STEP_KEYS = SETTABLE | {"name", "actions"}
# referências a outros objetos que a etapa-modelo não pode passar para a etapa nova
CLEAR = ("cdassoc", "cdmapping", "cdobjectassocgroup", "cdexceptionflow", "cdextapp", "cdformulaafter", "cdformulabefore",
         "cdformulaexecutor", "cdwsconfig", "cdtoolsanalisys", "cddelegationrole", "cddelegationteam", "cdrolewfmng",
         "cdteamwfmng", "cdbasestructwfmng", "cdrole", "cdteam", "cdgatewayjoin", "cdflowreproved", "cdstatusreproved",
         "cdjumperaction", "cdchecklist", "cdnotification", "oidmessage", "cdtemplatefile", "cdtemplatefilefinish",
         "cdtemplatefiledue", "cdstructdocfile", "oidformrefstruct", "cdexecutionmatrix", "cduser", "cddepartment",
         "cdposition")
FORMULA = {"dtinsert": None, "dtupdate": None, "txbignumbercompiled": None, "nmuserupd": None, "cdformulatemp": None,
           "cdoperationtemp": None}
STRUCT_REF = re.compile(r"^cd\w*struct\w*$")  # cdstructtemp e cdstructactionform são outros códigos
FLOW_REF = re.compile(r"^cd\w*flow\w*$")
MARK_RE = re.compile(re.escape(pb.MARK) + r"(\d+)")


def _xy(s: str) -> tuple:
    return tuple(map(float, s.split(",")))


def _fmt(v: float) -> str:
    return f"{v:.10f}".rstrip("0").rstrip(".")


def _box(n: dict) -> tuple:
    (x, y), (w, h) = _xy(n["nmpositionxpdl"]), _xy(n["nmsize"])
    return x, y, x + w, y + h


def _pts(f: dict) -> list:
    return [_xy(p) for p in (f.get("nmpositionxpdl") or "").split(";") if p]


def _set_pts(f: dict, pts) -> None:
    f["nmpositionxpdl"] = ";".join(f"{_fmt(x)},{_fmt(y)}" for x, y in pts) if pts else None


def _label(n: dict) -> str:
    return (n.get("nmactivity") if n["fgtype"] == ACT else None) or n.get("idstruct") or ""


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _int(v) -> int:
    return int(v) if str(v or "").isdigit() else 0


def _codes(o):
    """Todos os códigos numéricos do processo (chaves e campos cd*)."""
    if isinstance(o, dict):
        for k, v in o.items():
            if str(k).isdigit():
                yield int(k)
            if str(k).startswith("cd") and str(v).isdigit():
                yield int(v)
            yield from _codes(v)
    elif isinstance(o, list):
        for v in o:
            yield from _codes(v)


def _scene(P: dict) -> tuple[list, list]:
    """O que está desenhado: caixas (x0, y0, x1, y1, dono; rótulo = dono + '#') e trechos dos fluxos visíveis."""
    rects = []
    for n in {**P["itemList"], **P["eventList"], **P["elmStructList"]}.values():
        x0, y0, x1, y1 = _box(n)
        rects.append((x0, y0, x1, y1, n["cdstruct"]))
        text = n.get("idstruct") if n["fgtype"] != ACT else None
        if text and n.get("fgposlabel") != pb.CENTER:
            pos = pb.ABOVE if n.get("fgposlabel") == pb.ABOVE else pb.BELOW
            rects.append((*pb._text_box(text, (x0 + x1) / 2, (y0 + y1) / 2, pos, float(n.get("nmsizelabel") or pb.LABEL_W)),
                          n["cdstruct"] + "#"))
    segs = []
    for f in P["sequenceFlowList"].values():
        if f.get("fghidden") == "1":
            continue
        pts = _pts(f)
        segs += [(p, q, f["cdflow"]) for p, q in zip(pts, pts[1:])]
        if f.get("fglabelhide") == "2" and f.get("nmpositionlabel") and f.get("nmflow"):
            x, y = _xy(f["nmpositionlabel"])
            rects.append((x, y, x + len(f["nmflow"]) * 6, y + 14, "f:" + f["cdflow"] + "#"))
    return rects, segs


def overlaps(doc: dict) -> set:
    """Choques no desenho: pares de caixas/rótulos que se sobrepõem e fluxos que atravessam etapa ou rótulo alheio."""
    P = doc["data"]["PROCESS"][0]
    rects, segs = _scene(P)
    out = set()
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if a[4].rstrip("#") != b[4].rstrip("#") and pb._hits(a[:2], a[2:4], b, -1):
                out.add(frozenset((a[4], b[4])))
    flows = P["sequenceFlowList"]
    for p, q, c in segs:
        own = {flows[c]["cdstructfrom"], flows[c]["cdstructto"], "f:" + c}
        for r in rects:
            if r[4].rstrip("#") not in own and pb._hits(p, q, r, -1):
                out.add(("f:" + c, r[4]))
    return out


def _reach(P: dict) -> set:
    nodes = {**P["itemList"], **P["eventList"], **P["elmStructList"]}
    todo = [c for c, n in nodes.items() if n["fgtype"] == START]
    seen = set(todo)
    while todo:
        c = todo.pop()
        for f in P["sequenceFlowList"].values():
            if f["cdstructfrom"] == c and f["cdstructto"] not in seen:
                seen.add(f["cdstructto"])
                todo.append(f["cdstructto"])
    return seen


def _paths(a: tuple, b: tuple):
    """Traçados ortogonais entre duas caixas, como no process_builder: reto, lado -> cima/baixo, cima/baixo -> lado,
    pelo vão antes do destino ou, na mesma coluna, contornando pelo lado."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    acx, acy, bcx, bcy = (ax0 + ax1) / 2, (ay0 + ay1) / 2, (bx0 + bx1) / 2, (by0 + by1) / 2
    offs = lambda r: (0, -25, 25) if r[2] - r[0] >= 100 and r[3] - r[1] >= 70 else (0,)
    down = bcy > acy
    ya, yb = (ay1, by0) if down else (ay0, by1)
    for oa in offs(a):
        for ob in offs(b):
            pen = 3 * (oa != 0) + 3 * (ob != 0)
            if abs(acx - bcx) < 1:
                if oa == ob:
                    yield pen, [(acx + oa, ya), (bcx + ob, yb)]
                for side in (1, -1):
                    xs = acx + side * (max(ax1 - ax0, bx1 - bx0) / 2 + 30)
                    yield pen, [(acx + side * (ax1 - ax0) / 2, acy + oa), (xs, acy + oa), (xs, bcy + ob),
                                (bcx + side * (bx1 - bx0) / 2, bcy + ob)]
                continue
            xa, xb = (ax1, bx0) if bcx > acx else (ax0, bx1)
            if abs(acy + oa - bcy - ob) < 1:
                yield pen, [(xa, acy + oa), (xb, bcy + ob)]
            yield pen, [(xa, acy + oa), (bcx + ob, acy + oa), (bcx + ob, yb)]
            yield pen, [(acx + oa, ya), (acx + oa, bcy + ob), (xb, bcy + ob)]
            gy = yb - GAP / 2 * (1 if down else -1)
            yield pen, [(acx + oa, ya), (acx + oa, gy), (bcx + ob, gy), (bcx + ob, yb)]


class _Patch:
    def __init__(self, doc: dict, form_doc: dict | None):
        self.P = P = doc["data"]["PROCESS"][0]
        for k in ("formulaList", "formulaFormList", "teamList", "formAssocList", "activityList", "gnActivityList"):
            P[k] = _dict(P.get(k))
        self.form, self.warn, self.moved = form_doc, [], False
        self.seq = itertools.count(max(_codes(P), default=0) + 1)
        self.gone_structs, self.gone_flows = set(), set()
        if form_doc is not None:
            ents = {x.get("oidentity") for v in P["formAssocList"].values() for x in (v or [])}
            ents |= {v.get("oidentity") for v in _dict(P.get("processFormList")).values()}
            if seform.form_refs(form_doc)["oidentity"] not in ents:
                raise ValueError("o formulário informado não é o do processo (entidade diferente)")

    def nid(self) -> str:
        return str(next(self.seq))

    @property
    def nodes(self) -> dict:
        return {**self.P["itemList"], **self.P["eventList"], **self.P["elmStructList"]}

    @property
    def flows(self) -> dict:
        return self.P["sequenceFlowList"]

    def need_form(self, what: str) -> dict:
        if self.form is None:
            raise ValueError(f"{what} precisa do formulário do processo (form_doc / form_seform)")
        return self.form

    # --- achar ---
    def find(self, name, kinds=None) -> dict:
        if isinstance(name, dict):
            return name
        pool = [n for n in self.nodes.values() if n["fgtype"] not in (START, END, *LINKS)
                and (kinds is None or n["fgtype"] in kinds)]
        by_name = [n for n in pool if _label(n) == name]
        if len(by_name) == 1:
            return by_name[0]
        by_id = [n for n in pool if n.get("idstruct") == name]
        if len(by_id) == 1:
            return by_id[0]
        if by_name or by_id:
            raise ValueError(f"'{name}' é ambíguo ({len(by_name) or len(by_id)} elementos); use o identificador: "
                             f"{[n.get('idstruct') for n in by_name or by_id]}")
        kind = {(ACT,): "etapa", (XOR,): "decisão"}.get(kinds, "etapa")
        raise ValueError(f"{kind} '{name}' não existe; há: {sorted({_label(n) for n in pool})}")

    def target(self, to, src: dict) -> dict:
        if isinstance(to, dict):
            return to
        if to not in pb._END_STATUS:
            return self.find(to)
        status = {k: v.get("nmrevisionstatus") or "" for k, v in _dict(self.P.get("revisionstatusList")).items()}
        ends = [n for n in self.nodes.values() if n["fgtype"] == END
                and re.search(pb._END_STATUS[to], status.get(str(n.get("cdrevisionstatus")), ""), re.I)]
        if not ends:
            raise ValueError(f"o processo não tem evento de fim com situação '{to[1:]}'")
        sx, sy = _box(src)[:2]
        # o que já tem link de recebimento (raia Cancelamento) primeiro, depois o mais perto
        return min(ends, key=lambda n: (self.receiver_of(n) is None, abs(_box(n)[0] - sx) + abs(_box(n)[1] - sy)))

    def outs(self, c: str) -> list:
        return [f for f in self.flows.values() if f["cdstructfrom"] == c]

    def ins(self, c: str) -> list:
        return [f for f in self.flows.values() if f["cdstructto"] == c]

    def final(self, f: dict) -> dict:
        """Destino real de um fluxo, atravessando pares de links."""
        n, seen = self.nodes[f["cdstructto"]], set()
        while n["fgtype"] in LINKS and n["cdstruct"] not in seen and self.outs(n["cdstruct"]):
            seen.add(n["cdstruct"])
            n = self.nodes[self.outs(n["cdstruct"])[0]["cdstructto"]]
        return n

    def actions(self, n: dict) -> list:
        return sorted((a for a in self.P["structActionList"] if a["cdstruct"] == n["cdstruct"]), key=lambda a: _int(a.get("nrorder")))

    def action(self, n: dict, name: str) -> dict:
        hit = [a for a in self.actions(n) if a["nmaction"] == name]
        if len(hit) != 1:
            raise ValueError(f"'{_label(n)}' não tem um botão '{name}'; botões: {[a['nmaction'] for a in self.actions(n)]}")
        return hit[0]

    def exits(self, n: dict) -> list:
        """[(rótulo, fluxo)]: botões da etapa; nos outros elementos, os fluxos que saem (rótulo ou destino)."""
        if n["fgtype"] == ACT:
            return [(a["nmaction"], self.flows[a["cdtargetflow"]]) for a in self.actions(n)]
        return [(f.get("nmflow") or f.get("idflow") or _label(self.final(f)), f) for f in self.outs(n["cdstruct"])
                if f.get("fghidden") != "1"]

    def pick(self, n: dict, name, what: str) -> dict:
        ex = self.exits(n)
        if name is not None:
            hit = [f for lb, f in ex if lb == name] or [f for _, f in ex if _label(self.final(f)) == name]
        else:  # sem nome: a única saída, ou a única que não termina o processo
            hit = [f for _, f in ex] if len(ex) == 1 else [f for _, f in ex if self.final(f)["fgtype"] != END]
        if len(hit) != 1:
            raise ValueError(f"'{_label(n)}' tem as saídas {[lb for lb, _ in ex]}: diga qual com \"{what}\"")
        return hit[0]

    def receiver_of(self, n: dict):
        return next((self.nodes[f["cdstructfrom"]] for f in self.ins(n["cdstruct"])
                     if self.nodes[f["cdstructfrom"]]["fgtype"] == RECV and f.get("fghidden") != "1"), None)

    def lane_at(self, x: float, y: float) -> dict:
        lanes = list(self.P["laneList"].values())
        inside = [ln for ln in lanes if _box(ln)[0] <= x <= _box(ln)[2] and _box(ln)[1] <= y <= _box(ln)[3]]
        return (inside or sorted(lanes, key=lambda ln: abs((_box(ln)[0] + _box(ln)[2]) / 2 - x)))[0]

    def canceled(self, n: dict) -> bool:
        status = _dict(self.P.get("revisionstatusList")).get(str(n.get("cdrevisionstatus")), {})
        return n["fgtype"] == END and bool(re.search(pb._END_STATUS[pb.CANCELED], status.get("nmrevisionstatus") or "", re.I))

    def container(self, n: dict) -> dict:
        return next(self.P[k] for k in CONTAINERS if n["cdstruct"] in self.P[k])

    # --- fórmulas ---
    def _merge_marks(self, text: str, code: str, new: dict, old: dict, scan: str) -> tuple[str, str, dict]:
        """Troca os marcadores da fórmula nova pelos que o processo já usa para o mesmo campo; os demais ganham
        números livres. new/old: {chave: marcador}."""
        nxt = itertools.count(max([int(x) for x in MARK_RE.findall(scan)] or [0]) + 1)
        m = {mk: old[k] if k in old else f"{pb.MARK}{next(nxt)}" for k, mk in new.items()}
        sub = lambda s: MARK_RE.sub(lambda x: m[x.group(0)], s)
        return sub(text), sub(code), m

    def _scan(self, store: str, export: dict) -> str:
        return json.dumps(export) + "".join(f.get("txformula") or "" for f in self.P[store].values())

    def cond_formula(self, build) -> str:
        """Fórmula de decisão ou de executor (formulaList) com os marcadores fundidos no exportFormula."""
        cond = pb._Condition(self.need_form("condição/executor por campo"))
        text, code = build(cond)
        P = self.P
        if not P.get("exportFormula"):
            P["exportFormula"] = {**cond.export(P.get("cdproc")), "cont": 0}
            P["exportFormula"]["relationList"].update(entity={}, entityattrib={})
        ef = P["exportFormula"]
        rel = ef.setdefault("relationList", {})
        rel["entity"], rel["entityattrib"] = _dict(rel.get("entity")), _dict(rel.get("entityattrib"))
        old = {("e", t): mk for t, mk in rel["entity"].items()}
        old |= {("a", o): e["key"] for o, e in rel["entityattrib"].items()}
        new = {("e", t): mk for t, mk in cond.relations["entity"].items()}
        new |= {("a", o): e["key"] for o, e in cond.relations["entityattrib"].items()}
        text, code, m = self._merge_marks(text, code, new, old, self._scan("formulaList", ef))
        for t, mk in cond.relations["entity"].items():
            rel["entity"].setdefault(t, m[mk])
        for o, e in cond.relations["entityattrib"].items():
            rel["entityattrib"].setdefault(o, {**e, "key": m[e["key"]]})
        ef["cont"] = max([_int(ef.get("cont"))] + [int(x) for x in MARK_RE.findall(json.dumps(rel))])
        cd = self.nid()
        P["formulaList"][cd] = {**FORMULA, "cdformula": cd, "cdproc": P.get("cdproc"), "cdprod": "39",
                                "txformula": text, "txcompiled": code}
        return cd

    def optional_formula(self) -> str:
        """Regra de ação que dispensa os obrigatórios (skip_required), com os marcadores fundidos no exportFormulaForm."""
        text, code, exp = pb._optional_formula(self.need_form("skip_required"))
        P = self.P
        tables = ("markEntityList", "entityList", "markAttribList", "attList")
        if not P.get("exportFormulaForm"):
            P["exportFormulaForm"] = {**exp, **{k: {} for k in tables}, "cont": 0}
        eff = P["exportFormulaForm"]
        for k in tables:
            eff[k] = _dict(eff.get(k))
        eff["cdproc"] = P.get("cdproc")
        old = {("e", o): mk for o, mk in eff["markEntityList"].items()} | {("a", o): mk for o, mk in eff["markAttribList"].items()}
        new = {("e", o): mk for o, mk in exp["markEntityList"].items()} | {("a", o): mk for o, mk in exp["markAttribList"].items()}
        text, code, m = self._merge_marks(text, code, new, old, self._scan("formulaFormList", eff))
        for marks, info in (("markEntityList", "entityList"), ("markAttribList", "attList")):
            for o, mk in exp[marks].items():
                if o not in eff[marks]:
                    eff[marks][o], eff[info][o] = m[mk], exp[info][o]
        eff["cont"] = max([_int(eff.get("cont"))] + [int(x) for x in MARK_RE.findall(json.dumps(eff))])
        cd = self.nid()
        P["formulaFormList"][cd] = {**FORMULA, "cdformula": cd, "cdproc": P.get("cdproc"), "cdprod": "39",
                                    "txformula": text, "txcompiled": code}
        return cd

    def drop_formula(self, store: str, cd) -> None:
        """Tira a fórmula se nada mais a usa."""
        def used(o):
            if isinstance(o, dict):
                return any((str(k).startswith("cdformula") and str(v) == str(cd)) or used(v) for k, v in o.items())
            return isinstance(o, list) and any(used(v) for v in o)
        if cd and not used({k: v for k, v in self.P.items() if k not in ("formulaList", "formulaFormList")}):
            self.P[store].pop(str(cd), None)

    # --- desenho ---
    def scene(self) -> tuple[list, list]:
        return _scene(self.P)

    def cost(self, pts, own, rects, segs) -> float:
        """Atravessar etapa, evento ou rótulo é proibitivo; correr por cima de outro fluxo é ruim; cruzar, tolerável."""
        msg = {c for c in own if self.nodes[c]["fgtype"] == MSG}
        c = 15 * (len(pts) - 2)
        for p, q in zip(pts, pts[1:]):
            c += (abs(p[0] - q[0]) + abs(p[1] - q[1])) / 100
            for r in rects:
                o = r[4].rstrip("#")
                if o in own and r[4].endswith("#") and o not in msg:
                    continue
                c += 1000 * pb._hits(p, q, r, -1 if r[4] in own else 4)
            c += sum(pb._overlap((p, q), s[:2]) for s in segs)
        return c

    def free(self, r: tuple, rects, segs, m: float = 15) -> bool:
        return not any(pb._hits(r[:2], r[2:4], o, m) for o in rects) and not any(pb._hits(p, q, r, 4) for p, q, _ in segs)

    def snapshot(self) -> dict:
        return {k: (v.get("nmpositionxpdl"), v.get("nmpositionlabel")) for k, v in {**self.nodes, **self.flows}.items()}

    def restore(self, saved: dict) -> None:
        for k, v in {**self.nodes, **self.flows}.items():
            v["nmpositionxpdl"] = saved[k][0]
            if "nmpositionlabel" in v:
                v["nmpositionlabel"] = saved[k][1]

    def gutter(self, line: float, x0: float, x1: float) -> float:
        """Primeira linha a partir de line que não corta nenhum elemento (nem rótulo) entre x0 e x1."""
        rects = [r for r in self.scene()[0] if x0 <= (r[0] + r[2]) / 2 <= x1 and not r[4].startswith("f:")]
        while cut := [r for r in rects if r[1] < line < r[3]]:
            line = max(r[3] for r in cut) + 10
        return line

    def shift(self, line: float, dy: float, x0: float, x1: float) -> bool:
        """Desce dy os elementos que começam abaixo de line entre x0 e x1, com as pontas e dobras de fluxo presas a
        eles ou soltas na área (as presas a quem fica não mexem). Recusa (False, sem mexer) se um fluxo horizontal
        ficaria torto ou se um fluxo parado passa pela área que desce."""
        boxes = {c: _box(n) for c, n in self.nodes.items()}
        movers = {c for c, b in boxes.items() if b[1] >= line and x0 <= (b[0] + b[2]) / 2 <= x1}
        on = lambda b, x, y: b[0] - 1 <= x <= b[2] + 1 and b[1] - 1 <= y <= b[3] + 1
        moves = lambda x, y: any(on(boxes[c], x, y) for c in movers) or (
            y >= line and x0 <= x <= x1 and not any(on(b, x, y) for c, b in boxes.items() if c not in movers))
        plan = {}
        for f in self.flows.values():
            pts = _pts(f)
            mv = [moves(*q) for q in pts]
            if f.get("fghidden") != "1" and any((a != b and abs(p[1] - q[1]) < 1) or
                                               (not a and not b and pb._hits(p, q, (x0, line, x1, INF), 0))
                                               for p, q, a, b in zip(pts, pts[1:], mv, mv[1:])):
                return False
            plan[f["cdflow"]] = mv
        down = lambda s_, m: ";".join(f"{q.split(',')[0]},{_fmt(_xy(q)[1] + dy)}" if k else q
                                      for q, k in zip(s_.split(";"), m))
        for c in movers:
            n = self.nodes[c]
            n["nmpositionxpdl"] = down(n["nmpositionxpdl"], [True])
        for f in self.flows.values():
            if any(plan[f["cdflow"]]):
                f["nmpositionxpdl"] = down(f["nmpositionxpdl"], plan[f["cdflow"]])
            if f.get("nmpositionlabel") and moves(*_xy(f["nmpositionlabel"])):
                f["nmpositionlabel"] = down(f["nmpositionlabel"], [True])
        self.moved = True
        return True

    def place(self, after: dict, w: float, h: float) -> tuple:
        """Caixa para um elemento novo logo abaixo de `after`, na mesma raia. Sem espaço, abre: desce o que está
        abaixo na raia (ou em todas, se algum fluxo horizontal cruzar a borda); sem jeito, vai para o fim da raia."""
        x0, y0, x1, y1 = _box(after)
        cx = (x0 + x1) / 2
        lx0, _, lx1, _ = _box(self.lane_at(cx, (y0 + y1) / 2))
        fits = lambda r: lx0 <= r[0] and r[2] <= lx1 and self.free(r, *self.scene())
        r = (cx - w / 2, y1 + GAP, cx + w / 2, y1 + GAP + h)
        if fits(r):
            return r
        for a, b in ((lx0, lx1), (-INF, INF)):
            line = self.gutter(y1 + GAP / 2, lx0, lx1)
            saved = self.snapshot()
            if not self.shift(line, h + GAP, a, b):
                continue
            for dx in (0, -80, 80, -160, 160):
                r = (cx + dx - w / 2, line + GAP / 2, cx + dx + w / 2, line + GAP / 2 + h)
                if fits(r):
                    if a == -INF:
                        self.warn.append(f"para abrir espaço abaixo de '{_label(after)}', o desenho desceu {h + GAP:.0f} px "
                                         "em todas as raias (um fluxo horizontal cruzava a raia)")
                    return r
            self.restore(saved)
        rects, segs = self.scene()
        bottom = max([r[3] for r in rects if lx0 <= (r[0] + r[2]) / 2 <= lx1] +
                     [max(p[1], q[1]) for p, q, _ in segs if min(p[0], q[0]) <= lx1 and max(p[0], q[0]) >= lx0])
        self.warn.append(f"sem espaço abaixo de '{_label(after)}': a etapa nova foi para o fim da raia, ligada por links")
        return cx - w / 2, bottom + 60, cx + w / 2, bottom + 60 + h

    def new_flow(self, a: dict, b: dict, pts, hidden: bool = False, **extra) -> dict:
        plain = lambda f: (f.get("fghidden") == "1") == hidden and not any(
            v for k, v in f.items() if k.startswith("cd") and k not in ("cdflow", "cdstructfrom", "cdstructto", "cdflowtemp", "cdoperationtemp"))
        tpl = next((f for f in self.flows.values() if plain(f)), None) or next(iter(self.flows.values()))
        f = {**copy.deepcopy(tpl), "cdflow": self.nid(), "cdstructfrom": a["cdstruct"], "cdstructto": b["cdstruct"],
             "cdflowtemp": None, "cdgatewaystruct": None, "cdgatewayflowout": None, "cdformula": None, "fgdefaultflow": None,
             "idflow": None, "nmflow": None, "fghidden": "1" if hidden else "2", "fglabelhide": "1", "nmpositionlabel": None,
             "nmstylexpdl": "2", "nrorder": None, "fgexecutegateway": None, **extra}
        _set_pts(f, pts)
        self.flows[f["cdflow"]] = f
        return f

    def flow_label(self, f: dict, text: str) -> None:
        """Rótulo junto ao início do fluxo, do lado livre (como no process_builder)."""
        text = text[:50]
        w, h = len(text) * 6, 14
        (px, py), (qx, qy) = _pts(f)[:2]
        if abs(px - qx) < 1:
            y0 = py + 4 if qy > py else py - 4 - h
            spots = [(px + 5, y0), (px - 5 - w, y0)]
        else:
            x0 = px + 6 if qx > px else px - 6 - w
            spots = [(x0, py - 3 - h), (x0, py + 3)]
        rects, segs = self.scene()
        bad = lambda p: (sum(pb._hits(p, (p[0] + w, p[1] + h), r, 1) for r in rects) +
                         sum(pb._hits(s, t, (*p, p[0] + w, p[1] + h), 0) for s, t, _ in segs))
        x0, y0 = min(spots, key=bad)
        f.update(fglabelhide="2", nmflow=text, idflow=text, nmpositionlabel=f"{_fmt(x0)},{_fmt(y0)}")

    def add_node(self, tpl: dict, box: tuple, **kw) -> dict:
        nodes = self.nodes.values()
        n = copy.deepcopy(tpl)
        n.update({k: None for k in CLEAR if k in n})
        n.update(cdstruct=self.nid(), nmpositionxpdl=f"{_fmt(box[0])},{_fmt(box[1])}",
                 nmsize=f"{_fmt(box[2] - box[0])},{_fmt(box[3] - box[1])}",
                 cdlane=self.lane_at((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)["cdlane"],
                 nrorder=str(max(_int(x.get("nrorder")) for x in nodes) + 1),
                 nrstruct=str(max(_int(x.get("nrstruct")) for x in nodes) + 1), **kw)
        self.container(tpl)[n["cdstruct"]] = n
        self.moved = True
        return n

    def spot(self, n: dict, label: str, receive: bool) -> tuple:
        """Lugar livre para um link junto ao nó: envio prefere direita e embaixo; recebimento, em cima."""
        rects, segs = self.scene()
        x0, y0, x1, y1 = _box(n)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        d = (40, -40) if x1 - x0 >= 120 else (0,)
        opts = []
        for k in (55, 110):
            right = [((x1 + k, cy), [(x1, cy), (x1 + k - 20, cy)], pb.BELOW)]
            left = [((x0 - k, cy), [(x0, cy), (x0 - k + 20, cy)], pb.BELOW)]
            below = [((cx + o, y1 + k - 10), [(cx + o, y1), (cx + o, y1 + k - 30)], pb.BELOW) for o in d]
            above = [((cx + o, y0 - k + 10), [(cx + o, y0), (cx + o, y0 - k + 30)], pb.ABOVE) for o in d]
            opts += [*above[::-1], *left, *right, *below[::-1]] if receive else [*right, *below, *above, *left]
            if n["fgtype"] == MSG:  # o rótulo da mensagem fica embaixo: ao lado, o do link vai para cima
                opts += [(p, c, pb.ABOVE) for p, c, _ in (*right, *left)]

        def score(i_opt):
            i, ((lx, ly), conn, pos) = i_opt
            k = 5 * i + self.cost(conn[::-1] if receive else conn, {n["cdstruct"]}, rects, segs)
            for r in ((lx - 20, ly - 20, lx + 20, ly + 20), pb._text_box(label, lx, ly, pos)):
                k += 1000 * sum(pb._hits(r[:2], r[2:4], o, 2) for o in rects)
                k += 500 * sum(pb._hits(p, q, r, 0) for p, q, _ in segs)
            return k
        _, ((lx, ly), conn, pos) = min(enumerate(opts), key=score)
        return lx, ly, (conn[::-1] if receive else conn), pos

    def link_node(self, kind: str, label: str, near: dict, receive: bool) -> tuple[dict, list]:
        tpl = next((n for n in self.nodes.values() if n["fgtype"] == kind), None)
        if tpl is None:
            raise pb.TemplateError("a ligação não passa direto e o processo não tem link (envio/recebimento) para "
                                   "servir de modelo")
        lx, ly, conn, pos = self.spot(near, label, receive)
        ex = near if near["fgtype"] == ACT else {}
        fill, border, size = pb.STYLE["cancel" if self.canceled(near) else "link"]
        n = self.add_node(tpl, (lx - pb.EV / 2, ly - pb.EV / 2, lx + pb.EV / 2, ly + pb.EV / 2), idstruct=label[:50],
                          fgposlabel=pos, nmsizelabel=str(pb.LABEL_W), fgexecutortype=ex.get("fgexecutortype") or pb.EXEC_STARTER,
                          cdteam=ex.get("cdteam"), nmcolor=fill, nmbordercolor=border, nrbordersize=size)
        return n, conn

    def connect(self, a: dict, b: dict, caption: str | None = None, link_label: str | None = None, **extra) -> dict:
        """Liga a -> b: fluxo direto se passar limpo; senão par de links. Devolve o fluxo que sai de a (é o que o botão
        ou o ramo usa)."""
        rects, segs = self.scene()
        own = {a["cdstruct"], b["cdstruct"]}
        best = min(_paths(_box(a), _box(b)), key=lambda c: c[0] + self.cost(c[1], own, rects, segs))[1]
        # cancelamento e retorno (destino acima) vão por links, como no process_builder
        jump = (self.canceled(b) or _box(b)[1] + _box(b)[3] < _box(a)[1] + _box(a)[3] - 2) and \
            all(any(n["fgtype"] == k for n in self.nodes.values()) for k in LINKS)
        if not jump and self.cost(best, own, rects, segs) < 1000:
            f = self.new_flow(a, b, best, **extra)
            if caption:
                self.flow_label(f, caption)
            return f
        r = self.receiver_of(b)
        if r is None:
            r, conn = self.link_node(RECV, "Cancelar (receber)" if self.canceled(b) else f"Receber {_label(b)}", b, True)
            self.new_flow(r, b, conn)
        label = link_label or ("Cancelar" if self.canceled(b) else f"Para {_label(b)}")
        s, conn = self.link_node(SEND, label, a, False)
        if self.canceled(b):
            s.update(zip(("nmcolor", "nmbordercolor", "nrbordersize"), pb.STYLE["cancel"]))
        sx0, sy0, _, _ = _box(s)
        rx0, ry0, _, _ = _box(r)
        self.new_flow(s, r, [(sx0 + pb.EV / 2, sy0 + pb.EV / 2), (rx0 + pb.EV / 2, ry0 + pb.EV / 2)], hidden=True)
        f = self.new_flow(a, s, conn, **extra)
        if caption and a["fgtype"] == XOR:  # sem botão, o ramo leva o rótulo no fluxo
            self.flow_label(f, caption)
        return f

    def disconnect(self, f: dict) -> None:
        """Tira o fluxo e os links que ficarem sem entrada (o par de links que só ele usava)."""
        self.flows.pop(f["cdflow"], None)
        self.gone_flows.add(f["cdflow"])
        t = self.nodes.get(f["cdstructto"])
        if t and t["fgtype"] in LINKS and not self.ins(t["cdstruct"]):
            for g in self.outs(t["cdstruct"]):
                self.disconnect(g)
            self.drop_node(t)

    def drop_node(self, n: dict) -> None:
        P, c = self.P, n["cdstruct"]
        for k in CONTAINERS:
            P[k].pop(c, None)
        self.gone_structs.add(c)
        forms = [r.get("cdformula") for r in P["structActionFormList"] if r["cdstruct"] == c]
        for k, v in P.items():  # linhas presas ao elemento: ações, listas de notificação, atributos...
            if isinstance(v, list) and any(isinstance(r, dict) and "cdstruct" in r for r in v):
                P[k] = [r for r in v if not (isinstance(r, dict) and r.get("cdstruct") == c)]
        P["formAssocList"].pop(c, None)
        if n.get("cdactivity"):
            a = P["activityList"].pop(n["cdactivity"], None) or {}
            P["gnActivityList"].pop(a.get("cdgenactivity"), None)
            if isinstance(P.get("_codeActivityList"), list):
                P["_codeActivityList"] = [x for x in P["_codeActivityList"] if str(x) != n["cdactivity"]]
        if n.get("oidmessage") and isinstance(P.get("richTextList"), dict):
            P["richTextList"].pop(n["oidmessage"], None)
        for cd in forms:
            self.drop_formula("formulaFormList", cd)
        self.drop_formula("formulaList", n.get("cdformulaexecutor"))

    # --- etapa ---
    def check_name(self, name, skip: dict | None = None) -> None:
        if not isinstance(name, str) or not name.strip() or len(name) > 50:
            raise ValueError(f"nome de etapa inválido: {name!r} (texto de 1 a 50 caracteres; vira o identificador)")
        taken = [n for n in self.nodes.values() if n is not skip and n["fgtype"] not in (*LINKS, START, END)
                 and name in (_label(n), n.get("idstruct"))]
        if taken:
            raise ValueError(f"já existe um elemento chamado '{name}'")

    def team(self, ex: dict) -> dict:
        tl = self.P["teamList"]
        hit = next((t for t in tl.values() if t.get("idteam") == ex["team"]), None)
        if hit:
            return hit
        tpl = next(iter(tl.values()), None)
        if tpl is None:
            raise pb.TemplateError("o processo não tem equipe (teamList) para servir de modelo")
        t = {**copy.deepcopy(tpl), "cdteam": self.nid(), "idteam": ex["team"], "nmteam": ex.get("name") or ex["team"],
             "oidpermission": None, "cdmapping": None}
        tl[t["cdteam"]] = t
        return t

    def set_executor(self, n: dict, ex) -> None:
        field = None
        if isinstance(ex, dict) and ex.get("field"):
            field, ex = ex["field"], ex.get("fallback") or "iniciador"
        if ex not in ("iniciador", "gestor") and not (isinstance(ex, dict) and isinstance(ex.get("team"), str) and ex["team"]):
            raise ValueError(f"etapa '{_label(n)}': executor deve ser 'iniciador', 'gestor', {{'team': '<equipe>'}} ou "
                             "{'field': '<campo com a matrícula>', 'fallback': ...}")
        team = self.team(ex) if isinstance(ex, dict) else None
        old = n.get("cdformulaexecutor")
        n.update({k: None for k in ("cdrole", "cduser", "cddepartment", "cdposition") if k in n})
        n.update(fgexecutortype=pb.EXEC_TEAM if team else pb.EXEC_MANAGER if ex == "gestor" else pb.EXEC_STARTER,
                 cdteam=team["cdteam"] if team else None, cdformulaexecutor=None)
        if field:
            n.update(cdformulaexecutor=self.cond_formula(lambda c: c.executor_formula(field)),
                     fgdynamicexecutor="3", fgvalueattribexec="1")
        elif n.get("fgdynamicexecutor") == "3":
            n["fgdynamicexecutor"] = "0"
        if old:
            self.drop_formula("formulaList", old)

    def exec_list(self, c: str) -> str:
        """Lista de notificação do executor da atividade: a do executor (tipo 6) com eventos da atividade."""
        acl = {x["cdaccesslist"] for x in self.P["pmstructnotifylistList"] if x["cdstruct"] == c and x.get("fgaccesstype") == "6"}
        for lst in sorted(acl, key=_int):
            ev = {x["cdaccessrolefield"] for x in self.P["pmnotifyassocctrlList"] if x["cdstruct"] == c and x["cdaccesslist"] == lst}
            if ev and ev <= {pb.ON_START, pb.ON_FINISH, pb.ON_DUE, pb.ON_LATE}:
                return lst
        raise ValueError("a etapa não tem a lista de notificação do executor; configure os avisos pelo SE")

    def set_notify(self, n: dict, notify, has_deadline: bool) -> None:
        events, alert = pb._notify({"name": _label(n), "notify": notify, "deadline": has_deadline or None})
        c, lst = n["cdstruct"], self.exec_list(n["cdstruct"])
        ctrl = self.P["pmnotifyassocctrlList"]
        base = next(x for x in ctrl if x["cdstruct"] == c and x["cdaccesslist"] == lst)
        self.P["pmnotifyassocctrlList"] = [x for x in ctrl if not (x["cdstruct"] == c and x["cdaccesslist"] == lst)] + \
            [{**base, "cdaccessrolefield": e} for e in events or [pb.ON_START]]
        n.update(dict.fromkeys(ALERT), fgnotification="1" if events else "2", **alert)

    def records(self, n: dict) -> tuple[dict, dict]:
        a = self.P["activityList"].get(n.get("cdactivity")) or {}
        return a, self.P["gnActivityList"].get(a.get("cdgenactivity")) or {}

    def rename_step(self, old: str, new: str) -> None:
        n = self.find(old)
        self.check_name(new, skip=n)
        label, ident = _label(n), n.get("idstruct")
        if n["fgtype"] != ACT:
            n["idstruct"] = new
        else:
            a, g = self.records(n)
            for r in (n, a, g):
                if r:
                    r["nmactivity"] = new
            if ident == label:  # padrão do process_builder: identificador = nome
                n["idstruct"] = new
                for r in (n, a, g):
                    if r:
                        r["idactivity"] = new
                refs = [f"{r['event']}{' ' + r['field'] if r['field'] else ''}" for r in rules.existing_rules(self.form)
                        if f"'{ident}'" in (r["source"] or "")] if self.form else None
                self.warn.append(f"o identificador da etapa mudou de '{ident}' para '{new}' (é o que ATIVIDADE('Identificador') "
                                 f"devolve): regras do formulário com {{\"step\": \"{ident}\"}} precisam passar a \"{new}\""
                                 + (f"; regras que citam '{ident}': {refs}" if refs else "" if refs is not None else
                                    " (informe o formulário para listar as regras)"))
        for x in self.nodes.values():  # links e rótulos que o process_builder nomeia pelo destino
            if x["fgtype"] in LINKS and x.get("idstruct") in (f"Receber {label}", f"Para {label}"):
                x["idstruct"] = x["idstruct"].replace(label, new)[:50]
        for f in self.flows.values():
            if f.get("nmflow") == label and self.final(f) is n:
                f["nmflow"] = f["idflow"] = new

    def set_step(self, name: str, props: dict) -> None:
        n = self.find(name, (ACT,))
        if not isinstance(props, dict) or not props or set(props) - SETTABLE:
            raise ValueError(f"set_step de '{name}' aceita {sorted(SETTABLE)}: {props!r}")
        a, g = self.records(n)
        label = _label(n)
        if "deadline" in props:
            m = pb._minutes({"name": label, "deadline": props["deadline"]})
            if m == "0" and "notify" not in props and any(n.get(k) for k in ALERT):
                raise ValueError(f"'{label}': sem prazo os avisos 'due'/'late' não valem; mande também 'notify'")
            n["qthours"] = m
            if a:
                a["qthours"] = m
            if g:
                g["qtminutesplan"] = None if m == "0" else m
        if "description" in props:
            d = props["description"]
            if d is not None and not isinstance(d, str):
                raise ValueError(f"'{label}': description deve ser texto")
            n["txactivity"] = d
            if a:
                a["txactivity"] = d
            if g:
                g["dsactivity"] = d
        if "notify" in props:
            self.set_notify(n, props["notify"], (n.get("qthours") or "0") != "0")
        if "executor" in props:
            self.set_executor(n, props["executor"])
            lane = self.P["laneList"].get(n.get("cdlane"), {}).get("nmlane")
            self.warn.append(f"'{label}' continua na raia '{lane}' (o desenho não muda; se a raia é de outro executor, "
                             "mova a etapa pelo SE)")

    def add_step(self, after: str, step: dict, action: str | None = None) -> None:
        P = self.P
        if not isinstance(step, dict) or "name" not in step:
            raise ValueError("add_step: {'after': '<etapa>', 'step': {'name': ..., ...}}")
        if "decision" in step or "message" in step or set(step) - STEP_KEYS:
            raise ValueError(f"add_step inclui etapa (atividade) com {sorted(STEP_KEYS)}; decisão e mensagem não são "
                             "suportadas (ramo novo: add_branch)")
        name = step["name"]
        self.check_name(name)
        x = self.find(after)
        f = self.pick(x, action, "action")
        dst = self.final(f)
        with_acts = {a["cdstruct"] for a in P["structActionList"]}
        plain = lambda n: (n["fgtype"] == ACT and n["cdstruct"] in with_acts and n.get("fgprocsync") is None
                           and n.get("fgautoexecution") in (None, "0", "2") and n.get("fgsystemactivity") in (None, "0")
                           and not n.get("cdextapp") and not n.get("cdwsconfig") and n.get("cdactivity") in P["activityList"])
        tpl = x if plain(x) else next((n for n in sorted(P["itemList"].values(), key=lambda n: _int(n.get("nrorder")))
                                       if plain(n)), None)
        if tpl is None:
            raise pb.TemplateError("o processo não tem etapa comum (com botões, sem execução automática) para servir de modelo")
        carry = {k: f.get(k) for k in ("cdformula", "fgdefaultflow", "nrorder", "fgexecutegateway")} if x["fgtype"] == XOR else {}
        caption = f.get("nmflow") if f.get("fglabelhide") == "2" else None
        rows = [a for a in P["structActionList"] if a["cdtargetflow"] == f["cdflow"]]
        self.disconnect(f)
        box = self.place(x, pb.AW, pb.AH)
        minutes, desc = pb._minutes(step), step.get("description")
        if desc is not None and not isinstance(desc, str):
            raise ValueError(f"etapa '{name}': description deve ser texto")
        cda, cdg = self.nid(), self.nid()
        n = self.add_node(tpl, box, cdactivity=cda, nmactivity=name, idstruct=name, idactivity=name, qthours=minutes,
                          txactivity=desc)
        ta = P["activityList"][tpl["cdactivity"]]
        P["activityList"][cda] = {**copy.deepcopy(ta), "cdactivity": cda, "idactivity": name, "nmactivity": name,
                                  "cdgenactivity": cdg, "qthours": minutes, "txactivity": desc}
        P["gnActivityList"][cdg] = {**copy.deepcopy(P["gnActivityList"].get(ta.get("cdgenactivity")) or {}), "cdgenactivity": cdg,
                                    "idactivity": name, "nmactivity": name, "dsactivity": desc,
                                    "qtminutesplan": None if minutes == "0" else minutes}
        if isinstance(P.get("_codeActivityList"), list):
            P["_codeActivityList"].append(cda)
        fa = P["formAssocList"].get(tpl["cdstruct"]) or next(iter(P["formAssocList"].values()), None)
        if fa:
            P["formAssocList"][n["cdstruct"]] = copy.deepcopy(fa)
        for k in ("pmstructnotifylistList", "pmnotifyassocctrlList"):
            P[k] += [{**copy.deepcopy(r), "cdstruct": n["cdstruct"]} for r in P[k] if r["cdstruct"] == tpl["cdstruct"]]
        self.set_notify(n, step.get("notify"), minutes != "0")
        self.set_executor(n, step.get("executor") or "iniciador")
        if (n["fgexecutortype"], n.get("cdteam"), n.get("cdformulaexecutor")) != (x.get("fgexecutortype"), x.get("cdteam"), None):
            lane = P["laneList"].get(n["cdlane"], {}).get("nmlane")
            self.warn.append(f"'{name}' ficou na raia '{lane}', abaixo de '{_label(x)}'; o executor é o pedido em 'executor' "
                             "(mova pelo SE se quiser outra raia)")
        g = self.connect(x, n, caption=caption, link_label=rows[0]["nmaction"] if rows else None, **carry)
        for a in rows:
            a["cdtargetflow"] = g["cdflow"]
        outs = step.get("actions") or [{"name": "Avançar", "to": dst}]
        for o in outs:
            self.add_action(n, o, caption=o.get("name") if len(outs) > 1 else None, like=tpl)

    def remove_step(self, name: str) -> None:
        x = self.find(name)
        if x["fgtype"] not in (ACT, MSG):
            raise ValueError(f"'{name}': só etapas e mensagens saem por remove_step (decisão tem mais de um caminho)")
        if any(self.nodes[f["cdstructfrom"]]["fgtype"] == START for f in self.ins(x["cdstruct"])) or x.get("nrorder") == "1":
            raise ValueError(f"'{name}' é a primeira etapa (o início aponta para ela): não pode sair")
        dests = {}
        for _, f in self.exits(x) or [(None, f) for f in self.outs(x["cdstruct"])]:
            d = self.final(f)
            dests[d["cdstruct"]] = d
        if len(dests) > 1:  # o botão Cancelar (ou Finalizar) sai junto com a etapa
            dests = {k: d for k, d in dests.items() if d["fgtype"] != END}
        if len(dests) != 1:
            raise ValueError(f"'{name}' não tem saída única para religar as entradas: {[_label(d) for d in dests.values()]}")
        (y,) = dests.values()
        entries, todo, seen = [], self.ins(x["cdstruct"]), set()
        while todo:  # fluxos que levam até x, a partir de elementos reais (atravessa os links)
            f = todo.pop()
            if f["cdflow"] in seen:
                continue
            seen.add(f["cdflow"])
            src = self.nodes[f["cdstructfrom"]]
            if src["fgtype"] in LINKS:
                todo += self.ins(src["cdstruct"])
            else:
                entries.append(f)
        plan = []
        for f in entries:
            src = self.nodes[f["cdstructfrom"]]
            if src is y:
                raise ValueError(f"tirar '{name}' ligaria '{_label(y)}' a ela mesma")
            plan.append((src, f.get("nmflow") if f.get("fglabelhide") == "2" else None,
                         [a for a in self.P["structActionList"] if a["cdtargetflow"] == f["cdflow"]],
                         {k: f.get(k) for k in ("cdformula", "fgdefaultflow", "nrorder", "fgexecutegateway")}
                         if src["fgtype"] == XOR else {}))
            self.disconnect(f)
        for f in [*self.outs(x["cdstruct"]), *self.ins(x["cdstruct"])]:
            self.disconnect(f)
        self.drop_node(x)
        for src, caption, rows, carry in plan:
            g = self.connect(src, y, caption=caption, link_label=rows[0]["nmaction"] if rows else None, **carry)
            for a in rows:
                a["cdtargetflow"] = g["cdflow"]

    # --- botões ---
    def add_action(self, step, action: dict, caption: str | None = "", like: dict | None = None) -> None:
        P = self.P
        x = self.find(step, (ACT,))
        if not isinstance(action, dict) or set(action) - {"name", "to", "skip_required"} or not isinstance(action.get("name"), str) \
                or not action["name"].strip() or "to" not in action:
            raise ValueError(f"botão: {{'name': ..., 'to': '<etapa>' | '@finalizado' | '@cancelado', 'skip_required': bool}}: {action!r}")
        acts = self.actions(x)
        if any(a["nmaction"] == action["name"] for a in acts):
            raise ValueError(f"'{_label(x)}' já tem o botão '{action['name']}'")
        ref = like or x  # de onde copiar os registros do botão (etapa nova: a etapa-modelo)
        racts = self.actions(ref)
        forms = [r for r in P["structActionFormList"] if r["cdstruct"] == ref["cdstruct"]]
        tpl = (racts or P["structActionList"] or [None])[0]
        if tpl is None:
            raise pb.TemplateError("o processo não tem botão para servir de modelo")
        # registro de formulário na ação: os do process_builder têm em todos os botões; os reais, só em alguns
        with_form = action.get("skip_required") or (bool(racts) and len(forms) >= len(racts))
        dst = self.target(action["to"], x)
        f = self.connect(x, dst, caption=(action["name"] if acts else None) if caption == "" else caption,
                         link_label=action["name"])
        cda = str(max((_int(a["cdaction"]) for a in acts), default=0) + 1)
        P["structActionList"].append({**copy.deepcopy(tpl), "cdstruct": x["cdstruct"], "cdtargetflow": f["cdflow"],
                                      "cdaction": cda, "nmaction": action["name"], "cdobjectassocgroup": None,
                                      "nrorder": str(max((_int(a.get("nrorder")) for a in acts), default=0) + 1)})
        if with_form:
            ftpl = (forms or P["structActionFormList"] or [None])[0]
            if ftpl is None:
                raise pb.TemplateError("o processo não tem formulário em nenhum botão para servir de modelo (skip_required)")
            P["structActionFormList"].append({**copy.deepcopy(ftpl), "cdstruct": x["cdstruct"], "cdaction": cda,
                                              "cdstructactionform": self.nid(), "fgrequirefields": "2",
                                              "cdformula": self.optional_formula() if action.get("skip_required") else None})

    def remove_action(self, step: str, action: str) -> None:
        x = self.find(step, (ACT,))
        a = self.action(x, action)
        if len(self.actions(x)) == 1:
            raise ValueError(f"'{action}' é o único botão de '{_label(x)}': a etapa ficaria sem saída")
        P = self.P
        P["structActionList"].remove(a)
        gone = [r for r in P["structActionFormList"] if r["cdstruct"] == x["cdstruct"] and r["cdaction"] == a["cdaction"]]
        P["structActionFormList"] = [r for r in P["structActionFormList"] if r not in gone]
        for r in gone:
            self.drop_formula("formulaFormList", r.get("cdformula"))
        self.disconnect(self.flows[a["cdtargetflow"]])

    def rename_action(self, step: str, action: str, name: str) -> None:
        x = self.find(step, (ACT,))
        a = self.action(x, action)
        if not isinstance(name, str) or not name.strip() or any(b["nmaction"] == name for b in self.actions(x)):
            raise ValueError(f"nome de botão inválido ou repetido em '{_label(x)}': {name!r}")
        a["nmaction"] = name
        f = self.flows[a["cdtargetflow"]]
        for k in ("nmflow", "idflow"):
            if f.get(k) == action:
                f[k] = name[:50]
        t = self.nodes[f["cdstructto"]]
        if t["fgtype"] == SEND and (t.get("idstruct") or "").startswith(action):
            t["idstruct"] = (name + t["idstruct"][len(action):])[:50]

    def retarget_action(self, step: str, action: str, to: str) -> None:
        x = self.find(step, (ACT,))
        a = self.action(x, action)
        f = self.flows[a["cdtargetflow"]]
        dst = self.target(to, x)
        if self.final(f) is dst:
            self.warn.append(f"'{action}' de '{_label(x)}' já vai para '{to}'")
            return
        caption = f.get("nmflow") if f.get("fglabelhide") == "2" else None
        self.disconnect(f)
        a["cdtargetflow"] = self.connect(x, dst, caption=caption, link_label=action)["cdflow"]

    # --- decisão ---
    def set_branch(self, decision: str, branch: str, when: dict) -> None:
        gw = self.find(decision, (XOR,))
        f = self.pick(gw, branch, "branch")
        rec = self.P["formulaList"].get(f.get("cdformula") or "")
        if f.get("fgdefaultflow") == "1" or rec is None:
            raise ValueError(f"'{branch}' é o caminho padrão de '{decision}' (sem condição): mude outro ramo ou inclua um")
        f["cdformula"] = self.cond_formula(lambda c: c.formula(when))
        self.drop_formula("formulaList", rec["cdformula"])

    def add_branch(self, decision: str, branch: dict) -> None:
        gw = self.find(decision, (XOR,))
        if not isinstance(branch, dict) or set(branch) != {"name", "when", "to"}:
            raise ValueError("add_branch: {'decision': ..., 'branch': {'name': ..., 'when': {...}, 'to': ...}} "
                             "(o caminho padrão já existe; ramo novo sempre tem condição)")
        if any(lb == branch["name"] for lb, _ in self.exits(gw)):
            raise ValueError(f"'{decision}' já tem o ramo '{branch['name']}'")
        outs = [f for _, f in self.exits(gw)]
        default = next((f for f in outs if f.get("fgdefaultflow") == "1"), None)
        order = _int(default.get("nrorder")) if default and _int(default.get("nrorder")) else max((_int(f.get("nrorder")) for f in outs), default=0) + 1
        for f in outs:  # o ramo novo entra antes do padrão
            if _int(f.get("nrorder")) >= order:
                f["nrorder"] = str(_int(f["nrorder"]) + 1)
        cd = self.cond_formula(lambda c: c.formula(branch["when"]))
        self.connect(gw, self.target(branch["to"], gw), caption=branch["name"], nrorder=str(order), fgexecutegateway="0",
                     cdformula=cd, fgdefaultflow="0")

    # --- fim ---
    def grow_lanes(self) -> None:
        if not self.moved:
            return
        rects, segs = self.scene()
        bottom = max([r[3] for r in rects] + [max(p[1], q[1]) for p, q, _ in segs]) + 40
        for ln in self.P["laneList"].values():
            x, y, x1, y1 = _box(ln)
            if ln.get("fgorientationtitle") != "1" and y1 < bottom:
                ln["nmsize"] = f"{_fmt(x1 - x)},{_fmt(bottom - y)}"

    def check_refs(self) -> None:
        """Rede de segurança: nada pode continuar apontando para elemento ou fluxo que saiu."""
        bad = []

        def walk(o, path):
            if isinstance(o, dict):
                for k, v in o.items():
                    if (STRUCT_REF.match(str(k)) and k not in ("cdstructtemp", "cdstructactionform") and v in self.gone_structs) \
                            or (FLOW_REF.match(str(k)) and k != "cdflowtemp" and v in self.gone_flows):
                        owner = self.nodes.get(o.get("cdstruct")) if k != "cdstruct" else None
                        bad.append(f"{path}.{k}" + (f" (de '{_label(owner)}')" if owner else ""))
                    walk(v, f"{path}.{k}")
            elif isinstance(o, list):
                for i, v in enumerate(o):
                    walk(v, f"{path}[{i}]")
        walk(self.P, "processo")
        if bad:
            raise ValueError(f"não é seguro: o que saiu ainda é usado em {bad[:5]} (ex.: mensagem que avisa quem "
                             "executou a etapa); ajuste isso pelo SE ou antes no patch")


OPS = {"rename_step": "map", "set_step": "map", "remove_step": "names", "add_step": ("after", "step", "action"),
       "add_action": ("step", "action"), "remove_action": ("step", "action"), "rename_action": ("step", "action", "name"),
       "retarget_action": ("step", "action", "to"), "set_branch": ("decision", "branch", "when"),
       "add_branch": ("decision", "branch")}


def patch_process(doc: dict, changes: list[dict] | dict, form_doc: dict | None = None) -> tuple[dict, list[str]]:
    """Aplica mudanças num processo exportado (.procx), sem gerar de novo: o desenho e o resto ficam como estão.

    changes: lista aplicada em ordem; cada item tem uma das chaves (etapa = nome ou identificador):
      {"rename_step": {"<etapa>": "Novo nome"}}   etapa gerada pelo MCP (identificador = nome) troca também o
         identificador: regras do formulário com {"step": "<antigo>"} precisam acompanhar (o aviso lista as que citam).
      {"set_step": {"<etapa>": {"executor": ..., "deadline": ..., "description": ..., "notify": ...}}}   mesmos
         formatos do build_process; deadline null tira o prazo. A etapa fica na raia em que está.
      {"add_step": {"after": "<etapa>", "action": "<botão ou ramo de after>", "step": {etapa do build_process}}}
         a saída escolhida de after (sem "action": a única, ou a única que não termina o processo) passa a entrar na
         etapa nova; sem "actions", a nova ganha "Avançar" para onde aquela saída ia. Entra logo abaixo de after,
         abrindo espaço; só atividade (decisão e mensagem não).
      {"remove_step": "<etapa>"}   as entradas passam a ir para a saída única dela (botões que terminam o processo
         saem junto); recusa se houver mais de um caminho ou se for a primeira etapa.
      {"add_action": {"step": "<etapa>", "action": {"name": ..., "to": ..., "skip_required": bool}}}
      {"remove_action": {"step": "<etapa>", "action": "<botão>"}}
      {"rename_action": {"step": "<etapa>", "action": "<botão>", "name": "Novo"}}
      {"retarget_action": {"step": "<etapa>", "action": "<botão>", "to": "<etapa>" | "@finalizado" | "@cancelado"}}
      {"set_branch": {"decision": "<decisão>", "branch": "<ramo>", "when": {condição do build_process}}}
      {"add_branch": {"decision": "<decisão>", "branch": {"name": ..., "when": {...}, "to": ...}}}  entra antes do padrão
    Cada valor pode ser uma lista para repetir a operação. form_doc (o formulário do processo) é exigido por "when",
    executor por campo e skip_required. Devolve (doc novo, avisos). Erro, sem mudar nada, se algo passaria a se
    sobrepor no desenho, se sobrar referência ao que saiu ou se o motor recusaria o processo (validate).
    """
    doc = copy.deepcopy(doc)
    before, reach = overlaps(doc), _reach(doc["data"]["PROCESS"][0])
    p = _Patch(doc, form_doc)
    for change in [changes] if isinstance(changes, dict) else changes:
        for kind, arg in change.items():
            shape = OPS.get(kind)
            if shape is None:
                raise ValueError(f"mudança desconhecida '{kind}': use {sorted(OPS)}")
            if shape == "map":
                if not isinstance(arg, dict):
                    raise ValueError(f"'{kind}' espera {{\"<etapa>\": valor}}: {arg!r}")
                for name, value in arg.items():
                    getattr(p, kind)(name, value)
                continue
            for item in arg if isinstance(arg, list) else [arg]:
                if shape == "names":
                    if not isinstance(item, str):
                        raise ValueError(f"'{kind}' espera o nome da etapa: {item!r}")
                    getattr(p, kind)(item)
                    continue
                optional = {"action"} if kind == "add_step" else set()
                if not isinstance(item, dict) or not set(shape) - optional <= set(item) <= set(shape):
                    raise ValueError(f"'{kind}' espera {{{', '.join(shape)}}}: {item!r}")
                getattr(p, kind)(**item)
    p.grow_lanes()
    p.check_refs()
    P = doc["data"]["PROCESS"][0]
    nodes = {**P["itemList"], **P["eventList"], **P["elmStructList"]}
    alive = lambda c: c.rstrip("#")[2:] in P["sequenceFlowList"] if c.startswith("f:") else c.rstrip("#") in nodes
    new = [k for k in overlaps(doc) - before if all(map(alive, k))]

    def name(c):
        c = c.rstrip("#")
        if c.startswith("f:"):
            f = P["sequenceFlowList"][c[2:]]
            return f"fluxo {_label(nodes[f['cdstructfrom']])} -> {_label(nodes[f['cdstructto']])}"
        return _label(nodes[c])
    # caixa sobre caixa ou fluxo atravessando caixa: recusa; rótulo (tamanho aproximado) encostando: aviso
    hard = [k for k in new if not any(c.endswith("#") for c in k)]
    if hard:
        raise ValueError(f"o desenho ficaria com elementos sobrepostos: {[' x '.join(map(name, k)) for k in hard[:5]]}")
    if new:
        p.warn.append(f"rótulos que passam a encostar em outros elementos (confira no SE): "
                      f"{[' x '.join(map(name, k)) for k in new[:5]]}")
    lost = [_label(nodes[c]) for c in reach - _reach(P) if c in nodes and nodes[c]["fgtype"] not in LINKS]
    if lost:
        p.warn.append(f"ficaram sem caminho a partir do início: {lost}")
    pb.validate(doc)
    return doc, p.warn
