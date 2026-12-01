"""Gera um processo de workflow a partir de um processo-modelo exportado do próprio ambiente.

O modelo empresta os registros que o SE espera (atividade, decisão, fluxo, raia, ação, listas de acesso);
o import do SE renumera todos os códigos (cd*), então os números usados aqui são temporários.
Requisitos do modelo: uma atividade cujo executor é o iniciador (fgexecutortype "4"), sem execução
automática, com formulário vinculado na ação, e eventos de fim com situação de conclusão e de cancelamento.
Para decisões automáticas o modelo precisa de um gateway exclusivo (losango XOR).
"""
import copy
import html
import re
import uuid

from . import process_spec
from .formats import procx, seform
from .formulas import Condition, optional_formula
from .process_draw import (ABOVE, ACT, AH, AW, BELOW, CANCEL_W, CENTER, END, EV, LABEL_W, LANE_W, LINK_RECV, LINK_SEND,
                           MSG, ROW_H, START, STYLE, XOR, _box, _text_box, cost, label_at, link_spot, paths)
from .process_spec import (_END_STATUS, CANCELED, EXEC_MANAGER, EXEC_STARTER, EXEC_TEAM, ON_MESSAGE, ON_START,
                           PROCESS_MAIL, _minutes)

# destinatário de notificação (pmstructnotifylist.fgaccesstype): equipe, iniciador, executor de outra etapa e campo
# do formulário com a matrícula (o executor da própria atividade, 6, vem do modelo)
TO_TEAM, TO_STARTER, TO_STEP, TO_FIELD = "1", "30", "32", "41"
# gestor do workflow e responsável pelo processo (processData): controle 7 = equipe, 3 = área (vistos nos reais);
# papel funcional (cdrole*) fica vazio: não está entre as dependências que o import liga
CTRL_TEAM = "7"
WF_MANAGER = ("fgctrlwfmanager", "cdteamwfmanager", "cdrolewfmanager", "cduserwfmanager", "cddeptwfmanager", "cdposwfmanager")
OWNER = ("fgctrlmanager", "cdteammanager", "cdrolemanager", "cdusermanager", "cddeptmanager", "cdpositionmanager")
# campos de atividade comum que o subprocesso deixa vazios (como nos exports do SE)
SUB_EMPTY = ("fgapplicationtype", "fgnotification", "fgsynchronizedact", "fgdynamicexecutor", "fgvalueattribexec", "fgloop",
             "fgcompensation", "fgshowonlyform", "fgcauseanalysis", "fgdynamicduration")
# atividade de sistema (integração REST): partes do exportWebservice que o gerador preenche, onde vai cada parâmetro e
# que tipo de campo combina com cada tipo de parâmetro (coluna: fgtypeattribute; texto aceita qualquer um)
WS_KEYS = ("webserviceConfig", "restDataSource", "restMethod", "requestParamConfig", "responseParamConfig",
           "requestParamConfigByPath", "responseParamConfigByPath", "attribute", "entity")
SEND_PARAMS = ("REQUEST_BODY", "QUERY", "HEADER", "PATH")
COLUMN_KIND = {"1": "texto", "2": "texto", "3": "número", "4": "número", "5": "hora", "6": "data", "7": "caixa de seleção"}
PARAM_KIND = {"STRING": "texto", "NUMERIC": "número", "DECIMAL": "número", "DATE": "data", "BOOLEAN": "caixa de seleção"}
REST_SOURCE = ("dsaccesstokenurl", "dstokenjwt", "dsurl", "dtinsert", "dtupdate", "fgauthtype", "fgenabled", "fgtemplate",
               "fgusesuitedomain", "flphoto", "iddatasource", "nmbasicpassword", "nmbasicuser", "nmclientid", "nmclientsecret",
               "nmdatasource", "nmscope", "nmuserupd", "nrtimeout", "nrversion", "oid", "oidcredential", "oidpermission")
SECRET = re.compile(r"senha|token|secret|password|passwd|authorization", re.I)  # valor fixo disso não vai no processo
# listas do modelo que o processo gerado não usa, pelo campo que as cita: apps externos, webservices (a fonte REST
# leva segredos), prazos com escalonamento, rotas de aprovação, checklists, cargos e usuários
INHERITED = {"cdextapp": ("extAppList", "extAppParamsList", "_codeExtAppList"), "cdwsconfig": ("exportWebservice",),
             "cddeadline": ("deadlineList", "structDeadlineList", "deadlineNotifyList"),
             "cdapprovalroute": ("approvalrouteList", "approvalrouteListTo", "approvrouteModuleList", "approvrouteRespList"),
             "cdchecklist": ("checklistList", "checklistListTo", "checklistItemList", "checklistItemListTo",
                             "checklistModuleList"),
             "cdposition": ("positionList",), "cduser": ("userList",)}


class TemplateError(ValueError):
    pass


def _first(items, what):
    for x in items:
        return x
    raise TemplateError(f"o processo-modelo não tem {what}")


def build_linear(template: dict, identifier: str, name: str, steps: list[str], form_doc: dict) -> dict:
    """Início -> etapas em sequência (botão Avançar) -> Término."""
    return build_process(template, identifier, name, [{"name": s} for s in steps], form_doc)


def build_process(template: dict, identifier: str, name: str, steps: list[dict], form_doc: dict,
                  description: str | None = None, security: dict | None = None,
                  process_mail: dict | None = None, children: dict | None = None, sources: dict | None = None) -> dict:
    """Processo com raias por executor e o formulário `form_doc` em todas as etapas.

    steps: [{"name": "Triagem", "executor": {"team": "TI*", "name": "Equipe TI"},
             "deadline": {"hours": 8}, "description": "Classifique e priorize a solicitação.",
             "actions": [{"name": "Atender", "to": "Prioridade alta?"}, {"name": "Cancelar", "to": "@cancelado"}]},
            {"name": "Prioridade alta?", "decision": [
                {"name": "Sim", "when": {"field": "prioridade", "equals": "Alta"}, "to": "Atendimento urgente"},
                {"name": "Não", "to": "Atendimento normal"}]}, ...]
    deadline: prazo da etapa, {"hours": n} ou {"days": n} (dia = 8 h úteis); sem ele, a etapa não tem prazo.
    escalate (escalonamento por prazo, contado de quando a etapa chega): [{"after": "4h", "notify": [quem],
    "reassign": quem}] com after '30m' | '4h' | '2d' | '1w' (dia de 24 h, mínimo 15 min), ao menos um de notify
    (avisar) e reassign (passar a etapa para); quem = "iniciador" | "gestor do iniciador" | "gestor do executor" |
    {"team": "<equipe>"} | {"user": "<matrícula>"}.
    description: instruções da etapa (descrição da atividade).
    notify (e-mail ao executor da etapa): true = quando a etapa chega; ou {"start": true (padrão), "finish": bool,
    "due": {"hours": n} (aviso n antes do vencimento), "late": true | {"every": {"hours": n}, "times": k} (aviso no
    vencimento, repetido a cada n até k vezes)}; "due" e "late" exigem "deadline"; mínimo de 15 minutos.
    Etapa de mensagem (evento de e-mail no fluxo, sem tarefa): {"name": "Avisar conclusão", "to": "@finalizado",
    "message": {"to": ["iniciador", {"team": "<equipe>"}, {"field": "<campo com a matrícula>"},
    {"step": "<etapa>"}], "subject": "Card {numcard} concluído", "body": "Texto...\n{link}"}}: segue para "to"
    (padrão: o próximo item da lista); {campo} vira o valor do campo na instância e {link}, o link da instância;
    {"step": X} avisa quem executou a etapa X. Aponte botões ou ramos para ela pelo nome.
    Subprocesso (etapa que inicia outro processo já existente no SE): {"name": "Rodar filho", "subprocess":
    "<identificador do filho>", "wait": true (o pai espera o filho terminar), "share_form": true (o filho recebe os
    dados do formulário), "copy_starter": true (mesmo iniciador), "to": "<próxima>"}, sem botões nem executor.
    children (argumento): {"<identificador do filho>": export .procx do filho, já lido}; o export completo vai junto
    no pacote (sem ele o import do SE descarta a etapa calado) e o import abre uma revisão nova do filho.
    Atividade de sistema (chama uma fonte REST já cadastrada no SE): {"name": "Enviar ao N8N", "system": {"source":
    "<fonte>", "send": {"<parâmetro>": "<campo>" | {"value": <fixo>}}, "receive": {"<parâmetro>": "<campo>"}},
    "on_error": "<etapa de pessoa>", "to": "<próxima>"}; só parâmetros de primeiro nível, campo do formulário de tipo
    compatível, valor fixo nunca é segredo. sources (argumento): {"<fonte>": datasource.rest_source(...)}.
    description (argumento): descrição do processo.
    process_mail (argumento): {"start": bool, "finish": bool, "cancel": bool}: e-mails do próprio SE ao iniciar
    (para o responsável pelo processo, security.owner), ao encerrar (para o iniciador) e ao cancelar (iniciador,
    gestor do workflow e executores); sem ele, vale o do modelo.
    Desenho: rótulo nos ramos das decisões e nos fluxos de etapas com mais de um botão; fluxo direto que não
    passa sem atravessar outra etapa vira par de links, como os retornos e o cancelamento.
    Ação com "skip_required": true (ex.: Devolver, Cancelar) não cobra os campos obrigatórios.
    Destinos: nome de outra etapa ou decisão, "@finalizado" ou "@cancelado". Sem "actions", a etapa ganha
    "Avançar" para o próximo item da lista (ou "@finalizado", se for o último). Executor padrão: o iniciador.
    Decisão: roteia sozinha pelo valor dos campos; o último ramo, sem "when", é o caminho padrão.
    O identificador de cada etapa no SE é o próprio nome (é o que ATIVIDADE('Identificador') devolve nas regras do formulário).
    Executor: "iniciador" (padrão), {"team": "<equipe>", "name": ...}, "gestor" (gestor do iniciador; não testado
    em execução) ou {"field": "<campo com a MATRÍCULA do usuário>", "fallback": "iniciador" | {"team": ...}}:
    a etapa vai para o usuário cuja matrícula está no campo (preencha com a regra {"from": "usuario_matricula"});
    com o campo vazio, fica com o fallback. Essas etapas ficam numa raia própria, com o "name" do executor
    (padrão "Responsável").
    security (argumento): {"manager": {"team": "TI", "name": ...}, "owner": {"team": ...},
                           "inherit_type": true, "instances": "process" | "starter"}
    manager: gestor do workflow (gestor das instâncias); padrão: a primeira equipe executora (sem nenhuma, fica o
    do modelo). owner: responsável pelo processo (padrão: o do modelo). inherit_type: o processo herda a lista de
    segurança do tipo do processo-modelo (quem vê e quem inicia); sem ele, vale o do modelo (lista própria, que o
    .procx não leva: configure no SE). instances: "process" (padrão, como nos reais) = a instância segue a lista
    do processo e ninguém a altera na execução; "starter" = o iniciador define quem consulta a instância.
    """
    form = seform.form_refs(form_doc)
    plan = process_spec.plan(steps, security, process_mail)
    kids = _children(plan.steps, identifier, children)
    b = _Build(template, form_doc, form, plan, kids, sources)
    b.add_lanes()
    b.add_nodes()
    b.add_edges()
    b.put_rows()
    b.place()
    b.route()
    b.buttons()
    b.notify_lists()
    b.add_deadlines()
    b.assemble()
    b.process_data(identifier, name, description)
    out = copy.deepcopy(template)
    pkg = {}  # o export completo de cada filho vai junto, como o SE exporta: [filhos..., pai]
    for doc in kids.values():
        for P in procx.processes(doc):
            pkg.setdefault(P["processData"]["pmactivity"].get("idactivity"), P)
    out["data"]["PROCESS"] = [*copy.deepcopy(list(pkg.values())), b.P]
    validate(out)
    return out


def _children(plan: list, identifier: str, children: dict | None) -> dict:
    """Export (.procx do SE, já lido) de cada processo filho citado em subprocesso, pelo identificador."""
    out = {}
    for s, _ in plan:
        if "subprocess" not in s:
            continue
        cid = s["subprocess"]
        if cid == identifier:
            raise ValueError(f"subprocesso '{s['name']}': o processo não pode iniciar a si mesmo")
        doc = (children or {}).get(cid)
        if doc is None:
            raise ValueError(f"subprocesso '{s['name']}': falta o export do processo filho '{cid}' (children="
                             f"{{'{cid}': <export .procx do filho>}}; o filho precisa existir no SE: exporte com "
                             "se_export_process)")
        got = procx.main_process(doc)["processData"]["pmactivity"].get("idactivity")
        if got != cid:
            raise ValueError(f"subprocesso '{s['name']}': o export informado para '{cid}' é do processo '{got}'")
        out[cid] = doc
    return out


def _drop_inherited(P: dict) -> None:
    """Esvazia as listas de INHERITED que vieram preenchidas do modelo e que nenhum registro do processo cita."""
    lists = {k for ks in INHERITED.values() for k in ks}
    cited = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in INHERITED and v not in (None, ""):
                    cited.add(k)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk({k: v for k, v in P.items() if k not in lists})
    for ref, keys in INHERITED.items():
        for k in keys:
            if ref not in cited and P.get(k):
                P[k] = {x: [] for x in P[k]} if k == "exportWebservice" else []


def _fixed(p: dict, v, what: str) -> str:
    """Valor fixo de um parâmetro, no tipo dele, como o SE grava (texto)."""
    t = p.get("type")
    ok = (t == "STRING" and isinstance(v, (str, int, float)) and not isinstance(v, bool)
          or t == "NUMERIC" and isinstance(v, int) and not isinstance(v, bool)
          or t == "DECIMAL" and isinstance(v, (int, float)) and not isinstance(v, bool)
          or t == "BOOLEAN" and isinstance(v, bool)
          or t == "DATE" and isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v))
    if not ok:
        raise ValueError(f"{what}: {v!r} não é {t} (STRING: texto, NUMERIC: inteiro, DECIMAL: número, BOOLEAN: true/false, "
                         "DATE: 'AAAA-MM-DD')")
    return ("true" if v else "false") if t == "BOOLEAN" else str(v)


def _style(n, kind, pos, label_w):
    fill, border, size = STYLE[kind]
    n.update(nmcolor=fill, nmbordercolor=border, nrbordersize=size, nrfontsize="12", fgposlabel=pos,
             nmsizelabel=str(label_w))


class _Build:
    """Processo em construção a partir do modelo e do plano das etapas. As fases rodam na ordem de build_process;
    os códigos temporários (nid) saem na ordem em que as fases os pedem."""

    def __init__(self, template: dict, form_doc: dict, form: dict, plan: process_spec.Plan, kids: dict,
                 sources: dict | None = None):
        self.form_doc, self.form, self.names, self.plan = form_doc, form, plan.names, plan.steps
        self.notify_of, self.sec, self.instances, self.mail = plan.notify, plan.security, plan.instances, plan.mail
        self.escalate_of = plan.escalate
        self.steps = [s for s, _ in plan.steps]
        self.kids, self.sub_procs = kids, {}  # filhos: identificador -> export; cdproc -> (pmprocess, pmactrevision)
        T = self.T = procx.main_process(template)
        self.P = copy.deepcopy(T)
        structs = self.structs = {**T["itemList"], **T["eventList"], **T["elmStructList"]}
        with_form = {a["cdstruct"] for a in T["structActionFormList"]}
        act_tpl = self.act_tpl = _first((v for v in T["itemList"].values()
                                         if v["fgtype"] == ACT and v.get("fgexecutortype") == EXEC_STARTER
                                         and v["cdstruct"] in with_form and v.get("fgautoexecution") in (None, "0", "2")),
                                        "atividade executada pelo iniciador, com formulário e sem execução automática")
        self.start_tpl = _first((v for v in structs.values() if v["fgtype"] == START), "evento de início")
        self.gw_tpl = next((v for v in structs.values() if v["fgtype"] == XOR), None)
        if self.gw_tpl is None and any("decision" in s for s in self.steps):
            raise TemplateError("o processo-modelo não tem gateway exclusivo (losango) para as decisões")
        status = {k: v.get("nmrevisionstatus") or "" for k, v in T.get("revisionstatusList", {}).items()}
        ends = [v for v in structs.values() if v["fgtype"] == END]
        used_ends = {a["to"] for _, outs in self.plan for a in outs if a["to"] in _END_STATUS}
        self.end_tpls = {k: _first((v for v in ends if re.search(_END_STATUS[k], status.get(str(v.get("cdrevisionstatus")), ""), re.I)),
                                   f"evento de fim com situação '{k[1:]}'") for k in used_ends}
        self.acl_tpl = [x for x in T["pmstructnotifylistList"] if x["cdstruct"] == act_tpl["cdstruct"]]
        self.ctrl_tpl = [x for x in T["pmnotifyassocctrlList"] if x["cdstruct"] == act_tpl["cdstruct"]]
        self.exec_lists = {x["cdaccesslist"] for x in self.ctrl_tpl if x["cdaccessrolefield"] == ON_START}  # lista "Executor"
        if not self.exec_lists and any(ev for ev, _ in self.notify_of.values()):
            raise TemplateError("a atividade-modelo não tem a lista de notificação do executor (evento Início)")
        self.msg_tpl = next((v for v in structs.values() if v["fgtype"] == MSG), None)
        if self.msg_tpl is None and any("message" in s for s in self.steps):
            raise TemplateError("o processo-modelo não tem evento de mensagem (e-mail) para servir de modelo")
        self.action_tpl = _first((a for a in T["structActionList"] if a["cdstruct"] == act_tpl["cdstruct"]), "ação na atividade-modelo")
        self.actform_tpl = _first((a for a in T["structActionFormList"] if a["cdstruct"] == act_tpl["cdstruct"]), "formulário na ação")
        self.flow_tpl = _first(T["sequenceFlowList"].values(), "fluxo")
        self.formassoc_tpl = _first((v[0] for v in T["formAssocList"].values() if v), "formulário associado")
        self.procform_tpl = _first(T["processFormList"].values(), "formulário do processo")
        self.formula_tpl = next(iter(T.get("formulaList", {}).values()), None) or {
            "dtinsert": None, "dtupdate": None, "txbignumbercompiled": None, "nmuserupd": None,
            "cdformulatemp": None, "cdoperationtemp": None}
        self.team_tpl = next(iter(T.get("teamList", {}).values()), None)
        self.act_rec_tpl = T["activityList"][act_tpl["cdactivity"]]
        self.lane_tpl = T["laneList"][act_tpl["cdlane"]]
        self.lx, self.ly = map(float, self.lane_tpl["nmpositionxpdl"].split(","))
        self.link_tpl = {t: next((v for v in structs.values() if v["fgtype"] == t), None) for t in (LINK_SEND, LINK_RECV)}
        self.seq = iter(range(900001, 999999))
        self.formulas, self.cond = {}, Condition(form_doc)  # fórmulas do processo (decisões e executores) e seus marcadores
        self.sys_of = {s["name"]: self.system(s, sources or {}) for s in self.steps if "system" in s}
        self.ws = {k: {} for k in WS_KEYS}  # exportWebservice das atividades de sistema

    def system(self, s: dict, sources: dict) -> dict:
        """Confere a integração da atividade de sistema contra o esquema da fonte (datasource.rest_source) e o
        formulário: parâmetro existe, é de primeiro nível e combina com o campo; valor fixo nunca é segredo."""
        sy, where = s["system"], f"atividade de sistema '{s['name']}'"
        src = sources.get(sy["source"])
        if not isinstance(src, dict) or not isinstance(src.get("parameters"), list):
            raise ValueError(f"{where}: falta o esquema da fonte REST '{sy['source']}' (sources={{'{sy['source']}': "
                             f"datasource.rest_source(sessão, '{sy['source']}')}}); a fonte precisa existir no SE")
        nested = lambda p: bool(p.get("attributes")) or p.get("type") in ("OBJECT", "ARRAY")
        shown = {i["column"] for i in self.cond.items}  # a tabela pode ter colunas que o formulário não mostra
        cols = {c: a for c, a in self.cond.attrs.items() if c in shown and a.get("fgtypeattribute") in COLUMN_KIND}
        rows = []
        for way, given, kinds in (("envio", sy.get("send") or {}, SEND_PARAMS), ("retorno", sy.get("receive") or {}, ("RESPONSE_BODY",))):
            pool = {p["name"]: p for p in src["parameters"] if p.get("paramType") in kinds}
            ok = sorted(f"{n} ({p['type']})" for n, p in pool.items() if not nested(p))
            for name, v in given.items():
                p = pool.get(name)
                if p is None or nested(p):
                    raise ValueError(f"{where}: parâmetro de {way} '{name}' " + ("é objeto ou lista (aninhado: ainda não "
                                     "suportado)" if p else f"não existe na fonte '{sy['source']}'") + f"; valem: {ok}")
                if way == "envio" and isinstance(v, dict):
                    if set(v) != {"value"}:
                        raise ValueError(f"{where}: '{name}': o nome de um campo ou {{'value': <valor fixo>}}")
                    if SECRET.search(name):
                        raise ValueError(f"{where}: '{name}' é segredo (senha, token...): não vai fixo no processo; "
                                         "configure na fonte (credencial do SE)")
                    rows.append((way, p, None, _fixed(p, v["value"], f"{where}: valor fixo de '{name}'")))
                    continue
                try:
                    col = self.cond.col(v) if isinstance(v, str) else None
                except ValueError:
                    col = None
                if col not in cols:
                    raise ValueError(f"{where}: '{name}' recebe um campo do formulário; {v!r} não é um; colunas: {sorted(cols)}")
                have, want = COLUMN_KIND[cols[col]["fgtypeattribute"]], PARAM_KIND.get(p["type"], p["type"])
                if have != want and (want if way == "envio" else have) != "texto":
                    raise ValueError(f"{where}: '{name}' ({p['type']}) e o campo '{col}' ({have}) não combinam; " +
                                     (f"no envio, use um campo de {want} (ou um parâmetro STRING)" if way == "envio"
                                      else f"no retorno, use um campo de texto ou de {want}"))
                rows.append((way, p, cols[col], None))
        return {"source": src, "rows": rows}

    def webservice(self, cdws: str, spec: dict) -> None:
        """exportWebservice da atividade: a fonte e o método pelo oid do ambiente (sem endereço nem credencial), e uma
        linha por parâmetro (envio: campo ou valor fixo; retorno: grava no campo)."""
        W, src, F = self.ws, spec["source"], self.form_doc["form"]
        ent, mo = F["oidentity"], src.get("method_oid")
        W["webserviceConfig"][cdws] = {"cdws": cdws, "oidrestdatasource": src["oid"], "oidwsmethod": None,
                                       "oidwsdatasource": None, "oidrestmethod": mo, "fgtype": "2"}
        W["restDataSource"][src["oid"]] = {**dict.fromkeys(REST_SOURCE), "oid": src["oid"], "iddatasource": src["identifier"],
                                           "nmdatasource": src.get("name"), "fgenabled": "1", "fgtemplate": "2"}
        if mo:
            W["restMethod"][mo] = {"nrversion": None, "oiddatasource": src["oid"], "txrequestbodyexample": None, "oid": mo,
                                   "txresponsebodyexample": None, "fgmethodtype": {"GET": "0", "POST": "1"}.get(src.get("method"))}
        W["entity"].setdefault(ent, copy.deepcopy(F["entityList"][ent]))
        order = {"envio": 0, "retorno": 0}
        for way, p, col, value in spec["rows"]:
            cd, order[way] = self.nid(), order[way] + 1
            send = way == "envio"
            W["requestParamConfig" if send else "responseParamConfig"][cd] = {
                "cdtemplate": None, "nmvalue": value, "fgfilename": None, "fgtype": "1" if send else "2", "nrorder": None,
                "oidentityreference": None, "oidentitymain": None, "oidreferencegrid": None, "cdws": cdws,
                "oidentitygrid": None, "fglistvalueshow": None, "oidattribute": col and col["oidattrmodel"],
                "oidreference": None, "fgtypeto": "1" if send else "3", "nrfield01": None,
                "fgtypefrom": ("3" if col else "2") if send else "1", "fgwffieldvalue": None, "oidrestattribute": p["oid"],
                "oidstructform": None, "vlvalue": None, "dtvalue": None, "nmfield03": cd, "nmfield01": p["name"],
                "nrfield03": str(order[way]), "nmfield02": "1", "nrfield02": "1", "cdattribute": None,
                "cdwsconnectobject": cd, "dsobjectpath": p["name"], "oidentity": ent if col else None, "cdindex": None,
                "oidattributews": None}
            W["requestParamConfigByPath" if send else "responseParamConfigByPath"].setdefault(cdws, {})[p["name"]] = int(cd)
            if col:
                W["attribute"].setdefault(col["oidattrmodel"], {"oid": col["oidattrmodel"], "idname": col["idname"],
                                                                "oidentity": ent, "nmlabel": col.get("nmlabel"),
                                                                "fgtypeattribute": col["fgtypeattribute"]})

    def nid(self) -> str:
        return str(next(self.seq))

    def node_from(self, tpl, **kw):
        n = copy.deepcopy(tpl)
        n.update(cdstruct=self.nid(), **kw)
        return n

    def formula(self, text: str, code: str) -> str:
        cd = self.nid()
        self.formulas[cd] = {**copy.deepcopy(self.formula_tpl), "cdformula": cd, "cdproc": self.T.get("cdproc"),
                             "cdprod": "39", "txformula": text, "txcompiled": code}
        return cd

    def add_team(self, t: dict) -> dict:
        """Equipe no teamList com código temporário (o import liga ao cdteam real pelo idteam)."""
        key = ("team", t["team"])
        if key not in self.teams:
            if self.team_tpl is None:
                raise TemplateError("o processo-modelo não tem equipe para servir de modelo")
            self.teams[key] = process_spec.new_team(self.team_tpl, self.nid(), t)
        return self.teams[key]

    def add_lanes(self):
        """Raias: uma por executor, na ordem em que aparecem; executor vindo de campo ganha raia própria. Equipe entra
        como ("team", id): id "iniciador", "gestor" ou "cancelamento" não colide com as raias especiais."""
        self.teams, self.lanes, self.lane_of, self.exec_of, self.lane_exec = \
            teams, lanes, lane_of, exec_of, lane_exec = {}, {}, {}, {}, {}
        for s, _ in self.plan:
            if "decision" in s or "message" in s or "subprocess" in s or "system" in s:
                continue
            ex, lane_key = s.get("executor") or "iniciador", None
            who, field = process_spec.executor(ex, f"etapa '{s['name']}'")
            if field:  # quem executa vem do formulário; a reserva é o executor gravado
                self.cond.col(field)
                lane_key, lane_name = f"campo:{field}", ex.get("name") or "Responsável"
            key = who if who in ("iniciador", "gestor") else ("team", self.add_team(who)["idteam"])
            if lane_key is None:
                lane_key = key
                lane_name = {"iniciador": "Iniciador", "gestor": "Gestor do iniciador"}.get(key) or teams[key]["nmteam"]
            if lane_key not in lanes:
                lanes[lane_key] = {**copy.deepcopy(self.lane_tpl), "cdlane": self.nid(), "nmlane": lane_name}
            lane_of[s["name"]], exec_of[s["name"]] = lane_key, key
            lane_exec.setdefault(lane_key, key)
        # o gestor do modelo é de outro processo: sem pedido, a primeira equipe executora assume
        sec = self.sec
        self.manager = self.add_team(sec["manager"]) if "manager" in sec else next(iter(teams.values()), None)
        self.owner = self.add_team(sec["owner"]) if "owner" in sec else None

    def add_nodes(self):
        """Nós (a posição vem depois, no desenho)."""
        cond, node_from = self.cond, self.node_from
        start = self.start = node_from(self.start_tpl)
        _style(start, START, BELOW, 60)
        self.nodes, self.activities, self.gen, self.acts, self.gws, self.msgs, self.node_lane, self.rich = \
            nodes, activities, gen, acts, gws, msgs, node_lane, rich = {}, {}, {}, [], [], [], {}, {}
        self.subs = []
        prev_lane = self.lane_of[self.names[0]]
        for s, _ in self.plan:
            step = s["name"]
            if "decision" in s:  # decisão fica na raia da etapa anterior
                g = node_from(self.gw_tpl, idstruct=step, fgexecutortype=EXEC_STARTER, cdteam=None, cdrole=None)
                _style(g, XOR, ABOVE, 120)
                nodes[step], node_lane[step] = g, prev_lane
                gws.append(g)
                continue
            if "message" in s:  # e-mail de texto (sem modelo HTML, anexos ou alvo)
                m = s["message"]
                subject = cond.message_text(m["subject"])
                if len(subject) > 255:
                    raise ValueError(f"mensagem '{step}': assunto com até 255 caracteres (já com as variáveis)")
                oid = uuid.uuid4().hex if m.get("body") else None
                if oid:
                    rich[oid] = "".join(f"<p>{html.escape(cond.message_text(x), quote=False) or '<br>'}</p>"
                                        for x in m["body"].splitlines())
                e = node_from(self.msg_tpl, idstruct=step, fgexecutortype=EXEC_STARTER, cdteam=None, cdrole=None, cduser=None,
                              fgnotification="1", fgnotifytype="1", fgmessagetype="1", nmmessagesubject=subject,
                              oidmessage=oid, dsmessage=None, cdtemplatefile=None, cdnotification=None,
                              cdstructmessage=None, fginstanceattach="0", cdstructattach=None, fgdocfile="0",
                              cdstructdocfile=None, fgformattach="0", cdproctarget=None, ideventcode=None)
                _style(e, "link", BELOW, LABEL_W)
                nodes[step], node_lane[step] = e, prev_lane
                msgs.append(e)
                continue
            if "system" in s:  # chama a fonte REST; fica na raia da etapa anterior, com o botão de sistema
                a = node_from(self.act_tpl)
                cdact, cdgen, cdws = self.nid(), self.nid(), self.nid()
                a.update(nmactivity=step, cdactivity=cdact, idstruct=step, idactivity=step, fgexecutortype=EXEC_STARTER,
                         cdteam=None, cdformulaexecutor=None, cdrole=None, fgnotification="2", cdobjectassocgroup=None,
                         cdassoc=None, cdmapping=None, qthours="0", txactivity=None, fgfillcolor="1",
                         fgsystemactivity="1", activitytype="2", fgapplicationtype="2", cdwsconfig=cdws,
                         fgsynchronizedact="1", fgdynamicexecutor=None, fgvalueattribexec=None, fgshowonlyform=None,
                         fgexceptionaction="1", cdexceptionflow=None)  # 1: sem caminho de erro (o fluxo de erro troca)
                _style(a, "system", CENTER, AW)
                self.webservice(cdws, self.sys_of[step])
                activities[cdact] = {**copy.deepcopy(self.act_rec_tpl), "cdactivity": cdact, "idactivity": step,
                                     "nmactivity": step, "cdgenactivity": cdgen, "qthours": "0", "txactivity": None}
                gen[cdgen] = {**copy.deepcopy(self.T["gnActivityList"][self.act_rec_tpl["cdgenactivity"]]),
                              "cdgenactivity": cdgen, "qtminutesplan": None, "dsactivity": None}
                nodes[step], node_lane[step] = a, prev_lane
                acts.append(a)  # tem lista do executor e um botão, como uma etapa
                continue
            if "subprocess" in s:  # inicia o processo filho; fica na raia da etapa anterior, sem botões nem executor
                C = procx.main_process(self.kids[s["subprocess"]])
                cd = C["processData"]["pmactivity"]
                ccd, cgen = str(cd["cdactivity"]), str(cd.get("cdgenactivity"))
                flag = lambda k: "1" if s.get(k, True) else "0"
                g = node_from(self.act_tpl)
                g.update(nmactivity=cd["nmactivity"], cdactivity=ccd, idstruct=cd["idactivity"], idactivity=cd["idactivity"],
                         fgexecutortype=EXEC_STARTER, cdteam=None, cdformulaexecutor=None, cdrole=None,
                         cdobjectassocgroup=None, cdassoc=None, cdmapping=None, qthours="0", txactivity=cd.get("txactivity"),
                         fgfillcolor="1", activitytype="1", fgprocsync=flag("wait"), fgsystemactivity="0",
                         idshape="SHAPE_BOX", nrshape="1", fgparentprostarter=flag("copy_starter"),
                         fgformrecordparenttochild=flag("share_form"), fgattparenttochild="0", fgattchildtoparent="0",
                         fgprioritytochild="0", fgprioritytoparent="0", fgformgridparenttochild="0",
                         fgslatriggertoparent="0", **dict.fromkeys(SUB_EMPTY))
                _style(g, "sub", CENTER, AW)
                activities[ccd] = copy.deepcopy(cd)  # o registro do filho, como no export do SE
                if cgen in C["gnActivityList"]:
                    gen[cgen] = copy.deepcopy(C["gnActivityList"][cgen])
                self.sub_procs[ccd] = copy.deepcopy((C["processData"]["pmprocess"], C["processData"]["pmactrevision"]))
                nodes[step], node_lane[step] = g, prev_lane
                self.subs.append(g)
                continue
            prev_lane, who = self.lane_of[step], self.exec_of[step]
            team, minutes, desc = self.teams.get(who), _minutes(s), s.get("description")
            if desc is not None and not isinstance(desc, str):
                raise ValueError(f"etapa '{step}': description deve ser texto")
            events, alert = self.notify_of[step]
            a = node_from(self.act_tpl)
            cdact, cdgen = self.nid(), self.nid()
            a.update(nmactivity=step, cdactivity=cdact, idstruct=step, idactivity=step,
                     fgexecutortype=EXEC_TEAM if team else EXEC_MANAGER if who == "gestor" else EXEC_STARTER,
                     cdteam=team["cdteam"] if team else None, cdformulaexecutor=None, cdrole=None,
                     fgnotification="1" if events else "2", cdobjectassocgroup=None, cdassoc=None, cdmapping=None,
                     qthours=minutes, txactivity=desc, fgfillcolor="1", **alert)
            _style(a, ACT, CENTER, AW)
            ex = s.get("executor")
            if isinstance(ex, dict) and ex.get("field"):
                a["cdformulaexecutor"] = self.formula(*cond.executor_formula(ex["field"]))
                a["fgdynamicexecutor"] = "3"  # executor definido pela fórmula (sem isso o SE ignora a fórmula)
                a["fgvalueattribexec"] = "1"
            # prazo e descrição ficam na atividade e no registro genérico, como nos processos reais
            activities[cdact] = {**copy.deepcopy(self.act_rec_tpl), "cdactivity": cdact, "idactivity": step,
                                 "nmactivity": step, "cdgenactivity": cdgen, "qthours": minutes, "txactivity": desc}
            gen[cdgen] = {**copy.deepcopy(self.T["gnActivityList"][self.act_rec_tpl["cdgenactivity"]]), "cdgenactivity": cdgen,
                          "qtminutesplan": None if minutes == "0" else minutes, "dsactivity": desc}
            nodes[step], node_lane[step] = a, prev_lane
            acts.append(a)

    def add_edges(self):
        """Ligações: retornos (destino anterior) e cancelamentos vão por par de links, como nos processos reais."""
        index = self.index = {n: i for i, n in enumerate(self.names)}
        edges = self.edges = []  # (origem, nº da saída, destino, ação ou ramo)
        for s, outs in self.plan:
            for i, o in enumerate(outs):
                edges.append((s["name"], i, o["to"], o))
        # a mensagem fica na raia de quem a dispara (a primeira origem); a que leva ao cancelamento fica na raia
        # Cancelamento e recebe os botões por links, como o próprio cancelamento
        to_cancel = self.to_cancel = {src for src, _, dst, _ in edges if dst == CANCELED and "message" in self.steps[index[src]]}
        node_lane = self.node_lane
        for e in self.msgs:
            src = next((src for src, _, dst, _ in edges if dst == e["idstruct"]), None)
            if e["idstruct"] in to_cancel or src:
                node_lane[e["idstruct"]] = "cancelamento" if e["idstruct"] in to_cancel else node_lane[src]
        self.use_links = all(self.link_tpl.values())
        if any(dst == CANCELED for _, _, dst, _ in edges):
            self.lanes["cancelamento"] = {**copy.deepcopy(self.lane_tpl), "cdlane": self.nid(), "nmlane": "Cancelamento"}
            self.lane_exec["cancelamento"] = "iniciador"
        ends = self.ends = {}
        for k in sorted(self.end_tpls):
            src = next(src for src, _, dst, _ in edges if dst == k)
            ends[k] = self.node_from(self.end_tpls[k], fgexecutortype=EXEC_STARTER, cdteam=None, cdrole=None)  # sem equipe do modelo
            _style(ends[k], END, BELOW, LABEL_W)
            node_lane[k] = "cancelamento" if k == CANCELED else node_lane[src]
            self.nodes[k] = ends[k]

    def jump(self, src, dst) -> bool:
        return (dst in self.to_cancel or (dst == CANCELED and src not in self.to_cancel)
                or (dst in self.index and self.index[dst] <= self.index[src]))

    def put(self, name, r):
        while (self.node_lane[name], r) in self.used:
            r += 1
        self.used.add((self.node_lane[name], r))
        self.row[name] = r

    def put_rows(self):
        """Linhas: desce dentro da raia; ao mudar de raia, segue na mesma linha."""
        row = self.row = {}
        self.used = set()
        node_lane, names, put = self.node_lane, self.names, self.put
        put(names[0], 0)
        for item in [*names[1:], *[k for k in self.ends if k != CANCELED]]:
            if item in self.to_cancel:
                continue
            preds = [src for src, _, dst, _ in self.edges if dst == item and src in row and not self.jump(src, dst)]
            put(item, max((row[p] + (node_lane[p] == node_lane[item]) for p in preds), default=max(row.values()) + 1))
        if CANCELED in self.ends:
            row["@receber"] = 0
            for m in sorted(self.to_cancel, key=self.index.get):
                put(m, 1)
            put(CANCELED, 1)

    def center(self, item):
        k = self.node_lane[item]
        return self.lane_x[k] + self.lane_w[k] / 2, self.TOP + self.row[item] * ROW_H + AH / 2

    def box(self, n, cx, cy, w, h, lane_key):
        n.update(cdlane=self.lanes[lane_key]["cdlane"], nmpositionxpdl=f"{cx - w / 2},{cy - h / 2}", nmsize=f"{int(w)},{int(h)}")

    def solid(self, n, label=None, pos=BELOW, width=LABEL_W):
        x0, y0, x1, y1 = _box(n)
        self.rects.append((x0, y0, x1, y1, n["cdstruct"]))
        if label:
            self.rects.append((*_text_box(label, (x0 + x1) / 2, (y0 + y1) / 2, pos, width), n["cdstruct"] + "#"))

    def place(self):
        """Raias lado a lado e os nós nas linhas; o início à esquerda da primeira etapa."""
        self.order_lanes = list(self.lanes)
        lane_w = self.lane_w = {k: CANCEL_W if k == "cancelamento" else LANE_W for k in self.order_lanes}
        lane_x, x = {}, self.lx
        self.lane_x = lane_x
        for k in self.order_lanes:
            lane_x[k], x = x, x + lane_w[k]
        self.TOP = self.ly + 45 + 110  # título da raia + espaço para o link acima da primeira linha
        self.rects, self.segs = [], []  # o que já está desenhado: caixas (x0, y0, x1, y1, dono) e trechos de fluxo
        for item, n in self.nodes.items():
            cx, cy = self.center(item)
            w, h = (AW, AH) if n["fgtype"] == ACT else (EV, EV)
            self.box(n, cx, cy, w, h, self.node_lane[item])
            self.solid(n, None if n["fgtype"] == ACT else n.get("idstruct"), ABOVE if n["fgtype"] == XOR else BELOW,
                       120 if n["fgtype"] == XOR else LABEL_W)
        self.fx, self.fy = fx, fy = self.center(self.names[0])
        self.box(self.start, fx - AW / 2 - 50, fy, EV, EV, self.node_lane[self.names[0]])  # início à esquerda da primeira etapa
        self.solid(self.start, self.start.get("idstruct"), BELOW, 60)
        self.msg_cds = {e["cdstruct"] for e in self.msgs}

    def link(self, a, b, pts, **extra):
        f = {**copy.deepcopy(self.flow_tpl), "cdflow": self.nid(), "cdstructfrom": a["cdstruct"], "cdstructto": b["cdstruct"],
             "cdflowtemp": None, "cdgatewaystruct": None, "cdgatewayflowout": None, "cdformula": None,
             "fgdefaultflow": None, "idflow": None, "nmflow": None, "fghidden": "2", "fglabelhide": "1", "fgboundaryevent": None,
             "nmpositionlabel": None, "nmstylexpdl": "2",  # 2: linha pelos pontos gravados, como na maioria dos reais
             "nmpositionxpdl": ";".join(f"{px:.0f},{py:.0f}" for px, py in pts), **extra}
        self.flows[f["cdflow"]] = f
        if f["fghidden"] != "1":
            self.segs.extend(zip(pts, pts[1:]))
        return f

    def flow_label(self, f, text, pts):
        """Rótulo junto ao início do fluxo, do lado livre (nmpositionlabel = canto superior esquerdo do texto)."""
        text = text[:50]
        r = label_at(text, pts, self.rects, self.segs)
        self.rects.append((*r, f["cdflow"] + "#"))
        f.update(fglabelhide="2", nmflow=text, idflow=text, nmpositionlabel=f"{r[0]:.0f},{r[1]:.0f}")

    def link_node(self, kind, label, lane_key, cx, cy, pos, canceled):
        team = self.teams.get(self.lane_exec[lane_key])
        n = self.node_from(self.link_tpl[kind], idstruct=label[:50], fgexecutortype=EXEC_TEAM if team else EXEC_STARTER,
                           cdteam=team["cdteam"] if team else None, cdrole=None)
        _style(n, "cancel" if canceled else "link", pos, LABEL_W)
        self.box(n, cx, cy, EV, EV, lane_key)
        self.solid(n, label[:50], pos)
        self.links.append(n)
        return n

    def receiver(self, dst):
        """Link de recebimento: um por destino (junto à etapa de retorno; na raia Cancelamento, para cancelar)."""
        if dst not in self.receivers:
            if dst == CANCELED:
                cx, cy = self.center(CANCELED)
                r = self.link_node(LINK_RECV, "Cancelar (receber)", "cancelamento", cx, self.TOP + AH / 2, ABOVE, True)
                self.link(r, self.nodes[CANCELED], [(cx, self.TOP + AH / 2 + EV / 2), (cx, cy - EV / 2)])
            else:
                label = f"Receber {dst}"
                cx, cy, conn, pos = link_spot(self.nodes[dst], label, True, self.rects, self.segs)
                r = self.link_node(LINK_RECV, label, self.node_lane[dst], cx, cy, pos, dst in self.to_cancel)
                self.link(r, self.nodes[dst], conn)
            self.receivers[dst] = r
        return self.receivers[dst]

    def extra_of(self, src, i, o):
        """Campos do fluxo de saída de uma decisão (fórmula do ramo, caminho padrão e ordem dos ramos) ou do caminho de
        erro da atividade de sistema (evento de borda)."""
        if o.get("error"):
            return {"fgboundaryevent": "1", "fgflowtype": "3"}
        if "decision" not in self.steps[self.index[src]]:
            return {}
        ex = {"nrorder": str(i + 1), "fgexecutegateway": "0"}
        if "when" not in o:
            return {**ex, "fgdefaultflow": "1"}
        return {**ex, "cdformula": self.formula(*self.cond.formula(o["when"])), "fgdefaultflow": "0"}

    def caption(self, src, o):
        """Rótulo do fluxo: ramo da decisão sempre; ação só quando a etapa tem mais de um botão."""
        if "decision" in self.steps[self.index[src]]:
            return o.get("name") or ("Padrão" if "when" not in o else o["to"])
        if "system" in self.steps[self.index[src]]:
            return "Erro" if o.get("error") else None
        return o["name"] if len(self.plan[self.index[src]][1]) > 1 else None

    def route(self):
        """Fluxos diretos primeiro (os mais curtos antes); o que não passa limpo vira par de links."""
        self.flows, self.links, self.receivers, self.out_flow = {}, [], {}, {}  # out_flow: (etapa, nº da saída) -> fluxo
        nodes, node_lane, row, index, fx, fy = self.nodes, self.node_lane, self.row, self.index, self.fx, self.fy
        self.link(self.start, nodes[self.names[0]], [(fx - AW / 2 - 30, fy), (fx - AW / 2, fy)])
        lane_idx = {k: i for i, k in enumerate(self.order_lanes)}
        direct = [e for e in self.edges if not (self.use_links and self.jump(e[0], e[2]))]
        direct.sort(key=lambda e: abs(row[e[2]] - row[e[0]]) + abs(lane_idx[node_lane[e[2]]] - lane_idx[node_lane[e[0]]]))
        via_links = [e for e in self.edges if e not in direct]
        for e in direct:
            src, i, dst, o = e
            a, b = nodes[src], nodes[dst]
            own = {a["cdstruct"], b["cdstruct"]}
            pts = min(paths(_box(a), _box(b), AW / 2), key=lambda c: c[0] + cost(c[1], own, self.rects, self.segs, self.msg_cds))[1]
            if self.use_links and cost(pts, own, self.rects, self.segs, self.msg_cds) >= 1000:
                via_links.append(e)
                continue
            f = self.out_flow[(src, i)] = self.link(a, b, pts, **self.extra_of(src, i, o))
            if self.caption(src, o):
                self.flow_label(f, self.caption(src, o), pts)
        via_links.sort(key=lambda e: (index[e[0]], e[1]))
        for src, i, dst, o in via_links:
            r = self.receiver(dst)
            st = self.steps[index[src]]  # sem botão (decisão ou mensagem), o link diz para onde; o ramo vai no fluxo
            label = o["name"] if not any(k in st for k in ("decision", "message", "subprocess", "system")) else \
                "Erro" if o.get("error") else "Cancelar" if dst == CANCELED else f"Para {dst}"
            sx, sy, conn, pos = link_spot(nodes[src], label, False, self.rects, self.segs)
            snd = self.link_node(LINK_SEND, label, node_lane[src], sx, sy, pos, dst == CANCELED or dst in self.to_cancel)
            rx, ry, _, _ = _box(r)
            self.link(snd, r, [(sx, sy), (rx + EV / 2, ry + EV / 2)], fghidden="1")  # ligação invisível
            f = self.out_flow[(src, i)] = self.link(nodes[src], snd, conn, **self.extra_of(src, i, o))
            if "decision" in st:
                self.flow_label(f, self.caption(src, o), conn)
        total_h = max(r[3] for r in self.rects) - self.ly + 40
        for k, lane in self.lanes.items():
            lane.update(nmpositionxpdl=f"{self.lane_x[k]},{self.ly}", nmsize=f"{int(self.lane_w[k])},{int(total_h)}",
                        idsizetitle=f"{int(self.lane_w[k])},45")  # título da raia na largura dela
        for (src, i), f in self.out_flow.items():  # o fluxo que sai da atividade de sistema pelo erro
            if f.get("fgboundaryevent") == "1":
                nodes[src].update(fgexceptionaction="3", cdexceptionflow=f["cdflow"])
        order = self.order = [self.start, *[nodes[s["name"]] for s, _ in self.plan]]
        for i, n in enumerate(order):  # o motor exige início = 0 e primeira atividade = 1
            n.update(nrorder=str(i), nrstruct=str(i + 1))

    def buttons(self):
        """Botões das etapas (ação -> fluxo de saída) com o formulário em cada um."""
        T, form = self.T, self.form
        self.actions, self.actforms, self.formassoc, self.action_formulas = \
            actions, actforms, formassoc, action_formulas = [], [], {}, {}
        optional = self.optional = optional_formula(self.form_doc)
        for s, outs in self.plan:
            a = self.nodes[s["name"]]
            if "decision" in s or "message" in s or "subprocess" in s:
                continue
            if "system" in s:  # um botão só, sem formulário (o erro sai pelo fluxo de exceção)
                actions.append({**copy.deepcopy(self.action_tpl), "cdstruct": a["cdstruct"], "nrorder": "1",
                                "cdtargetflow": self.out_flow[(s["name"], 0)]["cdflow"], "cdaction": "1",
                                "nmaction": process_spec.SYSTEM_ACTION, "fgroutetype": "2", "fgrequiredcause": "3"})
                continue
            for n, act in enumerate(outs, 1):
                f = self.out_flow[(s["name"], n - 1)]
                actions.append({**copy.deepcopy(self.action_tpl), "cdstruct": a["cdstruct"], "cdtargetflow": f["cdflow"],
                                "cdaction": str(n), "nrorder": str(n), "nmaction": act["name"]})
                action_rule = None
                if act.get("skip_required"):
                    action_rule = self.nid()
                    action_formulas[action_rule] = {**copy.deepcopy(self.formula_tpl), "cdformula": action_rule,
                                                    "cdproc": T.get("cdproc"), "cdprod": "39", "txformula": optional[0],
                                                    "txcompiled": optional[1]}
                actforms.append({**copy.deepcopy(self.actform_tpl), "cdstruct": a["cdstruct"], "cdaction": str(n),
                                 "cdstructactionform": self.nid(), "cdformula": action_rule, "fgrequirefields": "2",
                                 "idform": form["idform"], "oidform": form["oidform"],
                                 "oidrevisionform": form["revisionformoid"], "entid": form["entid"]})
            formassoc[a["cdstruct"]] = [{**copy.deepcopy(self.formassoc_tpl), **form}]
        for i, n in enumerate([*self.links, *self.ends.values()], len(self.order)):
            n.update(nrorder=str(i), nrstruct=str(i + 1))

    def notify_lists(self):
        """Listas de acesso do executor: o SE cria duas por atividade e não habilita a próxima sem elas; a que tem o
        evento Início é a lista de notificação do executor e ganha um registro por evento pedido em notify.
        Mensagens: um registro por destinatário."""
        acl = self.acl = [{**copy.deepcopy(x), "cdstruct": a["cdstruct"]} for a in self.acts for x in self.acl_tpl]
        ctrl = self.ctrl = []
        for a in self.acts:
            events, done = self.notify_of[a["idstruct"]][0], set()
            for x in self.ctrl_tpl:
                if events and x["cdaccesslist"] in self.exec_lists:
                    if x["cdaccesslist"] not in done:
                        done.add(x["cdaccesslist"])
                        ctrl += [{**x, "cdstruct": a["cdstruct"], "cdaccessrolefield": e} for e in events]
                else:
                    ctrl.append({**copy.deepcopy(x), "cdstruct": a["cdstruct"]})
        oid_attrs, oid_ents = self.oid_attrs, self.oid_ents = {}, {}
        row_tpl = {**dict.fromkeys(self.acl_tpl[0] if self.acl_tpl else ()), "fgpermission": "1",
                   "cdproc": self.T.get("cdproc"), "cdrevision": self.T.get("cdrevision")}
        cond = self.cond
        for s in self.steps:
            if "message" not in s:
                continue
            e = self.nodes[s["name"]]
            for i, who in enumerate(s["message"]["to"], 1):
                row = {**row_tpl, "cdstruct": e["cdstruct"], "cdaccesslist": str(i), "nrsequence": str(i)}
                if who == "iniciador":
                    row["fgaccesstype"] = TO_STARTER
                elif isinstance(who, dict) and set(who) <= {"team", "name"} and isinstance(who.get("team"), str) and who["team"]:
                    row.update(fgaccesstype=TO_TEAM, cdteam=self.add_team(who)["cdteam"])
                elif isinstance(who, dict) and set(who) == {"step"} and isinstance(who["step"], str) and who["step"] in self.notify_of:
                    row.update(fgaccesstype=TO_STEP, cdbasestruct=self.nodes[who["step"]]["cdstruct"])
                elif isinstance(who, dict) and set(who) == {"field"} and isinstance(who["field"], str):
                    col = cond.col(who["field"])  # o campo guarda a matrícula, como no executor por campo
                    at, ent = cond.attrs[col]["oidattrmodel"], self.form_doc["form"]["oidentity"]
                    row.update(fgaccesstype=TO_FIELD, oidattributemodel=at, oidentitymodel=ent)
                    oid_attrs[at], oid_ents[ent] = {"idname": col, "oid": at}, {"idname": cond.table, "oid": ent}
                else:
                    raise ValueError(f"mensagem '{s['name']}': destinatário {who!r} inválido; use 'iniciador', "
                                     "{'team': '<equipe>'}, {'field': '<campo com a matrícula>'} ou {'step': '<etapa>'}")
                acl.append(row)
                ctrl.append({"cdaccesslist": str(i), "cdaccessrolefield": ON_MESSAGE, "cdstruct": e["cdstruct"]})

    def add_user(self, matricula: str) -> dict:
        """Usuário no userList com código temporário (o import liga ao cduser real pela matrícula)."""
        if matricula not in self.users:
            self.users[matricula] = process_spec.new_user(self.nid(), matricula)
        return self.users[matricula]

    def add_deadlines(self):
        """Escalonamento por prazo das etapas (escalate): deadlineList, structDeadlineList e deadlineNotifyList."""
        self.deadlines, self.users = ({}, [], {}), {}
        for a in self.acts:
            lists, rows, notify = process_spec.deadlines(a["cdstruct"], self.escalate_of[a["idstruct"]], self.nid,
                                                         self.add_team, self.add_user)
            self.deadlines[0].update(lists)
            self.deadlines[1].extend(rows)
            self.deadlines[2].update(notify)

    def emails(self) -> bool:
        """Há aviso por e-mail: etapa de mensagem, notify da etapa, escalate com notify ou process_mail."""
        return bool(self.msgs or any(ev for ev, _ in self.notify_of.values()) or any(self.mail.values())
                    or any(e["notify"] for es in self.escalate_of.values() for e in es))

    def assemble(self):
        """Troca no processo copiado do modelo as listas pelo que foi gerado."""
        T, P = self.T, self.P
        self.process_gen = process_gen = T["processData"]["pmactivity"].get("cdgenactivity")
        P.update(
            laneList={lane["cdlane"]: lane for lane in self.lanes.values()},
            itemList={s["cdstruct"]: s for s in [*self.acts, *self.subs, *self.gws]},
            eventList={n["cdstruct"]: n for n in [self.start, *self.msgs]},
            elmStructList={n["cdstruct"]: n for n in [*self.links, *self.ends.values()]},
            sequenceFlowList=self.flows, structActionList=self.actions, structActionFormList=self.actforms,
            formAssocList=self.formassoc, activityList=self.activities,
            gnActivityList={**self.gen, **{k: v for k, v in T["gnActivityList"].items() if k == process_gen}},
            _codeActivityList=list(self.activities),
            pmstructnotifylistList=self.acl, pmnotifyassocctrlList=self.ctrl,
            formulaList=self.formulas, formulaFormList=self.action_formulas, objectassocList={}, objectassocgroupList={},
            exportFormulaForm={**self.optional[2], "cdproc": T.get("cdproc")} if self.action_formulas else T.get("exportFormulaForm"),
            exportFormula=self.cond.export(T.get("cdproc")),
            teamList={t["cdteam"]: t for t in self.teams.values()},
            processFormList={self.form["oidform"]: {**copy.deepcopy(self.procform_tpl), **self.form}},
            # do processo-modelo não vão: recursos (pessoas), entradas e saídas, atributos, SLA, subprocessos e o e-mail
            # (este fica quando há aviso por e-mail, que sai por ele, como nos processos reais)
            resourceList={}, resourceValuesList={}, actresList={}, restypeList={}, actinoutList={}, inoutList={},
            inouttypeList={}, departmentActInList=[], departmentActOutList=[], structAttribList={}, procAttribList={},
            adAttribList={}, slaList={},  # cabeçalho e revisão dos filhos (os do modelo são de outro processo)
            processList={cd: x[0] for cd, x in self.sub_procs.items()},
            processRevisionList={cd: x[1] for cd, x in self.sub_procs.items()},
            **({} if self.emails() else {"mailServerList": {}}),
        )
        _drop_inherited(P)
        if self.ws["webserviceConfig"]:  # só a integração gerada (o do modelo pode ter segredos de outra fonte)
            P["exportWebservice"] = {**{k: [] for k in P.get("exportWebservice") or ()}, **self.ws}
        if self.deadlines[1]:  # depois da limpeza: as listas do modelo citam etapas do modelo
            lists, rows, notify = self.deadlines
            P.update(deadlineList=lists, structDeadlineList=rows, deadlineNotifyList=notify or [])
        if self.users:
            P["userList"] = {**(P.get("userList") or {}), **{u["cduser"]: u for u in self.users.values()}}
        if self.msgs:  # corpo dos e-mails, pelo oidmessage do evento
            P["richTextList"] = self.rich
        if self.oid_attrs:  # campos usados como destinatário: o import liga pelo idname
            P.update(oidAttribList=self.oid_attrs, oidEntityList=self.oid_ents)

    def process_data(self, identifier: str, name: str, description: str | None):
        """Dados do processo: máscara do número da instância, e-mails, gestor, responsável, segurança e descrição."""
        T, P, process_gen = self.T, self.P, self.process_gen
        # número da instância com máscara própria (a do modelo é de outro processo e dividiria o contador com ele)
        mask_cd = self.nid() if isinstance(T.get("processMaskData"), dict) and T["processMaskData"].get("gnmask") else None
        if mask_cd:
            P["processMaskData"] = {
                "gnmask": {**T["processMaskData"]["gnmask"], "cdmask": mask_cd, "idmask": identifier, "nmmask": name[:255],
                           "nmuserupd": None, "dtinsert": None, "dtupdate": None},
                "gnmaskfield": [{"fgformat": None, "idfixedvalue": f"{identifier}-", "cdattribute": None, "fgfield": None,
                                 "cdfield": "1", "idformat": None, "fgtype": "4", "nrsequence": "1", "cdmask": mask_cd},
                                {"fgformat": None, "idfixedvalue": None, "cdattribute": None, "fgfield": None, "cdfield": "2",
                                 "idformat": "00000", "fgtype": "3", "nrsequence": "2", "cdmask": mask_cd}]}
        pd = P["processData"]
        for k, v in self.mail.items():
            pd["pmprocess"][PROCESS_MAIL[k]] = "1" if v else "0"
        if any(self.mail.values()):
            pd["pmprocess"]["fgprocnotification"] = "1"  # chave geral do serviço de notificação do processo
        for fields, team, recs in ((WF_MANAGER, self.manager, ("pmprocess", "pmactrevision")), (OWNER, self.owner, ("pmprocess",))):
            if team:
                for r in recs:
                    pd[r].update(dict.fromkeys(fields[2:]), **{fields[0]: CTRL_TEAM, fields[1]: team["cdteam"]})
        for r in ("pmprocess", "pmactrevision"):
            pd[r].update(fgmodelwfsecurity="1" if self.instances == "process" else "0",
                         fgstartereditsecur="1" if self.instances == "starter" else "0")
        if "inherit_type" in self.sec:
            pd["pmactivity"]["fgusetypeaccess"] = "1" if self.sec["inherit_type"] else "0"
        for k in ("pmactrevision", "pmactivity"):
            pd[k].update(idactivity=identifier, nmactivity=name)
        for k in ("pmactrevision", "pmprocess"):
            if "cdsla" in pd.get(k, {}):
                pd[k].update(cdsla=None, fgsla="0")
        if mask_cd:
            pd["pmactrevision"].update(cdmask=mask_cd, fginstanceidformat="3")
        if description is not None:  # descrição do processo: na revisão e no registro genérico, como nos reais
            pd["pmactrevision"]["txactivity"] = description
            pd["pmactivity"]["txactivity"] = description
            if process_gen in P["gnActivityList"]:
                P["gnActivityList"][process_gen] = {**P["gnActivityList"][process_gen], "dsactivity": description}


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
