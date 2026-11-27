"""Gera um processo de workflow a partir de um processo-modelo exportado do próprio ambiente.

O modelo empresta os registros que o SE espera (atividade, decisão, fluxo, raia, ação, listas de acesso);
o import do SE renumera todos os códigos (cd*), então os números usados aqui são temporários.
Requisitos do modelo: uma atividade cujo executor é o iniciador (fgexecutortype "4"), sem execução
automática, com formulário vinculado na ação, e eventos de fim com situação de conclusão e de cancelamento.
Para decisões automáticas o modelo precisa de um gateway exclusivo (losango XOR).
"""
import copy
import re

from .formats import seform

ACT, START, END, XOR = "1", "5", "34", "9"
EXEC_STARTER, EXEC_TEAM = "4", "1"  # executor = iniciador do workflow | equipe
FINISHED, CANCELED = "@finalizado", "@cancelado"
_END_STATUS = {FINISHED: r"finaliz|conclu|encerr", CANCELED: r"cancel"}
MARK = "8a7c00e240f03d4c0140f482c1d55bd2_"  # prefixo dos marcadores de campo usados pelo export do SE
# códigos dos termos da linguagem de fórmulas, como o export grava
SE, SENAO, FIM, RETORNO, VERDADEIRO, FALSO, VALORCAMPO, E, OU = (
    "$207439", "$207440", "$207406", "$207452", "$207450", "$207404", "$208037", "$202379", "$202377")
ALTERAREXECUTOR = "$314256"  # op.changeExecutor(idActivity, 3, <matrícula>, '') nas fórmulas de executor da atividade
EXEC_MANAGER = "13"  # executor = gestor do iniciador (visto em processo real; não testado em execução)


class TemplateError(ValueError):
    pass


def _first(items, what):
    for x in items:
        return x
    raise TemplateError(f"o processo-modelo não tem {what}")


def _lit(v) -> str:
    s = str(v)
    if "'" in s or "\n" in s:
        raise ValueError(f"valor não suportado numa condição: {s!r}")
    return f"'{s}'"


class _Condition:
    """Condição de decisão -> fórmula do SE (texto tokenizado como no export + JavaScript compilado)."""

    def __init__(self, form_doc: dict):
        F = form_doc["form"]
        self.table = F["entityList"][F["oidentity"]]["idname"]
        self.attrs = {a["idname"]: a for a in F["AttListData"].values() if a["oidentity"] == F["oidentity"]}
        self.labels = {}
        cols = {a["oidattrmodel"]: a["idname"] for a in self.attrs.values()}
        for it in F["itemList"].values():
            if it.get("oidattributemodel") in cols:
                self.labels.setdefault(it["nmlabel"], cols[it["oidattributemodel"]])
        self.marks, self.relations = {}, {"entity": {}, "entityattrib": {}}

    def mark(self, key) -> str:
        return self.marks.setdefault(key, f"{MARK}{len(self.marks) + 1}")

    def _read(self, name: str, reads: dict, tx: list, js: list) -> str:
        """Variável com o valor do campo (lido uma vez por fórmula); registra os marcadores do export."""
        col = name if name in self.attrs else self.labels.get(name)
        if not col:
            raise ValueError(f"campo '{name}' não existe no formulário")
        if col not in reads:
            ent = self.mark(("entity", self.table))
            att = self.mark(("attr", col))
            a = self.attrs[col]
            self.relations["entity"][self.table] = ent
            self.relations["entityattrib"][a["oidattrmodel"]] = {
                "idname": col, "oid": a["oidattrmodel"], "entity": self.table, "key": att}
            v = f"c{len(reads) + 1}"
            reads[col] = v
            tx.append(f"{v} = {VALORCAMPO}('{ent}';'{att}')")
            js.append(f"_se{v} = String(op.getNmFieldEntityValue(oid,'{ent}','{att}') ) ;")
        return reads[col]

    def executor_formula(self, field: str) -> tuple[str, str]:
        """Fórmula de executor (como no ALTERAREXECUTOR dos processos reais): a etapa vai para o usuário cuja
        matrícula está no campo (login não funciona); se o campo estiver vazio, fica com o executor da etapa."""
        reads, tx, js = {}, [], []
        v = self._read(field, reads, tx, js)
        text = "\r\n".join([*tx, "", f"{SE}({v} <> '')", f"     x = {ALTERAREXECUTOR}(3;{v};'')", SENAO, "     x = 0", FIM,
                             "", f"{RETORNO} {VERDADEIRO}"])
        code = " ".join([*js, f"if ( _se{v} != '' && _se{v} != 'null' )  {{ _sex = Boolean(op.changeExecutor(idActivity,3,_se{v},'') ) ; }}"
                              f" else {{ _sex = 0 ; }} ; return true ;"])
        return text, code

    def formula(self, cond: dict) -> tuple[str, str]:
        reads, tx, js = {}, [], []
        column = lambda name: self._read(name, reads, tx, js)

        def expr(c) -> tuple[str, str]:
            if "all" in c or "any" in c:
                parts = [expr(x) for x in (c.get("all") or c.get("any"))]
                t_op, j_op = (E, "&&") if "all" in c else (OU, "||")
                return (f"({f' {t_op} '.join(p[0] for p in parts)})", f"({f' {j_op} '.join(p[1] for p in parts)})")
            if "field" not in c:
                raise ValueError(f"decisão: condição sem 'field', 'all' ou 'any': {c}")
            v = column(c["field"])
            if "equals" in c or "not_equals" in c:
                eq = "equals" in c
                val = _lit(c["equals"] if eq else c["not_equals"])
                return f"{v} {'=' if eq else '<>'} {val}", f"_se{v} {'==' if eq else '!='} {val}"
            if "in" in c:
                vals = [_lit(x) for x in c["in"]]
                return (f"({f' {OU} '.join(f'{v} = {x}' for x in vals)})", f"({' || '.join(f'_se{v} == {x}' for x in vals)})")
            if "not_in" in c:
                vals = [_lit(x) for x in c["not_in"]]
                return (f"({f' {E} '.join(f'{v} <> {x}' for x in vals)})", f"({' && '.join(f'_se{v} != {x}' for x in vals)})")
            if "empty" in c:
                if c["empty"]:
                    return f"{v} = ''", f"(_se{v} == '' || _se{v} == 'null')"
                return f"{v} <> ''", f"(_se{v} != '' && _se{v} != 'null')"
            if "checked" in c:
                if c["checked"]:
                    return f"{v} = {VERDADEIRO}", f"(_se{v} == '1' || _se{v} == 'true')"
                return f"{v} <> {VERDADEIRO}", f"(_se{v} != '1' && _se{v} != 'true')"
            raise ValueError(f"decisão: condição do campo '{c['field']}' sem operador")

        t, j = expr(cond)
        text = "\r\n".join([*tx, "", f"{SE}({t})", f"     {RETORNO} {VERDADEIRO}", SENAO, f"     {RETORNO} {FALSO}",
                            FIM, "", f"{RETORNO} {VERDADEIRO}"])
        code = " ".join([*js, f"if ( {j} )  {{ return true ; }} else {{ return false ; }} ; return true ;"])
        return text, code

    def export(self, cdproc) -> dict:
        empty = ("attributeid", "reference", "externalUser", "role", "position", "team", "department", "user")
        return {"cdproc": cdproc, "debug": False, "cont": len(self.marks),
                "relationList": {**{k: [] for k in empty}, "attribute": {}, **self.relations}}


def _optional_formula(form_doc: dict) -> tuple[str, str, dict]:
    """Regra de ação que torna todos os campos opcionais antes da validação (padrão dos botões Devolver e
    Cancelar: o SE não cobra os obrigatórios). Devolve (texto tokenizado, JavaScript, exportFormulaForm)."""
    F = form_doc["form"]
    table = F["entityList"][F["oidentity"]]["idname"]
    attrs = [a for a in F["AttListData"].values() if a["oidentity"] == F["oidentity"]]
    ent = f"{MARK}1"
    marks = {a["oidattrmodel"]: f"{MARK}{i}" for i, a in enumerate(attrs, 2)}
    cols = ",".join(marks.values())
    text = f"x = $208268('';'';'';'{cols}';'';'';'';'';'')\r\n{RETORNO} {VERDADEIRO}"
    code = f"_sex=String(op.getActionValue('','','','{cols}','','','','',''));return 'true';"
    empty = ("webServiceSoapList", "structList", "markWebServiceRestList", "webServiceRestList", "markStructList",
             "markWebServiceSoapList", "refList", "markReferenceList", "markDatasetList", "datasetList")
    export = {**{k: [] for k in empty}, "debug": False, "cont": len(marks) + 1,
              "markEntityList": {F["oidentity"]: ent}, "entityList": {F["oidentity"]: {"idname": table}},
              "markAttribList": marks, "attList": {o: {"idatt": a["idname"], "ident": table} for o, a in
                                                   ((a["oidattrmodel"], a) for a in attrs)}}
    return text, code, export


def build_linear(template: dict, identifier: str, name: str, steps: list[str], form_doc: dict) -> dict:
    """Início -> etapas em sequência (botão Avançar) -> Término."""
    return build_process(template, identifier, name, [{"name": s} for s in steps], form_doc)


def build_process(template: dict, identifier: str, name: str, steps: list[dict], form_doc: dict) -> dict:
    """Processo com raias por executor e o formulário `form_doc` em todas as etapas.

    steps: [{"name": "Triagem", "executor": {"team": "TI*", "name": "Equipe TI"},
             "actions": [{"name": "Atender", "to": "Prioridade alta?"}, {"name": "Cancelar", "to": "@cancelado"}]},
            {"name": "Prioridade alta?", "decision": [
                {"when": {"field": "prioridade", "equals": "Alta"}, "to": "Atendimento urgente"},
                {"to": "Atendimento normal"}]}, ...]
    Ação com "skip_required": true (ex.: Devolver, Cancelar) não cobra os campos obrigatórios.
    Destinos: nome de outra etapa ou decisão, "@finalizado" ou "@cancelado". Sem "actions", a etapa ganha
    "Avançar" para o próximo item da lista (ou "@finalizado", se for o último). Executor padrão: o iniciador.
    Decisão: roteia sozinha pelo valor dos campos; o último ramo, sem "when", é o caminho padrão.
    O identificador de cada etapa no SE é o próprio nome (é o que ATIVIDADE('Identificador') devolve nas regras do formulário).
    Executor: "iniciador" (padrão), {"team": "<equipe>", "name": ...}, "gestor" (gestor do iniciador; não testado
    em execução) ou {"field": "<campo com a MATRÍCULA do usuário>", "fallback": "iniciador" | {"team": ...}}:
    a etapa vai para o usuário cuja matrícula está no campo (preencha com a regra {"from": "usuario_matricula"});
    com o campo vazio, fica com o fallback.
    """
    form = seform.form_refs(form_doc)
    if not steps:
        raise ValueError("informe ao menos uma etapa")
    names = [s["name"] for s in steps]
    if len(set(names)) != len(names):
        raise ValueError("os nomes das etapas precisam ser únicos")
    if any(len(n) > 50 for n in names):
        raise ValueError("nomes de etapa com até 50 caracteres (viram o identificador da atividade)")
    if "decision" in steps[0]:
        raise ValueError("o processo precisa começar por uma etapa, não por uma decisão")
    plan = []
    for i, s in enumerate(steps):
        nxt = names[i + 1] if i + 1 < len(steps) else FINISHED
        if "decision" in s:
            branches = s["decision"]
            if len(branches) < 2 or "when" in branches[-1] or any("when" not in b for b in branches[:-1]):
                raise ValueError(f"decisão '{s['name']}': ao menos 2 ramos, todos com 'when' menos o último (padrão)")
            outs = branches
        else:
            outs = s.get("actions") or [{"name": "Avançar", "to": nxt}]
        for a in outs:
            if a["to"] not in names and a["to"] not in _END_STATUS:
                raise ValueError(f"'{s['name']}': destino '{a['to']}' não existe")
        plan.append((s, outs))

    T = template["data"]["PROCESS"][0]
    P = copy.deepcopy(T)
    structs = {**T["itemList"], **T["eventList"], **T["elmStructList"]}
    with_form = {a["cdstruct"] for a in T["structActionFormList"]}
    act_tpl = _first((v for v in T["itemList"].values()
                      if v["fgtype"] == ACT and v.get("fgexecutortype") == EXEC_STARTER
                      and v["cdstruct"] in with_form and v.get("fgautoexecution") in (None, "0", "2")),
                     "atividade executada pelo iniciador, com formulário e sem execução automática")
    start_tpl = _first((v for v in structs.values() if v["fgtype"] == START), "evento de início")
    gw_tpl = next((v for v in structs.values() if v["fgtype"] == XOR), None)
    if gw_tpl is None and any("decision" in s for s in steps):
        raise TemplateError("o processo-modelo não tem gateway exclusivo (losango) para as decisões")
    status = {k: v.get("nmrevisionstatus") or "" for k, v in T.get("revisionstatusList", {}).items()}
    ends = [v for v in structs.values() if v["fgtype"] == END]
    used_ends = {a["to"] for _, outs in plan for a in outs if a["to"] in _END_STATUS}
    end_tpls = {k: _first((v for v in ends if re.search(_END_STATUS[k], status.get(str(v.get("cdrevisionstatus")), ""), re.I)),
                          f"evento de fim com situação '{k[1:]}'") for k in used_ends}
    acl_tpl = [x for x in T["pmstructnotifylistList"] if x["cdstruct"] == act_tpl["cdstruct"]]
    ctrl_tpl = [x for x in T["pmnotifyassocctrlList"] if x["cdstruct"] == act_tpl["cdstruct"]]
    action_tpl = _first((a for a in T["structActionList"] if a["cdstruct"] == act_tpl["cdstruct"]), "ação na atividade-modelo")
    actform_tpl = _first((a for a in T["structActionFormList"] if a["cdstruct"] == act_tpl["cdstruct"]), "formulário na ação")
    flow_tpl = _first(T["sequenceFlowList"].values(), "fluxo")
    formassoc_tpl = _first((v[0] for v in T["formAssocList"].values() if v), "formulário associado")
    procform_tpl = _first(T["processFormList"].values(), "formulário do processo")
    formula_tpl = next(iter(T.get("formulaList", {}).values()), None) or {
        "dtinsert": None, "dtupdate": None, "txbignumbercompiled": None, "nmuserupd": None,
        "cdformulatemp": None, "cdoperationtemp": None}
    team_tpl = next(iter(T.get("teamList", {}).values()), None)
    act_rec_tpl = T["activityList"][act_tpl["cdactivity"]]
    lane_tpl = T["laneList"][act_tpl["cdlane"]]

    seq = iter(range(900001, 999999))
    nid = lambda: str(next(seq))

    formulas, cond = {}, _Condition(form_doc)  # fórmulas do processo (decisões e executores) e seus marcadores

    # raias: uma por executor, na ordem em que aparecem
    teams, lanes, lane_of = {}, {}, {}
    for s, _ in plan:
        ex = s.get("executor") or "iniciador"
        if isinstance(ex, dict) and ex.get("field"):  # quem executa vem do formulário; a reserva é a raia
            ex = ex.get("fallback") or "iniciador"
        if ex not in ("iniciador", "gestor") and not (isinstance(ex, dict) and ex.get("team")):
            raise ValueError(f"etapa '{s['name']}': executor deve ser 'iniciador', 'gestor', {{'team': '<equipe>'}} "
                             f"ou {{'field': '<campo com o login>', 'fallback': ...}}")
        key = ex if ex in ("iniciador", "gestor") else ex["team"]
        if key not in ("iniciador", "gestor") and key not in teams:
            if team_tpl is None:
                raise TemplateError("o processo-modelo não tem equipe para servir de modelo")
            teams[key] = {**copy.deepcopy(team_tpl), "cdteam": nid(), "idteam": key, "nmteam": ex.get("name") or key,
                          "oidpermission": None, "cdmapping": None}
        if key not in lanes:
            lanes[key] = {**copy.deepcopy(lane_tpl), "cdlane": nid(),
                          "nmlane": {"iniciador": "Iniciador", "gestor": "Gestor do iniciador"}.get(key) or teams[key]["nmteam"]}
        lane_of[s["name"]] = key
    height = 300
    lx, ly = map(float, lane_tpl["nmpositionxpdl"].split(","))
    for i, lane in enumerate(lanes.values()):
        lane["nmpositionxpdl"] = f"{lx},{ly + i * height}"
    lane_y = {k: ly + i * height + height / 2 for i, k in enumerate(lanes)}

    x = lx + 60.0

    def place(s, lane_key, w, h, dy=0.0):
        nonlocal x
        s.update(cdstruct=nid(), cdlane=lanes[lane_key]["cdlane"], nmpositionxpdl=f"{x},{lane_y[lane_key] - h / 2 + dy}",
                 nmsize=f"{int(w)},{int(h)}")
        x += w + 70
        return s

    first_lane = lane_of[names[0]]
    start = place(copy.deepcopy(start_tpl), first_lane, 50, 50)
    nodes, activities, gen, acts, gws = {}, {}, {}, [], []
    lane_key = first_lane
    for s, _ in plan:
        step = s["name"]
        if "decision" in s:  # decisão fica na raia da etapa anterior
            g = place(copy.deepcopy(gw_tpl), lane_key, 56, 56)
            g.update(idstruct=step, fgexecutortype=EXEC_STARTER, cdteam=None, cdrole=None)
            nodes[step] = g
            gws.append(g)
            continue
        lane_key = lane_of[step]
        a = place(copy.deepcopy(act_tpl), lane_key, 130, 80)
        cdact, cdgen = nid(), nid()
        team = teams.get(lane_key)
        a.update(nmactivity=step, cdactivity=cdact, idstruct=step, idactivity=step,
                 fgexecutortype=EXEC_TEAM if team else EXEC_MANAGER if lane_key == "gestor" else EXEC_STARTER,
                 cdteam=team["cdteam"] if team else None, cdformulaexecutor=None,
                 cdrole=None, fgnotification="2", cdobjectassocgroup=None, cdassoc=None, cdmapping=None)
        ex = s.get("executor")
        if isinstance(ex, dict) and ex.get("field"):
            text, code = cond.executor_formula(ex["field"])
            a["cdformulaexecutor"] = cd = nid()
            a["fgdynamicexecutor"] = "3"  # executor definido pela fórmula (sem isso o SE ignora a fórmula)
            a["fgvalueattribexec"] = "1"
            formulas[cd] = {**copy.deepcopy(formula_tpl), "cdformula": cd, "cdproc": T.get("cdproc"),
                            "cdprod": "39", "txformula": text, "txcompiled": code}
        activities[cdact] = {**copy.deepcopy(act_rec_tpl), "cdactivity": cdact, "idactivity": step,
                             "nmactivity": step, "cdgenactivity": cdgen}
        gen[cdgen] = {**copy.deepcopy(T["gnActivityList"][act_rec_tpl["cdgenactivity"]]), "cdgenactivity": cdgen}
        nodes[step] = a
        acts.append(a)
    end_x = x
    for j, k in enumerate(sorted(end_tpls)):  # fins empilhados na mesma coluna, na raia da última etapa
        x = end_x
        nodes[k] = place(copy.deepcopy(end_tpls[k]), lane_key, 50, 50, (j - (len(end_tpls) - 1) / 2) * 120)
    for lane in lanes.values():
        lane["nmsize"] = f"{int(x - lx)},{height}"

    order = [start, *[nodes[s["name"]] for s, _ in plan], *[nodes[k] for k in sorted(end_tpls)]]
    for i, n in enumerate(order):  # o motor exige início = 0 e primeira atividade = 1
        n.update(nrorder=str(i), nrstruct=str(i + 1))

    flows, actions, actforms, formassoc, action_formulas = {}, [], [], {}, {}
    optional = _optional_formula(form_doc)

    def link(a, b, **extra):
        ax, ay = map(float, a["nmpositionxpdl"].split(","))
        aw, ah = map(float, a["nmsize"].split(","))
        bx, by = map(float, b["nmpositionxpdl"].split(","))
        bw, bh = map(float, b["nmsize"].split(","))
        back = bx < ax  # fluxo de retorno: sai e entra por cima para não cruzar os de ida
        pts = (f"{ax + aw / 2},{ay};{bx + bw / 2},{by}" if back else f"{ax + aw},{ay + ah / 2};{bx},{by + bh / 2}")
        f = {**copy.deepcopy(flow_tpl), "cdflow": nid(), "cdstructfrom": a["cdstruct"], "cdstructto": b["cdstruct"],
             "cdflowtemp": None, "cdgatewaystruct": None, "cdgatewayflowout": None, "cdformula": None,
             "fgdefaultflow": None, "idflow": None, "nmpositionxpdl": pts, **extra}
        flows[f["cdflow"]] = f
        return f

    link(start, nodes[names[0]])
    for s, outs in plan:
        a = nodes[s["name"]]
        if "decision" in s:
            for b in outs:
                if "when" not in b:
                    link(a, nodes[b["to"]], fgdefaultflow="1", idflow=b.get("name"))
                    continue
                text, code = cond.formula(b["when"])
                cd = nid()
                formulas[cd] = {**copy.deepcopy(formula_tpl), "cdformula": cd, "cdproc": T.get("cdproc"),
                                "cdprod": "39", "txformula": text, "txcompiled": code}
                link(a, nodes[b["to"]], cdformula=cd, fgdefaultflow="0", idflow=b.get("name") or b["to"])
            continue
        for n, act in enumerate(outs, 1):
            f = link(a, nodes[act["to"]])
            actions.append({**copy.deepcopy(action_tpl), "cdstruct": a["cdstruct"], "cdtargetflow": f["cdflow"],
                            "cdaction": str(n), "nrorder": str(n), "nmaction": act["name"]})
            action_rule = None
            if act.get("skip_required"):
                action_rule = nid()
                action_formulas[action_rule] = {**copy.deepcopy(formula_tpl), "cdformula": action_rule, "cdproc": T.get("cdproc"),
                                                "cdprod": "39", "txformula": optional[0], "txcompiled": optional[1]}
            actforms.append({**copy.deepcopy(actform_tpl), "cdstruct": a["cdstruct"], "cdaction": str(n),
                             "cdstructactionform": nid(), "cdformula": action_rule, "fgrequirefields": "2",
                             "idform": form["idform"], "oidform": form["oidform"],
                             "oidrevisionform": form["revisionformoid"], "entid": form["entid"]})
        formassoc[a["cdstruct"]] = [{**copy.deepcopy(formassoc_tpl), **form}]

    process_gen = T["processData"]["pmactivity"].get("cdgenactivity")
    P.update(
        laneList={lane["cdlane"]: lane for lane in lanes.values()},
        itemList={s["cdstruct"]: s for s in [*acts, *gws]},
        eventList={start["cdstruct"]: start},
        elmStructList={nodes[k]["cdstruct"]: nodes[k] for k in end_tpls},
        sequenceFlowList=flows, structActionList=actions, structActionFormList=actforms, formAssocList=formassoc,
        activityList=activities,
        gnActivityList={**gen, **{k: v for k, v in T["gnActivityList"].items() if k == process_gen}},
        _codeActivityList=list(activities),
        # lista de acesso do executor: o SE cria duas por atividade e não habilita a próxima sem elas
        pmstructnotifylistList=[{**copy.deepcopy(x), "cdstruct": a["cdstruct"]} for a in acts for x in acl_tpl],
        pmnotifyassocctrlList=[{**copy.deepcopy(x), "cdstruct": a["cdstruct"]} for a in acts for x in ctrl_tpl],
        formulaList=formulas, formulaFormList=action_formulas, objectassocList={}, objectassocgroupList={},
        exportFormulaForm={**optional[2], "cdproc": T.get("cdproc")} if action_formulas else T.get("exportFormulaForm"),
        exportFormula=cond.export(T.get("cdproc")),
        teamList={t["cdteam"]: t for t in teams.values()},
        processFormList={form["oidform"]: {**copy.deepcopy(procform_tpl), **form}},
    )
    for k in ("pmactrevision", "pmactivity"):
        P["processData"][k].update(idactivity=identifier, nmactivity=name)
    out = copy.deepcopy(template)
    out["data"]["PROCESS"] = [P]
    validate(out)
    return out


def validate(doc: dict) -> None:
    """Checa as regras que o motor de workflow cobra em tempo de execução, antes de importar."""
    for P in doc["data"]["PROCESS"]:
        nodes = {**P["itemList"], **P["eventList"], **P["elmStructList"]}
        for f in P["sequenceFlowList"].values():
            if f["cdstructfrom"] not in nodes or f["cdstructto"] not in nodes:
                raise ValueError(f"fluxo {f['cdflow']} aponta para elemento inexistente")
            if f.get("cdformula") and f["cdformula"] not in P.get("formulaList", {}):
                raise ValueError(f"fluxo {f['cdflow']} usa uma fórmula que não está no processo")
        for a in P["structActionList"]:
            f = P["sequenceFlowList"].get(a["cdtargetflow"])
            if not f or f["cdstructfrom"] != a["cdstruct"]:
                raise ValueError(f"ação '{a['nmaction']}' aponta para um fluxo que não sai da própria atividade")
        for g in (n for n in nodes.values() if n["fgtype"] == XOR):
            outs = [f for f in P["sequenceFlowList"].values() if f["cdstructfrom"] == g["cdstruct"]]
            if sum(f.get("fgdefaultflow") == "1" for f in outs) != 1:
                raise ValueError(f"decisão '{g.get('idstruct')}' precisa de exatamente um caminho padrão")
        orders = {n.get("nrorder") for n in nodes.values()}
        if not {"0", "1"} <= orders:
            raise ValueError("o início precisa ter ordem 0 e a primeira atividade ordem 1")
        with_acl = {x["cdstruct"] for x in P["pmstructnotifylistList"]}
        missing = [n["nmactivity"] for n in P["itemList"].values()  # subprocesso (fgprocsync) não tem executor
                   if n["fgtype"] == ACT and n.get("fgprocsync") is None and n["cdstruct"] not in with_acl]
        if missing:
            raise ValueError(f"atividades sem lista de acesso do executor: {missing}")
