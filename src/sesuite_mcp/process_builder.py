"""Gera um processo de workflow a partir de um processo-modelo exportado do próprio ambiente.

O modelo empresta os registros que o SE espera (atividade, fluxo, raia, ação, listas de acesso);
o import do SE renumera todos os códigos (cd*), então os números usados aqui são temporários.
Requisitos do modelo: uma atividade cujo executor é o iniciador (fgexecutortype "4"), sem execução
automática, com formulário vinculado na ação, e um evento de Término.
"""
import copy
import re

ACT, START, END = "1", "5", "34"
EXEC_STARTER = "4"  # executor = iniciador do workflow


class TemplateError(ValueError):
    pass


def _first(items, what):
    for x in items:
        return x
    raise TemplateError(f"o processo-modelo não tem {what}")


def build_linear(template: dict, identifier: str, name: str, steps: list[str], form: dict) -> dict:
    """Início -> steps (todas executadas pelo iniciador, com o formulário `form`) -> Término.

    form: referências do formulário (ver formats.seform.form_refs).
    """
    if not steps:
        raise ValueError("informe ao menos uma etapa")
    T = template["data"]["PROCESS"][0]
    P = copy.deepcopy(T)
    structs = {**T["itemList"], **T["eventList"], **T["elmStructList"]}
    with_form = {a["cdstruct"] for a in T["structActionFormList"]}
    act_tpl = _first((v for v in T["itemList"].values()
                      if v["fgtype"] == ACT and v.get("fgexecutortype") == EXEC_STARTER
                      and v["cdstruct"] in with_form and v.get("fgautoexecution") in (None, "0", "2")),
                     "atividade executada pelo iniciador, com formulário e sem execução automática")
    start_tpl = _first((v for v in structs.values() if v["fgtype"] == START), "evento de início")
    # o fim define a situação final da instância; "Cancelar" também é tipo 34, então escolhe pela situação
    status = {k: v.get("nmrevisionstatus") or "" for k, v in T.get("revisionstatusList", {}).items()}
    ends = [v for v in structs.values() if v["fgtype"] == END]
    end_tpl = _first((v for v in ends if re.search(r"finaliz|conclu|encerr", status.get(str(v.get("cdrevisionstatus")), ""), re.I)),
                     "evento de término com situação de conclusão (Finalizado/Concluído)")
    acl_tpl = [x for x in T["pmstructnotifylistList"] if x["cdstruct"] == act_tpl["cdstruct"]]
    ctrl_tpl = [x for x in T["pmnotifyassocctrlList"] if x["cdstruct"] == act_tpl["cdstruct"]]
    action_tpl = _first((a for a in T["structActionList"] if a["cdstruct"] == act_tpl["cdstruct"]), "ação na atividade-modelo")
    actform_tpl = _first((a for a in T["structActionFormList"] if a["cdstruct"] == act_tpl["cdstruct"]), "formulário na ação")
    flow_tpl = _first(T["sequenceFlowList"].values(), "fluxo")
    formassoc_tpl = _first((v[0] for v in T["formAssocList"].values() if v), "formulário associado")
    procform_tpl = _first(T["processFormList"].values(), "formulário do processo")
    act_rec_tpl = T["activityList"][act_tpl["cdactivity"]]
    lane = copy.deepcopy(T["laneList"][act_tpl["cdlane"]])

    seq = iter(range(900001, 999999))
    nid = lambda: str(next(seq))
    height, x = 250, 60.0
    cy = float(lane["nmpositionxpdl"].split(",")[1]) + height / 2

    def place(s, w, h):
        nonlocal x
        s.update(cdstruct=nid(), cdlane=lane["cdlane"], nmpositionxpdl=f"{x},{cy - h / 2}", nmsize=f"{int(w)},{int(h)}")
        x += w + 70
        return s

    start = place(copy.deepcopy(start_tpl), 50, 50)
    acts, activities, gen = [], {}, {}
    for i, step in enumerate(steps, 1):
        s = place(copy.deepcopy(act_tpl), 130, 80)
        cdact, cdgen = nid(), nid()
        s.update(nmactivity=step, cdactivity=cdact, idstruct=f"Atv{i}", idactivity=f"Atv{i}", fgexecutortype=EXEC_STARTER,
                 fgnotification="2", cdobjectassocgroup=None, cdassoc=None, cdmapping=None)
        activities[cdact] = {**copy.deepcopy(act_rec_tpl), "cdactivity": cdact, "idactivity": s["idactivity"],
                             "nmactivity": step, "cdgenactivity": cdgen}
        gen[cdgen] = {**copy.deepcopy(T["gnActivityList"][act_rec_tpl["cdgenactivity"]]), "cdgenactivity": cdgen}
        acts.append(s)
    end = place(copy.deepcopy(end_tpl), 50, 50)
    lane["nmsize"] = f"{int(x)},{height}"

    chain = [start, *acts, end]
    for i, n in enumerate(chain):  # o motor exige início = 0 e primeira atividade = 1
        n.update(nrorder=str(i), nrstruct=str(i + 1))

    flows, actions, actforms, formassoc = {}, [], [], {}
    for a, b in zip(chain, chain[1:]):
        ax, ay = map(float, a["nmpositionxpdl"].split(","))
        aw, ah = map(float, a["nmsize"].split(","))
        bx, by = map(float, b["nmpositionxpdl"].split(","))
        bh = float(b["nmsize"].split(",")[1])
        f = {**copy.deepcopy(flow_tpl), "cdflow": nid(), "cdstructfrom": a["cdstruct"], "cdstructto": b["cdstruct"],
             "cdflowtemp": None, "cdgatewaystruct": None, "cdgatewayflowout": None,
             "nmpositionxpdl": f"{ax + aw},{ay + ah / 2};{bx},{by + bh / 2}"}
        flows[f["cdflow"]] = f
        if a["fgtype"] != ACT:
            continue
        actions.append({**copy.deepcopy(action_tpl), "cdstruct": a["cdstruct"], "cdtargetflow": f["cdflow"],
                        "cdaction": "1", "nrorder": "1", "nmaction": "Avançar"})
        actforms.append({**copy.deepcopy(actform_tpl), "cdstruct": a["cdstruct"], "cdaction": "1",
                         "cdstructactionform": nid(), "cdformula": None, "fgrequirefields": "2",
                         "idform": form["idform"], "oidform": form["oidform"],
                         "oidrevisionform": form["revisionformoid"], "entid": form["entid"]})
        formassoc[a["cdstruct"]] = [{**copy.deepcopy(formassoc_tpl), **form}]

    process_gen = T["processData"]["pmactivity"].get("cdgenactivity")
    P.update(
        laneList={lane["cdlane"]: lane},
        itemList={s["cdstruct"]: s for s in acts},
        eventList={start["cdstruct"]: start},
        elmStructList={end["cdstruct"]: end},
        sequenceFlowList=flows, structActionList=actions, structActionFormList=actforms, formAssocList=formassoc,
        activityList=activities,
        gnActivityList={**gen, **{k: v for k, v in T["gnActivityList"].items() if k == process_gen}},
        _codeActivityList=list(activities),
        # lista de acesso do executor: o SE cria duas por atividade e não habilita a próxima sem elas
        pmstructnotifylistList=[{**copy.deepcopy(x), "cdstruct": a["cdstruct"]} for a in acts for x in acl_tpl],
        pmnotifyassocctrlList=[{**copy.deepcopy(x), "cdstruct": a["cdstruct"]} for a in acts for x in ctrl_tpl],
        formulaList={}, formulaFormList={}, objectassocList={}, objectassocgroupList={},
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
        for a in P["structActionList"]:
            f = P["sequenceFlowList"].get(a["cdtargetflow"])
            if not f or f["cdstructfrom"] != a["cdstruct"]:
                raise ValueError(f"ação '{a['nmaction']}' aponta para um fluxo que não sai da própria atividade")
        orders = {n.get("nrorder") for n in nodes.values()}
        if not {"0", "1"} <= orders:
            raise ValueError("o início precisa ter ordem 0 e a primeira atividade ordem 1")
        with_acl = {x["cdstruct"] for x in P["pmstructnotifylistList"]}
        missing = [n["nmactivity"] for n in P["itemList"].values() if n["fgtype"] == ACT and n["cdstruct"] not in with_acl]
        if missing:
            raise ValueError(f"atividades sem lista de acesso do executor: {missing}")
