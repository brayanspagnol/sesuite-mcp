"""Documentação em Markdown a partir dos exports (.procx / .seform), sem acessar o SE Suite."""
from .formats import seform

KINDS = {"1": "Atividade", "5": "Início", "8": "Gateway paralelo", "9": "Decisão", "22": "Evento de espera",
         "23": "Evento intermediário", "34": "Término", "40": "Link (envio)", "41": "Link (recebimento)"}
EXECUTORS = {"1": "Equipe", "4": "Iniciador do workflow"}  # só os tipos confirmados em execução
FIELDS = {seform.TEXT: "Texto", seform.TEXTAREA: "Texto longo", seform.DATE: "Data", seform.SELECT: "Lista",
          seform.GRID: "Grade", seform.LABEL: "Rótulo", seform.PANEL: "Seção", seform.IMAGE: "Imagem"}


def _name(n):
    return n.get("nmactivity") or n.get("idstruct") or n["cdstruct"]


def process_markdown(doc: dict) -> str:
    out = []
    for P in doc["data"]["PROCESS"]:
        meta = P["processData"]["pmactivity"]
        nodes = {**P["itemList"], **P["eventList"], **P["elmStructList"]}
        outgoing = {}
        for f in P["sequenceFlowList"].values():
            outgoing.setdefault(f["cdstructfrom"], []).append(f)
        actions = {}
        for a in P["structActionList"]:
            actions.setdefault(a["cdstruct"], []).append(a)
        forms = {k: [x["idform"] + " - " + x["nmform"] for x in v] for k, v in P["formAssocList"].items()}
        lanes = {k: v["nmlane"] for k, v in P["laneList"].items()}
        status = {k: f"{v.get('idrevisionstatus')} - {v.get('nmrevisionstatus')}" for k, v in P.get("revisionstatusList", {}).items()}

        out += [f"# {meta['idactivity']} - {meta['nmactivity']}", ""]
        if meta.get("txactivity"):
            out += [meta["txactivity"], ""]
        out += ["## Raias", "", *[f"- {n}" for n in lanes.values()], "", "## Etapas", ""]
        start = next((n for n in nodes.values() if n["fgtype"] == "5"), None)
        order, queue, seen = [], [start] if start else [], set()
        while queue:  # percorre o fluxo a partir do início, na ordem em que as etapas acontecem
            n = queue.pop(0)
            if n["cdstruct"] in seen:
                continue
            seen.add(n["cdstruct"])
            order.append(n)
            queue += sorted((nodes[f["cdstructto"]] for f in outgoing.get(n["cdstruct"], [])),
                            key=lambda m: int(m.get("nrorder") or 0))
        order += [n for n in nodes.values() if n["cdstruct"] not in seen]
        for i, n in enumerate(order, 1):
            kind = KINDS.get(n["fgtype"], f"Elemento tipo {n['fgtype']}")
            out.append(f"### {i}. {_name(n)} ({kind})")
            if n["fgtype"] == "1":
                ex = n.get("fgexecutortype")
                out.append(f"- Raia: {lanes.get(n.get('cdlane'), '-')}")
                out.append(f"- Executor: {EXECUTORS.get(ex, f'tipo {ex}')}")
                if forms.get(n["cdstruct"]):
                    out.append(f"- Formulário: {', '.join(forms[n['cdstruct']])}")
                for a in sorted(actions.get(n["cdstruct"], []), key=lambda a: int(a.get("nrorder") or 0)):
                    f = P["sequenceFlowList"].get(a["cdtargetflow"])
                    dest = _name(nodes[f["cdstructto"]]) if f and f["cdstructto"] in nodes else "?"
                    out.append(f"- Ação **{a['nmaction']}** → {dest}")
            else:
                if n["fgtype"] == "34" and status.get(str(n.get("cdrevisionstatus"))):
                    out.append(f"- Situação final da instância: {status[str(n['cdrevisionstatus'])]}")
                for f in outgoing.get(n["cdstruct"], []):
                    label = f" ({f['nmflow']})" if f.get("nmflow") else ""
                    out.append(f"- Segue para: {_name(nodes[f['cdstructto']])}{label}")
            out.append("")
    return "\n".join(out)


def form_markdown(doc: dict) -> str:
    f = doc["form"]
    rev = next(iter(f["formData"].values()))
    attrs = {a["oidattrmodel"]: a for a in f["AttListData"].values()}
    items = sorted(f["itemList"].values(), key=lambda v: (float(v["vlposy"]), float(v["vlposx"])))
    out = [f"# Formulário {rev['idform']} - {rev['nmform']}", "",
           f"Tabela: `{f['entityList'][f['oidentity']]['idname']}`", "",
           "| Campo | Tipo | Coluna | Obrigatório |", "|---|---|---|---|"]
    for v in items:
        if v["fgtype"] in (seform.PANEL, seform.LABEL, seform.IMAGE):
            continue
        a = attrs.get(v.get("oidattributemodel") or "")
        out.append(f"| {v['nmlabel']} | {FIELDS.get(v['fgtype'], v['fgtype'])} | {a['idname'] if a else '-'} | "
                   f"{'sim' if v.get('fgrequired') == '1' else 'não'} |")
    return "\n".join(out) + "\n"
