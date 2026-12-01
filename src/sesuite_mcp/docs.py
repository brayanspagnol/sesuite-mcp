"""Documentação em Markdown a partir dos exports (.procx / .seform), sem acessar o SE Suite."""
import re

from .formats import procx, seform
from .process_builder import SECRET
from .process_spec import after_text
from .rules import decode, existing_rules

KINDS = {"1": "Atividade", "5": "Início", "8": "Gateway paralelo", "9": "Decisão", "22": "Evento de espera",
         "23": "Evento intermediário", "34": "Término", "40": "Link (envio)", "41": "Link (recebimento)"}
EXECUTORS = {"1": "Equipe", "4": "Iniciador do workflow", "13": "Gestor do iniciador"}  # só os tipos confirmados em execução
# escalonamento por prazo: quem é avisado ou passa a executar (fgnotifiedtype / fgnewexecutertype) e unidade do tempo
WHO = {"1": "usuário", "2": "área", "3": "função", "4": "área/função", "5": "equipe", "7": "iniciador",
       "8": "gestor do iniciador", "9": "gestor do executor"}
FIELDS = {seform.TEXT: "Texto", seform.TEXTAREA: "Texto longo", seform.DATE: "Data", seform.SELECT: "Lista",
          seform.GRID: "Grade", seform.LABEL: "Rótulo", seform.PANEL: "Seção", seform.IMAGE: "Imagem",
          seform.CHECKBOX: "Caixa de seleção", seform.RADIO: "Opção", seform.BUTTON: "Botão"}


def _condition(P: dict, cdformula) -> str:
    """Condição de um caminho de decisão, legível (o SE grava a fórmula com códigos e marcadores)."""
    f = P.get("formulaList", {}).get(str(cdformula)) or {}
    marks = {}
    rel = (P.get("exportFormula") or {}).get("relationList") or {}
    for ent, mark in (rel.get("entity") or {}).items():
        marks[mark] = ent
    for a in (rel.get("entityattrib") or {}).values():
        marks[a["key"]] = a["idname"]
    text = decode(f.get("txformula"))
    text = re.sub(r"[0-9a-f]{32}_\d+", lambda m: marks.get(m.group(0), m.group(0)), text)
    m = re.search(r"\bSE\s*\((.*)\)\s*\n\s*RETORNO VERDADEIRO", text, re.S)
    reads = dict(re.findall(r"(\w+) = VALORCAMPO\('[^']*';'([^']*)'\)", text))
    if not m:
        return "fórmula " + str(cdformula)
    return re.sub(r"\b\w+\b", lambda w: reads.get(w.group(0), w.group(0)), m.group(1)).strip()


def _escalations(P: dict, teams: dict) -> dict:
    """Escalonamentos por prazo de cada etapa, legíveis: {cdstruct: ["após 4 h: avisa iniciador; passa para ..."]}."""
    dl = P.get("deadlineList") or {}
    dn = P.get("deadlineNotifyList") or {}
    users = {k: v.get("nmuser") or v.get("iduser") for k, v in (P.get("userList") or {}).items()}

    def who(code, team, user):
        name = WHO.get(str(code), f"tipo {code}")
        return f"{name} {teams.get(str(team), team)}" if team else \
            f"{name} {users.get(str(user), user)}" if user else name
    out = {}
    rows = P.get("structDeadlineList") or []
    for r in sorted(rows, key=lambda r: (dl.get(r["cddeadline"]) or {}).get("iddeadline") or ""):
        d = dl.get(r["cddeadline"]) or dl.get(str(r["cddeadline"]))
        if not d:
            continue
        when = after_text(d.get("fgdurationunit"), d.get("qtduration"), d.get("qtminutes"))
        notified = sorted((dn.get(r["cddeadline"]) or {}).values(), key=lambda x: int(x.get("nrsequence") or 0))
        names = [who(x.get("fgnotifiedtype"), x.get("cdteam"), x.get("cduser")) for x in notified]
        parts = [f"avisa {', '.join(names)}"] if names else []
        if d.get("fgnewexecutertype"):
            parts.append("passa a etapa para " + who(d["fgnewexecutertype"], d.get("cdteam"), d.get("cduser")))
        out.setdefault(r["cdstruct"], []).append(f"após {when}: {'; '.join(parts) or 'sem ação'}")
    return out


def _integration(P: dict, n: dict, nodes: dict) -> list[str]:
    """Atividade de sistema: fonte REST, o que envia (campo ou valor fixo), o que grava de volta e o caminho de erro."""
    E = P.get("exportWebservice") or {}
    w = (E.get("webserviceConfig") or {}).get(str(n.get("cdwsconfig"))) or {}
    if w.get("fgtype") != "2":
        return ["- Atividade de sistema" + (f" (integração {n['cdwsconfig']}, não REST)" if n.get("cdwsconfig") else "")]
    src = (E.get("restDataSource") or {}).get(w.get("oidrestdatasource")) or {}
    cols = {k: a.get("idname") for k, a in (E.get("attribute") or {}).items()}
    rows = lambda k: sorted((r for r in (E.get(k) or {}).values() if str(r.get("cdws")) == str(w["cdws"])),
                            key=lambda r: int(r.get("nrfield03") or 0))
    def origin(r):  # valor fixo de segredo não aparece no documento
        if r.get("fgtypefrom") == "2":
            return "'***'" if SECRET.search(r["dsobjectpath"]) else f"'{r.get('nmvalue')}'"
        a = r.get("oidattribute")
        return f"campo `{cols.get(a, a)}`" if a else f"(origem tipo {r.get('fgtypefrom')})"
    send = [f"{r['dsobjectpath']} ← {origin(r)}" for r in rows("requestParamConfig")]
    recv = [f"{r['dsobjectpath']} → campo `{cols.get(r.get('oidattribute'), r.get('oidattribute'))}`"
            for r in rows("responseParamConfig")]
    out = [f"- Integração REST: fonte `{src.get('iddatasource') or w.get('oidrestdatasource')}`"
           + (f" ({src['nmdatasource']})" if src.get("nmdatasource") else ""),
           f"- Envia: {'; '.join(send) or 'nada'}", f"- Recebe: {'; '.join(recv) or 'nada'}"]
    f = P["sequenceFlowList"].get(str(n.get("cdexceptionflow")))
    if f and n.get("fgexceptionaction") == "3":
        dst, seen = nodes.get(f["cdstructto"]), set()
        while dst and dst["fgtype"] in ("40", "41") and dst["cdstruct"] not in seen:  # atravessa o par de links
            seen.add(dst["cdstruct"])
            nxt = next((g for g in P["sequenceFlowList"].values() if g["cdstructfrom"] == dst["cdstruct"]), None)
            dst = nodes.get(nxt["cdstructto"]) if nxt else None
        out.append(f"- Erro na chamada: segue para {_name(dst) if dst else '?'}")
    return out


def _name(n):
    return n.get("nmactivity") or n.get("idstruct") or n["cdstruct"]


def process_markdown(doc: dict) -> str:
    out = []
    for P in [procx.main_process(doc)]:  # os filhos de subprocesso vêm no pacote como outros processos
        meta = P["processData"]["pmactivity"]
        nodes = {**P["itemList"], **P["eventList"], **P["elmStructList"]}
        outgoing = {}
        for f in P["sequenceFlowList"].values():
            outgoing.setdefault(f["cdstructfrom"], []).append(f)
        free = {(x["cdstruct"], x["cdaction"]): x.get("cdformula") for x in P.get("structActionFormList") or []}
        actions = {}
        for a in P["structActionList"]:
            actions.setdefault(a["cdstruct"], []).append(a)
        forms = {k: [x["idform"] + " - " + x["nmform"] for x in v] for k, v in P["formAssocList"].items()}
        lanes = {k: v["nmlane"] for k, v in P["laneList"].items()}
        teams = {k: f"{v.get('idteam')} - {v.get('nmteam')}" for k, v in (P.get("teamList") or {}).items()}
        rs = P.get("revisionstatusList") or {}
        if isinstance(rs, list):  # alguns exports trazem a lista em vez do dicionário por código
            rs = {str(x.get("cdrevisionstatus")): x for x in rs}
        status = {k: f"{v.get('idrevisionstatus')} - {v.get('nmrevisionstatus')}" for k, v in rs.items()}
        escalations = _escalations(P, teams)

        # o nome vale o da revisão: o import de um identificador existente não troca o do cabeçalho (pmactivity)
        title = (P["processData"].get("pmactrevision") or {}).get("nmactivity") or meta["nmactivity"]
        out += [f"# {meta['idactivity']} - {title}", ""]
        if meta.get("txactivity"):
            out += [meta["txactivity"], ""]
        pd = P["processData"]
        pp, pr = pd.get("pmprocess") or {}, pd.get("pmactrevision") or {}

        def holder(ctrl, team, dept):  # 7 = equipe, 3 = área (códigos vistos nos processos reais)
            if ctrl == "7":
                return f"equipe {teams.get(str(team), team)}" if team else "equipe (não definida)"
            return f"área {dept}" if ctrl == "3" and dept else "não definido"
        out += ["## Gestão e segurança", "",
                f"- Gestor do workflow: {holder(pr.get('fgctrlwfmanager'), pr.get('cdteamwfmanager'), pr.get('cddeptwfmanager'))}",
                f"- Responsável pelo processo: {holder(pp.get('fgctrlmanager'), pp.get('cdteammanager'), pp.get('cddeptmanager'))}",
                "- Consulta das instâncias: " + ("lista de segurança do processo" if pr.get("fgmodelwfsecurity") == "1"
                                                 else "definida na instância" + (" pelo iniciador" if pr.get("fgstartereditsecur") == "1" else "")),
                f"- Lista de segurança: {'herdada do tipo de processo' if meta.get('fgusetypeaccess') == '1' else 'própria do processo'}"
                " (quem inicia e quem vê não vão no arquivo exportado; confira no SE)", "",
                "## Raias", "", *[f"- {n}" for n in lanes.values()], "", "## Etapas", ""]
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
            sub = n["fgtype"] == "1" and n.get("activitytype") == "1"
            kind = "Subprocesso" if sub else KINDS.get(n["fgtype"], f"Elemento tipo {n['fgtype']}")
            out.append(f"### {i}. {_name(n)} ({kind})")
            if sub:
                out.append(f"- Subprocesso: `{n.get('idstruct')}` ("
                           f"{'espera o filho terminar' if n.get('fgprocsync') == '1' else 'não espera o filho'})")
            if n["fgtype"] == "1" and not sub:
                ex = n.get("fgexecutortype")
                out.append(f"- Raia: {lanes.get(n.get('cdlane'), '-')}")
                who = EXECUTORS.get(ex, f"tipo {ex}")
                if ex == "1" and n.get("cdteam"):
                    who += f" {teams.get(str(n['cdteam']), n['cdteam'])}"
                out.append(f"- Identificador: `{n.get('idstruct')}`")
                out.append(f"- Executor: {who}")
                if str(n.get("qthours") or "0") not in ("0", ""):
                    mins = int(float(n["qthours"]))
                    out.append(f"- Prazo: {mins // 60} h" + (f" {mins % 60} min" if mins % 60 else ""))
                for e in escalations.get(n["cdstruct"], []):
                    out.append(f"- Escalonamento {e}")
                if n.get("txactivity"):
                    out.append(f"- Instruções: {n['txactivity']}")
                if n.get("cdformulaexecutor"):  # executor trocado por fórmula ao habilitar a etapa
                    f = (P.get("formulaList") or {}).get(str(n["cdformulaexecutor"])) or {}
                    rel = (P.get("exportFormula") or {}).get("relationList") or {}
                    marks = {a["key"]: a["idname"] for a in (rel.get("entityattrib") or {}).values()}
                    cols = [marks.get(m, m) for m in re.findall(r"[0-9a-f]{32}_\d+", f.get("txformula") or "") if m in marks]
                    out.append(f"- Executor definido no formulário: matrícula do campo `{cols[0]}` (se vazio, o executor acima)"
                               if cols else "- Executor definido por fórmula")
                if n.get("fgsystemactivity") == "1":
                    out += _integration(P, n, nodes)
                if forms.get(n["cdstruct"]):
                    out.append(f"- Formulário: {', '.join(forms[n['cdstruct']])}")
                for a in sorted(actions.get(n["cdstruct"], []), key=lambda a: int(a.get("nrorder") or 0)):
                    f = P["sequenceFlowList"].get(a["cdtargetflow"])
                    dest = _name(nodes[f["cdstructto"]]) if f and f["cdstructto"] in nodes else "?"
                    rule = (P.get("formulaFormList") or {}).get(str(free.get((a["cdstruct"], a["cdaction"]))))
                    note = " (não cobra campos obrigatórios)" if rule and \
                        re.search(r"getActionValue\('','','','[^']+'", rule.get("txcompiled", "")) else ""
                    out.append(f"- Ação **{a['nmaction']}** → {dest}{note}")
            else:
                if n["fgtype"] == "34" and status.get(str(n.get("cdrevisionstatus"))):
                    out.append(f"- Situação final da instância: {status[str(n['cdrevisionstatus'])]}")
                for f in sorted(outgoing.get(n["cdstruct"], []), key=lambda f: f.get("fgdefaultflow") == "1"):
                    label = f.get("nmflow") or f.get("idflow")
                    label = f" ({label})" if label else ""
                    if f.get("cdformula"):
                        label += f" quando `{_condition(P, f['cdformula'])}`"
                    elif n["fgtype"] in ("8", "9") and f.get("fgdefaultflow") == "1":
                        label += " (caminho padrão)"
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
    sections = [v for v in items if v["fgtype"] == seform.PANEL and v.get("idstruct")]
    if sections:
        out += ["", "## Seções", "", *[f"- {v['nmlabel']}: `{v['idstruct']}`" for v in sections]]
    rules = [r for r in existing_rules(doc) if r["source"]]
    if rules:
        out += ["", "## Regras", ""]
        for r in sorted(rules, key=lambda r: (r["event"], r["field"] or "")):
            out += [f"### {r['event'].capitalize()}" + (f": {r['field']}" if r["field"] else ""), "", "```",
                    r["source"], "```", ""]
    return "\n".join(out) + "\n"
