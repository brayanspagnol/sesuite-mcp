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

from .formats import seform

ACT, START, END, XOR, LINK_SEND, LINK_RECV, MSG = "1", "5", "34", "9", "40", "41", "23"
# destinatário de notificação (pmstructnotifylist.fgaccesstype): equipe, iniciador, executor de outra etapa e campo
# do formulário com a matrícula (o executor da própria atividade, 6, vem do modelo); eventos
# (pmnotifyassocctrl.cdaccessrolefield) da atividade: início, término, alerta de vencimento e de atraso;
# 5 = destinatário do e-mail do evento de mensagem
TO_TEAM, TO_STARTER, TO_STEP, TO_FIELD = "1", "30", "32", "41"
ON_START, ON_FINISH, ON_DUE, ON_LATE, ON_MESSAGE = "1", "2", "3", "4", "5"
PROCESS_MAIL = {"start": "fgmailstartmanager", "finish": "fgmailfinishuser", "cancel": "fgmailcancel"}
LINK_TOKEN = "<#getViewInstanceLink(Clique aqui)#>"
EXEC_STARTER, EXEC_TEAM = "4", "1"  # executor = iniciador do workflow | equipe
FINISHED, CANCELED = "@finalizado", "@cancelado"
_END_STATUS = {FINISHED: r"finaliz|conclu|encerr", CANCELED: r"cancel"}
MARK = "8a7c00e240f03d4c0140f482c1d55bd2_"  # prefixo dos marcadores de campo usados pelo export do SE
# códigos dos termos da linguagem de fórmulas, como o export grava
SE, SENAO, FIM, RETORNO, VERDADEIRO, FALSO, VALORCAMPO, E, OU = (
    "$207439", "$207440", "$207406", "$207452", "$207450", "$207404", "$208037", "$202379", "$202377")
ALTERAREXECUTOR = "$314256"  # op.changeExecutor(idActivity, 3, <matrícula>, '') nas fórmulas de executor da atividade
EXEC_MANAGER = "13"  # executor = gestor do iniciador (visto em processo real; não testado em execução)
# gestor do workflow e responsável pelo processo (processData): controle 7 = equipe, 3 = área (vistos nos reais);
# papel funcional (cdrole*) fica vazio: não está entre as dependências que o import liga
CTRL_TEAM = "7"
WF_MANAGER = ("fgctrlwfmanager", "cdteamwfmanager", "cdrolewfmanager", "cduserwfmanager", "cddeptwfmanager", "cdposwfmanager")
OWNER = ("fgctrlmanager", "cdteammanager", "cdrolemanager", "cdusermanager", "cddeptmanager", "cdpositionmanager")
SECURITY_KEYS = {"manager", "owner", "inherit_type", "instances"}
# padrão visual dos processos reais (preenchimento, borda, espessura): etapa azul, decisão laranja, início amarelo,
# fim vermelho; links azuis sem borda e, para cancelar, vermelhos
STYLE = {ACT: ("#8FD9ED", "#0078B3", "2"), XOR: ("#F9C590", "#CB7000", "4"), START: ("#FBEE8C", "#D1AB00", "2"),
         END: ("#F3A28A", "#B02200", "2"), "link": ("#8FD9ED", "#FFFFFF", "0"), "cancel": ("#F3A28A", "#B02200", "2")}
BELOW, ABOVE, CENTER = "11", "13", "9"  # posição do rótulo (fgposlabel): abaixo, acima, dentro
LANE_W, CANCEL_W, ROW_H, AW, AH, EV, LABEL_W = 340, 240, 190, 130, 80, 40, 100


def _duration(d, what: str, least: int = 1) -> str:
    """{"hours": n} ou {"days": n} em minutos, como o SE grava."""
    if not isinstance(d, dict) or len(d) != 1 or not d.keys() <= {"hours", "days"}:
        raise ValueError(f"{what} deve ser {{'hours': n}} ou {{'days': n}}")
    (unit, n), = d.items()
    if isinstance(n, bool) or not isinstance(n, (int, float)) or n <= 0:
        raise ValueError(f"{what}: prazo deve ser um número positivo")
    # shortcut: dia = 8 h úteis (os reais só usam horas: 120/240/480/960 min); confirmar a conta no SE
    m = round(n * 60 * (8 if unit == "days" else 1))
    if m < least:
        raise ValueError(f"{what}: o SE agenda avisos com no mínimo {least} minutos")
    return str(m)


def _minutes(step: dict) -> str:
    """Prazo da etapa em minutos (qthours). Sem prazo: 0, como nos processos reais."""
    d = step.get("deadline")
    return "0" if d is None else _duration(d, f"etapa '{step['name']}': deadline")


def _notify(step: dict) -> tuple[list[str], dict]:
    """Avisos por e-mail ao executor da etapa: eventos da lista de notificados e campos de alerta da atividade."""
    n = step.get("notify")
    if not n:
        return [], {}
    if n is True:
        return [ON_START], {}
    where = f"etapa '{step['name']}': notify"
    if not isinstance(n, dict) or set(n) - {"start", "finish", "due", "late"}:
        raise ValueError(f"{where} aceita true ou {{'start', 'finish', 'due', 'late'}} (avisos ao executor da etapa; "
                         "para avisar outras pessoas use uma etapa de mensagem)")
    if not all(isinstance(n.get(k, False), bool) for k in ("start", "finish")):
        raise ValueError(f"{where}: 'start' e 'finish' são true ou false")
    if ("due" in n or "late" in n) and not step.get("deadline"):
        raise ValueError(f"{where}: 'due' e 'late' dependem do prazo da etapa ('deadline')")
    alert = {}
    if "due" in n:  # aviso X antes do vencimento
        alert.update(qtminutesduedate=_duration(n["due"], f"{where}.due", 15), fgduedateunit="1")
    late = n.get("late")
    if isinstance(late, dict):  # o 1º aviso sai no vencimento; repete a cada 'every', no máximo 'times' vezes
        times = late.get("times")
        if set(late) != {"every", "times"} or isinstance(times, bool) or not isinstance(times, int) or times < 1:
            raise ValueError(f"{where}.late: true ou {{'every': {{'hours': n}}, 'times': n}}")
        alert.update(fgdelayreoccur="1", qtminutesdelayreo=_duration(late["every"], f"{where}.late.every", 15),
                     fgdelayunitreo="1", qtdelaynotific=str(times))
    elif not isinstance(late, (bool, type(None))):
        raise ValueError(f"{where}.late: true ou {{'every': {{'hours': n}}, 'times': n}}")
    events = [e for e, k in ((ON_LATE, "late"), (ON_DUE, "due"), (ON_FINISH, "finish"), (ON_START, "start"))
              if n.get(k, k == "start")]
    return events, alert


def _text_box(text: str, cx: float, cy: float, pos: str, width: float = LABEL_W) -> tuple:
    """Caixa aproximada do rótulo de um evento: quebra na largura do rótulo, ~6 px por letra, 14 px por linha."""
    lines, cur = [], ""
    for w in text.split():
        if cur and len(f"{cur} {w}") * 6 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    tw, th = min(width, max(map(len, lines)) * 6), 14 * len(lines)
    y0 = cy + EV / 2 + 2 if pos == BELOW else cy - EV / 2 - 2 - th
    return cx - tw / 2, y0, cx + tw / 2, y0 + th


def _hits(p, q, r, m: float) -> bool:
    """O trecho (ou caixa) de p a q encosta na caixa r ampliada em m px (m negativo: só o interior)."""
    return (min(p[0], q[0]) < r[2] + m and max(p[0], q[0]) > r[0] - m
            and min(p[1], q[1]) < r[3] + m and max(p[1], q[1]) > r[1] - m)


def _overlap(a, b) -> int:
    """Penalidade entre dois trechos ortogonais: correr por cima do outro (300) ou cruzar (40)."""
    (p, q), (s, t) = a, b
    ah, bh = abs(p[1] - q[1]) < 1, abs(s[1] - t[1]) < 1
    if ah == bh:  # paralelos: na mesma linha e com trecho em comum
        i, j = (1, 0) if ah else (0, 1)
        common = min(max(p[j], q[j]), max(s[j], t[j])) - max(min(p[j], q[j]), min(s[j], t[j]))
        return 300 if abs(p[i] - s[i]) < 6 and common > 6 else 0
    (h0, h1), (v0, v1) = (a, b) if ah else (b, a)
    x, y = v0[0], h0[1]
    crosses = min(h0[0], h1[0]) + 1 < x < max(h0[0], h1[0]) - 1 and min(v0[1], v1[1]) + 1 < y < max(v0[1], v1[1]) - 1
    return 40 if crosses else 0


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
        self.labels = {a["nmlabel"]: c for c, a in self.attrs.items() if a.get("nmlabel")}
        self.options = {}  # grupo de opções: o SE grava o número da opção, não o texto
        cols = {a["oidattrmodel"]: a["idname"] for a in self.attrs.values()}
        for it in F["itemList"].values():
            col = cols.get(it.get("oidattributemodel"))
            if col and it["fgtype"] == seform.RADIO:
                self.options.setdefault(col, {})[it.get("nmlabel")] = it.get("nmvalue")
            elif col:
                self.labels.setdefault(it["nmlabel"], col)
        self.marks, self.relations = {}, {"entity": {}, "entityattrib": {}}

    def mark(self, key) -> str:
        return self.marks.setdefault(key, f"{MARK}{len(self.marks) + 1}")

    def col(self, name: str) -> str:
        col = name if name in self.attrs else self.labels.get(name)
        if not col:
            raise ValueError(f"campo '{name}' não existe no formulário")
        return col

    def _read(self, name: str, reads: dict, tx: list, js: list) -> str:
        """Variável com o valor do campo (lido uma vez por fórmula); registra os marcadores do export."""
        col = self.col(name)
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

    def message_text(self, text: str) -> str:
        """Texto de e-mail com as variáveis do SE: {campo} = valor do campo na instância, {link} = link da instância."""
        return re.sub(r"\{(\w+)\}", lambda m: LINK_TOKEN if m.group(1) == "link"
                      else f"<#getFieldValue({self.table}, {self.col(m.group(1))})#>", text)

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
                if not isinstance(c.get("all", c.get("any")), list) or not c.get("all", c.get("any")):
                    raise ValueError(f"decisão: 'all'/'any' precisam de uma lista não vazia: {c}")
                parts = [expr(x) for x in (c.get("all") or c.get("any"))]
                t_op, j_op = (E, "&&") if "all" in c else (OU, "||")
                return (f"({f' {t_op} '.join(p[0] for p in parts)})", f"({f' {j_op} '.join(p[1] for p in parts)})")
            if "field" not in c:
                raise ValueError(f"decisão: condição sem 'field', 'all' ou 'any': {c}")
            v = column(c["field"])
            opts = self.options.get(self.col(c["field"]), {})
            lit = lambda x: _lit(opts.get(x, x))  # aceita o texto da opção e grava o número
            if "equals" in c or "not_equals" in c:
                eq = "equals" in c
                val = lit(c["equals"] if eq else c["not_equals"])
                return f"{v} {'=' if eq else '<>'} {val}", f"_se{v} {'==' if eq else '!='} {val}"
            for k in ("in", "not_in"):
                if k in c and (not isinstance(c[k], list) or not c[k]):
                    raise ValueError(f"decisão: '{k}' precisa de uma lista não vazia: {c}")
            if "in" in c:
                vals = [lit(x) for x in c["in"]]
                return (f"({f' {OU} '.join(f'{v} = {x}' for x in vals)})", f"({' || '.join(f'_se{v} == {x}' for x in vals)})")
            if "not_in" in c:
                vals = [lit(x) for x in c["not_in"]]
                return (f"({f' {E} '.join(f'{v} <> {x}' for x in vals)})", f"({' && '.join(f'_se{v} != {x}' for x in vals)})")
            if "empty" in c:
                if c["empty"]:
                    return f"{v} = ''", f"(_se{v} == '' || _se{v} == 'null')"
                return f"{v} <> ''", f"(_se{v} != '' && _se{v} != 'null')"
            if "checked" in c:
                if c["checked"]:
                    return f"{v} = {VERDADEIRO}", f"(_se{v} == '1' || _se{v} == 'true')"
                return f"{v} <> {VERDADEIRO}", f"(_se{v} != '1' && _se{v} != 'true')"
            if "gt" in c or "lt" in c:  # números: o campo vem como texto
                lim = c["gt"] if "gt" in c else c["lt"]
                if isinstance(lim, bool) or not isinstance(lim, (int, float)):
                    raise ValueError(f"decisão: 'gt'/'lt' comparam com um número: {c}")
                op = ">" if "gt" in c else "<"
                # o motor das decisões não tem o op.getTextToNumber das regras de formulário: converte aqui
                # ("1500.00" do banco ou "1.500,00" da tela)
                num = f"Number((/,/.test(_se{v}) ? String(_se{v}).replace(/\\./g, '').replace(',', '.') : _se{v}))"
                return (f"({v} <> '' {E} {v} {op} {lim})",
                        f"(_se{v} != '' && _se{v} != 'null' && {num} {op} {lim})")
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


def build_process(template: dict, identifier: str, name: str, steps: list[dict], form_doc: dict,
                  description: str | None = None, security: dict | None = None,
                  process_mail: dict | None = None) -> dict:
    """Processo com raias por executor e o formulário `form_doc` em todas as etapas.

    steps: [{"name": "Triagem", "executor": {"team": "TI*", "name": "Equipe TI"},
             "deadline": {"hours": 8}, "description": "Classifique e priorize a solicitação.",
             "actions": [{"name": "Atender", "to": "Prioridade alta?"}, {"name": "Cancelar", "to": "@cancelado"}]},
            {"name": "Prioridade alta?", "decision": [
                {"name": "Sim", "when": {"field": "prioridade", "equals": "Alta"}, "to": "Atendimento urgente"},
                {"name": "Não", "to": "Atendimento normal"}]}, ...]
    deadline: prazo da etapa, {"hours": n} ou {"days": n} (dia = 8 h úteis); sem ele, a etapa não tem prazo.
    description: instruções da etapa (descrição da atividade).
    notify (e-mail ao executor da etapa): true = quando a etapa chega; ou {"start": true (padrão), "finish": bool,
    "due": {"hours": n} (aviso n antes do vencimento), "late": true | {"every": {"hours": n}, "times": k} (aviso no
    vencimento, repetido a cada n até k vezes)}; "due" e "late" exigem "deadline"; mínimo de 15 minutos.
    Etapa de mensagem (evento de e-mail no fluxo, sem tarefa): {"name": "Avisar conclusão", "to": "@finalizado",
    "message": {"to": ["iniciador", {"team": "<equipe>"}, {"field": "<campo com a matrícula>"},
    {"step": "<etapa>"}], "subject": "Card {numcard} concluído", "body": "Texto...\n{link}"}}: segue para "to"
    (padrão: o próximo item da lista); {campo} vira o valor do campo na instância e {link}, o link da instância;
    {"step": X} avisa quem executou a etapa X. Aponte botões ou ramos para ela pelo nome.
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
    if not steps:
        raise ValueError("informe ao menos uma etapa")
    for s in steps:
        if not isinstance(s, dict) or not isinstance(s.get("name"), str) or not s["name"].strip():
            raise ValueError(f"cada etapa precisa ser um objeto com 'name': {s!r}")
        for a in s.get("actions") or s.get("decision") or []:
            if not isinstance(a, dict) or not isinstance(a.get("to"), str):
                raise ValueError(f"'{s['name']}': cada ação ou ramo precisa de 'to': {a!r}")
    names = [s["name"] for s in steps]
    if len(set(names)) != len(names):
        raise ValueError("os nomes das etapas precisam ser únicos")
    if any(len(n) > 50 for n in names):
        raise ValueError("nomes de etapa com até 50 caracteres (viram o identificador da atividade)")
    if "decision" in steps[0] or "message" in steps[0]:
        raise ValueError("o processo precisa começar por uma etapa, não por uma decisão ou mensagem")
    plan = []
    for i, s in enumerate(steps):
        nxt = names[i + 1] if i + 1 < len(steps) else FINISHED
        if "decision" in s:
            branches = s["decision"]
            if len(branches) < 2 or "when" in branches[-1] or any("when" not in b for b in branches[:-1]):
                raise ValueError(f"decisão '{s['name']}': ao menos 2 ramos, todos com 'when' menos o último (padrão)")
            outs = branches
        elif "message" in s:
            m = s["message"]
            if (not isinstance(m, dict) or set(m) - {"to", "subject", "body"} or not isinstance(m.get("to"), list)
                    or not m["to"] or not isinstance(m.get("subject"), str) or not m["subject"].strip()
                    or not isinstance(m.get("body", ""), str)):
                raise ValueError(f"mensagem '{s['name']}': {{'to': [destinatários], 'subject': '...', 'body': '...'}}")
            outs = [{"to": s.get("to", nxt)}]
        else:
            outs = s.get("actions") or [{"name": "Avançar", "to": nxt}]
        for a in outs:
            if a["to"] not in names and a["to"] not in _END_STATUS:
                raise ValueError(f"'{s['name']}': destino '{a['to']}' não existe")
        plan.append((s, outs))
    nexts = {s["name"]: [o["to"] for o in outs] for s, outs in plan}
    seen, todo = set(), [names[0]]
    while todo:
        n = todo.pop()
        if n in seen or n not in nexts:
            continue
        seen.add(n)
        todo += nexts[n]
    if lost := [n for n in names if n not in seen]:
        raise ValueError(f"nenhum caminho leva a: {', '.join(lost)} (aponte uma ação ou ramo para elas)")
    auto = {s["name"] for s, _ in plan if "decision" in s or "message" in s}

    def loops(n, path):  # decisões e mensagens em laço sem etapa humana giram sem parar
        if n in path:
            raise ValueError(f"laço sem etapa de pessoa: {' → '.join([*path[path.index(n):], n])}")
        for m in nexts.get(n, []):
            if m in auto:
                loops(m, [*path, n])
    for n in auto:
        loops(n, [])
    sec = {} if security is None else security
    if not isinstance(sec, dict) or set(sec) - SECURITY_KEYS:
        raise ValueError("security aceita só 'manager', 'owner', 'inherit_type' e 'instances'. Quem inicia e quem vê "
                         "o processo não vão no .procx: herde do tipo ('inherit_type': true) ou configure no SE "
                         "(Segurança do processo)")
    for k in ("manager", "owner"):
        if k in sec and not (isinstance(sec[k], dict) and isinstance(sec[k].get("team"), str) and sec[k]["team"]):
            raise ValueError(f"security.{k}: {{'team': '<identificador da equipe>', 'name': ...}} (só equipe)")
    if not isinstance(sec.get("inherit_type", False), bool):
        raise ValueError("security.inherit_type: true ou false")
    instances = sec.get("instances", "process")
    if instances not in ("process", "starter"):
        raise ValueError("security.instances: 'process' ou 'starter'")
    mail = {} if process_mail is None else process_mail
    if not isinstance(mail, dict) or set(mail) - set(PROCESS_MAIL) or not all(isinstance(v, bool) for v in mail.values()):
        raise ValueError("process_mail: {'start': bool, 'finish': bool, 'cancel': bool}")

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
    notify_of = {s["name"]: _notify(s) for s in steps if "decision" not in s and "message" not in s}
    exec_lists = {x["cdaccesslist"] for x in ctrl_tpl if x["cdaccessrolefield"] == ON_START}  # lista "Executor"
    if not exec_lists and any(ev for ev, _ in notify_of.values()):
        raise TemplateError("a atividade-modelo não tem a lista de notificação do executor (evento Início)")
    msg_tpl = next((v for v in structs.values() if v["fgtype"] == MSG), None)
    if msg_tpl is None and any("message" in s for s in steps):
        raise TemplateError("o processo-modelo não tem evento de mensagem (e-mail) para servir de modelo")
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

    # raias: uma por executor, na ordem em que aparecem; executor vindo de campo ganha raia própria
    # equipe entra como ("team", id): id "iniciador", "gestor" ou "cancelamento" não colide com as raias especiais
    teams, lanes, lane_of, exec_of, lane_exec = {}, {}, {}, {}, {}

    def add_team(t: dict) -> dict:
        """Equipe no teamList com código temporário (o import liga ao cdteam real pelo idteam)."""
        key = ("team", t["team"])
        if key not in teams:
            if team_tpl is None:
                raise TemplateError("o processo-modelo não tem equipe para servir de modelo")
            teams[key] = {**copy.deepcopy(team_tpl), "cdteam": nid(), "idteam": t["team"],
                          "nmteam": t.get("name") or t["team"], "oidpermission": None, "cdmapping": None}
        return teams[key]

    for s, _ in plan:
        if "decision" in s or "message" in s:
            continue
        ex, lane_key = s.get("executor") or "iniciador", None
        if isinstance(ex, dict) and ex.get("field"):  # quem executa vem do formulário; a reserva é o executor gravado
            cond.col(ex["field"])
            lane_key, lane_name = f"campo:{ex['field']}", ex.get("name") or "Responsável"
            ex = ex.get("fallback") or "iniciador"
        if ex not in ("iniciador", "gestor") and not (isinstance(ex, dict) and ex.get("team")):
            raise ValueError(f"etapa '{s['name']}': executor deve ser 'iniciador', 'gestor', {{'team': '<equipe>'}} "
                             f"ou {{'field': '<campo com a matrícula>', 'fallback': ...}}")
        key = ex if ex in ("iniciador", "gestor") else ("team", add_team(ex)["idteam"])
        if lane_key is None:
            lane_key = key
            lane_name = {"iniciador": "Iniciador", "gestor": "Gestor do iniciador"}.get(key) or teams[key]["nmteam"]
        if lane_key not in lanes:
            lanes[lane_key] = {**copy.deepcopy(lane_tpl), "cdlane": nid(), "nmlane": lane_name}
        lane_of[s["name"]], exec_of[s["name"]] = lane_key, key
        lane_exec.setdefault(lane_key, key)
    # o gestor do modelo é de outro processo: sem pedido, a primeira equipe executora assume
    manager = add_team(sec["manager"]) if "manager" in sec else next(iter(teams.values()), None)
    owner = add_team(sec["owner"]) if "owner" in sec else None
    lx, ly = map(float, lane_tpl["nmpositionxpdl"].split(","))
    link_tpl = {t: next((v for v in structs.values() if v["fgtype"] == t), None) for t in (LINK_SEND, LINK_RECV)}

    def node_from(tpl, **kw):
        n = copy.deepcopy(tpl)
        n.update(cdstruct=nid(), **kw)
        return n

    def style(n, kind, pos, label_w):
        fill, border, size = STYLE[kind]
        n.update(nmcolor=fill, nmbordercolor=border, nrbordersize=size, nrfontsize="12", fgposlabel=pos,
                 nmsizelabel=str(label_w))

    # nós (a posição vem depois, no desenho)
    start = node_from(start_tpl)
    style(start, START, BELOW, 60)
    nodes, activities, gen, acts, gws, msgs, node_lane, rich = {}, {}, {}, [], [], [], {}, {}
    prev_lane = lane_of[names[0]]
    for s, _ in plan:
        step = s["name"]
        if "decision" in s:  # decisão fica na raia da etapa anterior
            g = node_from(gw_tpl, idstruct=step, fgexecutortype=EXEC_STARTER, cdteam=None, cdrole=None)
            style(g, XOR, ABOVE, 120)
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
            e = node_from(msg_tpl, idstruct=step, fgexecutortype=EXEC_STARTER, cdteam=None, cdrole=None, cduser=None,
                          fgnotification="1", fgnotifytype="1", fgmessagetype="1", nmmessagesubject=subject,
                          oidmessage=oid, dsmessage=None, cdtemplatefile=None, cdnotification=None,
                          cdstructmessage=None, fginstanceattach="0", cdstructattach=None, fgdocfile="0",
                          cdstructdocfile=None, fgformattach="0", cdproctarget=None, ideventcode=None)
            style(e, "link", BELOW, LABEL_W)
            nodes[step], node_lane[step] = e, prev_lane
            msgs.append(e)
            continue
        prev_lane, who = lane_of[step], exec_of[step]
        team, minutes, desc = teams.get(who), _minutes(s), s.get("description")
        if desc is not None and not isinstance(desc, str):
            raise ValueError(f"etapa '{step}': description deve ser texto")
        events, alert = notify_of[step]
        a = node_from(act_tpl)
        cdact, cdgen = nid(), nid()
        a.update(nmactivity=step, cdactivity=cdact, idstruct=step, idactivity=step,
                 fgexecutortype=EXEC_TEAM if team else EXEC_MANAGER if who == "gestor" else EXEC_STARTER,
                 cdteam=team["cdteam"] if team else None, cdformulaexecutor=None, cdrole=None,
                 fgnotification="1" if events else "2", cdobjectassocgroup=None, cdassoc=None, cdmapping=None,
                 qthours=minutes, txactivity=desc, fgfillcolor="1", **alert)
        style(a, ACT, CENTER, AW)
        ex = s.get("executor")
        if isinstance(ex, dict) and ex.get("field"):
            text, code = cond.executor_formula(ex["field"])
            a["cdformulaexecutor"] = cd = nid()
            a["fgdynamicexecutor"] = "3"  # executor definido pela fórmula (sem isso o SE ignora a fórmula)
            a["fgvalueattribexec"] = "1"
            formulas[cd] = {**copy.deepcopy(formula_tpl), "cdformula": cd, "cdproc": T.get("cdproc"),
                            "cdprod": "39", "txformula": text, "txcompiled": code}
        # prazo e descrição ficam na atividade e no registro genérico, como nos processos reais
        activities[cdact] = {**copy.deepcopy(act_rec_tpl), "cdactivity": cdact, "idactivity": step,
                             "nmactivity": step, "cdgenactivity": cdgen, "qthours": minutes, "txactivity": desc}
        gen[cdgen] = {**copy.deepcopy(T["gnActivityList"][act_rec_tpl["cdgenactivity"]]), "cdgenactivity": cdgen,
                      "qtminutesplan": None if minutes == "0" else minutes, "dsactivity": desc}
        nodes[step], node_lane[step] = a, prev_lane
        acts.append(a)

    # ligações: retornos (destino anterior) e cancelamentos vão por par de links, como nos processos reais
    index = {n: i for i, n in enumerate(names)}
    edges = []  # (origem, nº da saída, destino, ação ou ramo)
    for s, outs in plan:
        for i, o in enumerate(outs):
            edges.append((s["name"], i, o["to"], o))
    # a mensagem fica na raia de quem a dispara (a primeira origem); a que leva ao cancelamento fica na raia
    # Cancelamento e recebe os botões por links, como o próprio cancelamento
    to_cancel = {src for src, _, dst, _ in edges if dst == CANCELED and "message" in steps[index[src]]}
    for e in msgs:
        src = next((src for src, _, dst, _ in edges if dst == e["idstruct"]), None)
        if e["idstruct"] in to_cancel or src:
            node_lane[e["idstruct"]] = "cancelamento" if e["idstruct"] in to_cancel else node_lane[src]
    jump = lambda src, dst: (dst in to_cancel or (dst == CANCELED and src not in to_cancel)
                             or (dst in index and index[dst] <= index[src]))
    use_links = all(link_tpl.values())
    if any(dst == CANCELED for _, _, dst, _ in edges):
        lanes["cancelamento"] = {**copy.deepcopy(lane_tpl), "cdlane": nid(), "nmlane": "Cancelamento"}
        lane_exec["cancelamento"] = "iniciador"
    ends = {}
    for k in sorted(end_tpls):
        src = next(src for src, _, dst, _ in edges if dst == k)
        ends[k] = node_from(end_tpls[k], fgexecutortype=EXEC_STARTER, cdteam=None, cdrole=None)  # sem equipe do modelo
        style(ends[k], END, BELOW, LABEL_W)
        node_lane[k] = "cancelamento" if k == CANCELED else node_lane[src]
        nodes[k] = ends[k]

    # linhas: desce dentro da raia; ao mudar de raia, segue na mesma linha
    row, used = {}, set()

    def put(name, r):
        while (node_lane[name], r) in used:
            r += 1
        used.add((node_lane[name], r))
        row[name] = r

    put(names[0], 0)
    for item in [*names[1:], *[k for k in ends if k != CANCELED]]:
        if item in to_cancel:
            continue
        preds = [src for src, _, dst, _ in edges if dst == item and src in row and not jump(src, dst)]
        put(item, max((row[p] + (node_lane[p] == node_lane[item]) for p in preds), default=max(row.values()) + 1))
    if CANCELED in ends:
        row["@receber"] = 0
        for m in sorted(to_cancel, key=index.get):
            put(m, 1)
        put(CANCELED, 1)

    order_lanes = list(lanes)
    lane_w = {k: CANCEL_W if k == "cancelamento" else LANE_W for k in order_lanes}
    lane_x, x = {}, lx
    for k in order_lanes:
        lane_x[k], x = x, x + lane_w[k]
    TOP = ly + 45 + 110  # título da raia + espaço para o link acima da primeira linha

    def center(item):
        k = node_lane[item]
        return lane_x[k] + lane_w[k] / 2, TOP + row[item] * ROW_H + AH / 2

    def box(n, cx, cy, w, h, lane_key):
        n.update(cdlane=lanes[lane_key]["cdlane"], nmpositionxpdl=f"{cx - w / 2},{cy - h / 2}", nmsize=f"{int(w)},{int(h)}")

    geo = lambda n: tuple(map(float, n["nmpositionxpdl"].split(","))) + tuple(map(float, n["nmsize"].split(",")))
    rects, segs = [], []  # o que já está desenhado: caixas (x0, y0, x1, y1, dono) e trechos de fluxo

    def solid(n, label=None, pos=BELOW, width=LABEL_W):
        x, y, w, h = geo(n)
        rects.append((x, y, x + w, y + h, n["cdstruct"]))
        if label:
            rects.append((*_text_box(label, x + w / 2, y + h / 2, pos, width), n["cdstruct"] + "#"))

    for item, n in nodes.items():
        cx, cy = center(item)
        w, h = (AW, AH) if n["fgtype"] == ACT else (EV, EV)
        box(n, cx, cy, w, h, node_lane[item])
        solid(n, None if n["fgtype"] == ACT else n.get("idstruct"), ABOVE if n["fgtype"] == XOR else BELOW,
              120 if n["fgtype"] == XOR else LABEL_W)
    fx, fy = center(names[0])
    box(start, fx - AW / 2 - 50, fy, EV, EV, node_lane[names[0]])  # início à esquerda da primeira etapa
    solid(start, start.get("idstruct"), BELOW, 60)

    msg_cds = {e["cdstruct"] for e in msgs}

    def cost(pts, own=()):
        """Custo de um traçado: atravessar etapa, evento ou rótulo é proibitivo; correr por cima de outro fluxo é
        ruim; cruzar, tolerável; curvas e comprimento desempatam."""
        c = 15 * (len(pts) - 2)
        for p, q in zip(pts, pts[1:]):
            c += (abs(p[0] - q[0]) + abs(p[1] - q[1])) / 100
            for r in rects:
                if r[4].rstrip("#") in own and r[4].endswith("#") and r[4].rstrip("#") not in msg_cds:
                    continue  # rótulo do próprio nó (ex.: decisão com o fluxo entrando por cima); a mensagem
                    # tem o rótulo embaixo e a saída não pode passar por ele
                c += 1000 * _hits(p, q, r, -1 if r[4] in own else 4)
            c += sum(_overlap((p, q), sg) for sg in segs)
        return c

    def candidates(a, b):
        """Traçados ortogonais: reto, lado -> cima/baixo, baixo/cima -> lado, pelo vão antes do destino ou, na
        mesma coluna, contornando pelo lado; etapas aceitam saída/entrada deslocada do centro."""
        ax, ay, aw, ah = geo(a)
        bx, by, bw, bh = geo(b)
        acx, acy, bcx, bcy = ax + aw / 2, ay + ah / 2, bx + bw / 2, by + bh / 2
        offs = lambda n: (0, -25, 25) if n["fgtype"] == ACT else (0,)
        down = bcy > acy
        ya, yb = (ay + ah, by) if down else (ay, by + bh)
        for oa in offs(a):
            for ob in offs(b):
                pen = 3 * (oa != 0) + 3 * (ob != 0)  # centro primeiro
                if abs(acx - bcx) < 1:
                    if oa == ob:
                        yield pen, [(acx + oa, ya), (bcx + ob, yb)]
                    for side in (1, -1):
                        xs = acx + side * (AW / 2 + 30)
                        yield pen, [(acx + side * aw / 2, acy + oa), (xs, acy + oa), (xs, bcy + ob), (bcx + side * bw / 2, bcy + ob)]
                    continue
                xa, xb = (ax + aw, bx) if bcx > acx else (ax, bx + bw)
                if abs(acy + oa - bcy - ob) < 1:
                    yield pen, [(xa, acy + oa), (xb, bcy + ob)]
                yield pen, [(xa, acy + oa), (bcx + ob, acy + oa), (bcx + ob, yb)]
                yield pen, [(acx + oa, ya), (acx + oa, bcy + ob), (xb, bcy + ob)]
                gy = yb - (ROW_H - AH) / 2 * (1 if down else -1)
                yield pen, [(acx + oa, ya), (acx + oa, gy), (bcx + ob, gy), (bcx + ob, yb)]

    flows = {}

    def link(a, b, pts, **extra):
        f = {**copy.deepcopy(flow_tpl), "cdflow": nid(), "cdstructfrom": a["cdstruct"], "cdstructto": b["cdstruct"],
             "cdflowtemp": None, "cdgatewaystruct": None, "cdgatewayflowout": None, "cdformula": None,
             "fgdefaultflow": None, "idflow": None, "nmflow": None, "fghidden": "2", "fglabelhide": "1",
             "nmpositionlabel": None, "nmstylexpdl": "2",  # 2: linha pelos pontos gravados, como na maioria dos reais
             "nmpositionxpdl": ";".join(f"{px:.0f},{py:.0f}" for px, py in pts), **extra}
        flows[f["cdflow"]] = f
        if f["fghidden"] != "1":
            segs.extend(zip(pts, pts[1:]))
        return f

    def flow_label(f, text, pts):
        """Rótulo junto ao início do fluxo, do lado livre (nmpositionlabel = canto superior esquerdo do texto)."""
        text = text[:50]
        w, h = len(text) * 6, 14
        (px, py), (qx, qy) = pts[0], pts[1]
        if abs(px - qx) < 1:
            y0 = py + 4 if qy > py else py - 4 - h
            spots = [(px + 5, y0), (px - 5 - w, y0)]
        else:
            x0 = px + 6 if qx > px else px - 6 - w
            spots = [(x0, py - 3 - h), (x0, py + 3)]
        bad = lambda p: (sum(_hits(p, (p[0] + w, p[1] + h), r, 1) for r in rects) +
                         sum(_hits(s, t, (*p, p[0] + w, p[1] + h), 0) for s, t in segs))
        x0, y0 = min(spots, key=bad)
        rects.append((x0, y0, x0 + w, y0 + h, f["cdflow"] + "#"))
        f.update(fglabelhide="2", nmflow=text, idflow=text, nmpositionlabel=f"{x0:.0f},{y0:.0f}")

    links, receivers = [], {}

    def link_node(kind, label, lane_key, cx, cy, pos, canceled):
        team = teams.get(lane_exec[lane_key])
        n = node_from(link_tpl[kind], idstruct=label[:50], fgexecutortype=EXEC_TEAM if team else EXEC_STARTER,
                      cdteam=team["cdteam"] if team else None, cdrole=None)
        style(n, "cancel" if canceled else "link", pos, LABEL_W)
        box(n, cx, cy, EV, EV, lane_key)
        solid(n, label[:50], pos)
        links.append(n)
        return n

    def spot(n, label, receive):
        """Lugar livre para um link junto ao nó n: o que menos esbarra no que já está desenhado. Envio prefere a
        direita e embaixo; recebimento, em cima (seta descendo para a etapa)."""
        x, y, w, h = geo(n)
        cx, cy = x + w / 2, y + h / 2
        d = (40, -40) if n["fgtype"] == ACT else (0,)
        right = [((x + w + 55, cy), [(x + w, cy), (x + w + 35, cy)], BELOW)]
        left = [((x - 55, cy), [(x, cy), (x - 35, cy)], BELOW)]
        below = [((cx + o, y + h + 45), [(cx + o, y + h), (cx + o, y + h + 25)], BELOW) for o in d]
        above = [((cx + o, y - 45), [(cx + o, y), (cx + o, y - 25)], ABOVE) for o in d]
        opts = [*above[::-1], *left, *right, *below[::-1]] if receive else [*right, *below, *above, *left]
        if n["fgtype"] == MSG:  # o rótulo da mensagem fica embaixo: ao lado, o do link vai para cima
            opts += [(p, c, ABOVE) for p, c, _ in (*right, *left)]

        def score(i_opt):
            i, ((lx_, ly_), conn, pos) = i_opt
            k = 5 * i + cost(conn[::-1] if receive else conn, own={n["cdstruct"]})
            for r in ((lx_ - 20, ly_ - 20, lx_ + 20, ly_ + 20), _text_box(label, lx_, ly_, pos)):
                k += 1000 * sum(_hits(r[:2], r[2:4], o, 2) for o in rects)
                k += 500 * sum(_hits(s, t, r, 0) for s, t in segs)
            return k
        _, ((lx_, ly_), conn, pos) = min(enumerate(opts), key=score)
        return lx_, ly_, (conn[::-1] if receive else conn), pos

    def receiver(dst):
        """Link de recebimento: um por destino (junto à etapa de retorno; na raia Cancelamento, para cancelar)."""
        if dst not in receivers:
            if dst == CANCELED:
                cx, cy = center(CANCELED)
                r = link_node(LINK_RECV, "Cancelar (receber)", "cancelamento", cx, TOP + AH / 2, ABOVE, True)
                link(r, nodes[CANCELED], [(cx, TOP + AH / 2 + EV / 2), (cx, cy - EV / 2)])
            else:
                label = f"Receber {dst}"
                cx, cy, conn, pos = spot(nodes[dst], label, receive=True)
                r = link_node(LINK_RECV, label, node_lane[dst], cx, cy, pos, dst in to_cancel)
                link(r, nodes[dst], conn)
            receivers[dst] = r
        return receivers[dst]

    out_flow = {}  # (etapa, nº da saída) -> fluxo que sai da etapa (o botão aponta para ele)

    def extra_of(src, i, o):
        """Campos do fluxo de saída de uma decisão: fórmula do ramo, caminho padrão e ordem dos ramos."""
        if "decision" not in steps[index[src]]:
            return {}
        ex = {"nrorder": str(i + 1), "fgexecutegateway": "0"}
        if "when" not in o:
            return {**ex, "fgdefaultflow": "1"}
        text, code = cond.formula(o["when"])
        cd = nid()
        formulas[cd] = {**copy.deepcopy(formula_tpl), "cdformula": cd, "cdproc": T.get("cdproc"),
                        "cdprod": "39", "txformula": text, "txcompiled": code}
        return {**ex, "cdformula": cd, "fgdefaultflow": "0"}

    def caption(src, o):
        """Rótulo do fluxo: ramo da decisão sempre; ação só quando a etapa tem mais de um botão."""
        if "decision" in steps[index[src]]:
            return o.get("name") or ("Padrão" if "when" not in o else o["to"])
        return o["name"] if len(plan[index[src]][1]) > 1 else None

    # fluxos diretos primeiro (os mais curtos antes); o que não passa limpo vira par de links
    link(start, nodes[names[0]], [(fx - AW / 2 - 30, fy), (fx - AW / 2, fy)])
    lane_idx = {k: i for i, k in enumerate(order_lanes)}
    direct = [e for e in edges if not (use_links and jump(e[0], e[2]))]
    direct.sort(key=lambda e: abs(row[e[2]] - row[e[0]]) + abs(lane_idx[node_lane[e[2]]] - lane_idx[node_lane[e[0]]]))
    via_links = [e for e in edges if e not in direct]
    for e in direct:
        src, i, dst, o = e
        a, b = nodes[src], nodes[dst]
        own = {a["cdstruct"], b["cdstruct"]}
        pts = min(candidates(a, b), key=lambda c: c[0] + cost(c[1], own))[1]
        if use_links and cost(pts, own) >= 1000:
            via_links.append(e)
            continue
        f = out_flow[(src, i)] = link(a, b, pts, **extra_of(src, i, o))
        if caption(src, o):
            flow_label(f, caption(src, o), pts)
    via_links.sort(key=lambda e: (index[e[0]], e[1]))
    for src, i, dst, o in via_links:
        r = receiver(dst)
        st = steps[index[src]]  # sem botão (decisão ou mensagem), o link diz para onde; o ramo vai no fluxo
        label = o["name"] if "decision" not in st and "message" not in st else "Cancelar" if dst == CANCELED else f"Para {dst}"
        sx, sy, conn, pos = spot(nodes[src], label, receive=False)
        snd = link_node(LINK_SEND, label, node_lane[src], sx, sy, pos, dst == CANCELED or dst in to_cancel)
        rx, ry, _, _ = geo(r)
        link(snd, r, [(sx, sy), (rx + EV / 2, ry + EV / 2)], fghidden="1")  # ligação invisível
        f = out_flow[(src, i)] = link(nodes[src], snd, conn, **extra_of(src, i, o))
        if "decision" in st:
            flow_label(f, caption(src, o), conn)

    total_h = max(r[3] for r in rects) - ly + 40
    for k, lane in lanes.items():
        lane.update(nmpositionxpdl=f"{lane_x[k]},{ly}", nmsize=f"{int(lane_w[k])},{int(total_h)}",
                    idsizetitle=f"{int(lane_w[k])},45")  # título da raia na largura dela

    order = [start, *[nodes[s["name"]] for s, _ in plan]]
    for i, n in enumerate(order):  # o motor exige início = 0 e primeira atividade = 1
        n.update(nrorder=str(i), nrstruct=str(i + 1))

    actions, actforms, formassoc, action_formulas = [], [], {}, {}
    optional = _optional_formula(form_doc)
    for s, outs in plan:
        a = nodes[s["name"]]
        if "decision" in s or "message" in s:
            continue
        for n, act in enumerate(outs, 1):
            f = out_flow[(s["name"], n - 1)]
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
    for i, n in enumerate([*links, *ends.values()], len(order)):
        n.update(nrorder=str(i), nrstruct=str(i + 1))

    # lista de acesso do executor: o SE cria duas por atividade e não habilita a próxima sem elas; a que tem o
    # evento Início é a lista de notificação do executor e ganha um registro por evento pedido em notify
    acl = [{**copy.deepcopy(x), "cdstruct": a["cdstruct"]} for a in acts for x in acl_tpl]
    ctrl = []
    for a in acts:
        events, done = notify_of[a["idstruct"]][0], set()
        for x in ctrl_tpl:
            if events and x["cdaccesslist"] in exec_lists:
                if x["cdaccesslist"] not in done:
                    done.add(x["cdaccesslist"])
                    ctrl += [{**x, "cdstruct": a["cdstruct"], "cdaccessrolefield": e} for e in events]
            else:
                ctrl.append({**copy.deepcopy(x), "cdstruct": a["cdstruct"]})
    oid_attrs, oid_ents = {}, {}
    row_tpl = {**dict.fromkeys(acl_tpl[0] if acl_tpl else ()), "fgpermission": "1",
               "cdproc": T.get("cdproc"), "cdrevision": T.get("cdrevision")}
    for s in steps:
        if "message" not in s:
            continue
        e = nodes[s["name"]]
        for i, who in enumerate(s["message"]["to"], 1):
            row = {**row_tpl, "cdstruct": e["cdstruct"], "cdaccesslist": str(i), "nrsequence": str(i)}
            if who == "iniciador":
                row["fgaccesstype"] = TO_STARTER
            elif isinstance(who, dict) and set(who) <= {"team", "name"} and isinstance(who.get("team"), str) and who["team"]:
                row.update(fgaccesstype=TO_TEAM, cdteam=add_team(who)["cdteam"])
            elif isinstance(who, dict) and set(who) == {"step"} and isinstance(who["step"], str) and who["step"] in notify_of:
                row.update(fgaccesstype=TO_STEP, cdbasestruct=nodes[who["step"]]["cdstruct"])
            elif isinstance(who, dict) and set(who) == {"field"} and isinstance(who["field"], str):
                col = cond.col(who["field"])  # o campo guarda a matrícula, como no executor por campo
                at, ent = cond.attrs[col]["oidattrmodel"], form_doc["form"]["oidentity"]
                row.update(fgaccesstype=TO_FIELD, oidattributemodel=at, oidentitymodel=ent)
                oid_attrs[at], oid_ents[ent] = {"idname": col, "oid": at}, {"idname": cond.table, "oid": ent}
            else:
                raise ValueError(f"mensagem '{s['name']}': destinatário {who!r} inválido; use 'iniciador', "
                                 "{'team': '<equipe>'}, {'field': '<campo com a matrícula>'} ou {'step': '<etapa>'}")
            acl.append(row)
            ctrl.append({"cdaccesslist": str(i), "cdaccessrolefield": ON_MESSAGE, "cdstruct": e["cdstruct"]})

    process_gen = T["processData"]["pmactivity"].get("cdgenactivity")
    P.update(
        laneList={lane["cdlane"]: lane for lane in lanes.values()},
        itemList={s["cdstruct"]: s for s in [*acts, *gws]},
        eventList={n["cdstruct"]: n for n in [start, *msgs]},
        elmStructList={n["cdstruct"]: n for n in [*links, *ends.values()]},
        sequenceFlowList=flows, structActionList=actions, structActionFormList=actforms, formAssocList=formassoc,
        activityList=activities,
        gnActivityList={**gen, **{k: v for k, v in T["gnActivityList"].items() if k == process_gen}},
        _codeActivityList=list(activities),
        pmstructnotifylistList=acl, pmnotifyassocctrlList=ctrl,
        formulaList=formulas, formulaFormList=action_formulas, objectassocList={}, objectassocgroupList={},
        exportFormulaForm={**optional[2], "cdproc": T.get("cdproc")} if action_formulas else T.get("exportFormulaForm"),
        exportFormula=cond.export(T.get("cdproc")),
        teamList={t["cdteam"]: t for t in teams.values()},
        processFormList={form["oidform"]: {**copy.deepcopy(procform_tpl), **form}},
        # do processo-modelo não vão: recursos (pessoas), entradas e saídas, atributos, SLA e o servidor de e-mail
        # (só quando há etapa de mensagem, que precisa dele como remetente)
        resourceList={}, resourceValuesList={}, actresList={}, restypeList={}, actinoutList={}, inoutList={},
        inouttypeList={}, departmentActInList=[], departmentActOutList=[], structAttribList={}, procAttribList={},
        adAttribList={}, slaList={},
        **({} if msgs else {"mailServerList": {}}),
    )
    # número da instância com máscara própria (a do modelo é de outro processo e dividiria o contador com ele)
    mask_cd = nid() if isinstance(T.get("processMaskData"), dict) and T["processMaskData"].get("gnmask") else None
    if mask_cd:
        P["processMaskData"] = {
            "gnmask": {**T["processMaskData"]["gnmask"], "cdmask": mask_cd, "idmask": identifier, "nmmask": name[:255],
                       "nmuserupd": None, "dtinsert": None, "dtupdate": None},
            "gnmaskfield": [{"fgformat": None, "idfixedvalue": f"{identifier}-", "cdattribute": None, "fgfield": None,
                             "cdfield": "1", "idformat": None, "fgtype": "4", "nrsequence": "1", "cdmask": mask_cd},
                            {"fgformat": None, "idfixedvalue": None, "cdattribute": None, "fgfield": None, "cdfield": "2",
                             "idformat": "00000", "fgtype": "3", "nrsequence": "2", "cdmask": mask_cd}]}
    if msgs:  # corpo dos e-mails, pelo oidmessage do evento
        P["richTextList"] = rich
    if oid_attrs:  # campos usados como destinatário: o import liga pelo idname
        P.update(oidAttribList=oid_attrs, oidEntityList=oid_ents)
    pd = P["processData"]
    for k, v in mail.items():
        pd["pmprocess"][PROCESS_MAIL[k]] = "1" if v else "0"
    if any(mail.values()):
        pd["pmprocess"]["fgprocnotification"] = "1"  # chave geral do serviço de notificação do processo
    for fields, team, recs in ((WF_MANAGER, manager, ("pmprocess", "pmactrevision")), (OWNER, owner, ("pmprocess",))):
        if team:
            for r in recs:
                pd[r].update(dict.fromkeys(fields[2:]), **{fields[0]: CTRL_TEAM, fields[1]: team["cdteam"]})
    for r in ("pmprocess", "pmactrevision"):
        pd[r].update(fgmodelwfsecurity="1" if instances == "process" else "0",
                     fgstartereditsecur="1" if instances == "starter" else "0")
    if "inherit_type" in sec:
        pd["pmactivity"]["fgusetypeaccess"] = "1" if sec["inherit_type"] else "0"
    for k in ("pmactrevision", "pmactivity"):
        P["processData"][k].update(idactivity=identifier, nmactivity=name)
    for k in ("pmactrevision", "pmprocess"):
        if "cdsla" in P["processData"].get(k, {}):
            P["processData"][k].update(cdsla=None, fgsla="0")
    if mask_cd:
        P["processData"]["pmactrevision"].update(cdmask=mask_cd, fginstanceidformat="3")
    if description is not None:  # descrição do processo: na revisão e no registro genérico, como nos reais
        P["processData"]["pmactrevision"]["txactivity"] = description
        P["processData"]["pmactivity"]["txactivity"] = description
        if process_gen in P["gnActivityList"]:
            P["gnActivityList"][process_gen] = {**P["gnActivityList"][process_gen], "dsactivity": description}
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
