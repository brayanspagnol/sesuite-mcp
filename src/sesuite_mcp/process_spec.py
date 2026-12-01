"""Especificação de processo (etapas, destinos, prazos, avisos, executor, segurança): validação e plano, antes de
desenhar; vale para o gerador (process_builder) e para o patch (process_patch)."""
import copy
import re
from typing import NamedTuple

FINISHED, CANCELED = "@finalizado", "@cancelado"
_END_STATUS = {FINISHED: r"finaliz|conclu|encerr", CANCELED: r"cancel"}
# eventos (pmnotifyassocctrl.cdaccessrolefield) da atividade: início, término, alerta de vencimento e de atraso;
# 5 = destinatário do e-mail do evento de mensagem
ON_START, ON_FINISH, ON_DUE, ON_LATE, ON_MESSAGE = "1", "2", "3", "4", "5"
PROCESS_MAIL = {"start": "fgmailstartmanager", "finish": "fgmailfinishuser", "cancel": "fgmailcancel"}
SECURITY_KEYS = {"manager", "owner", "inherit_type", "instances"}
# etapa que inicia outro processo (subprocesso): espera o filho terminar, passa o formulário, mesmo iniciador
SUBPROCESS_FLAGS = ("wait", "share_form", "copy_starter")
SYSTEM_ACTION = "Execução de atividade de sistema"  # o único botão da atividade de sistema, como nos reais
EXEC_STARTER, EXEC_TEAM = "4", "1"  # executor = iniciador do workflow | equipe
EXEC_MANAGER = "13"  # executor = gestor do iniciador (visto em processo real; não testado em execução)
# escalonamento por prazo (gn_deadline): unidade do SE (fgdurationunit) e minutos por unidade; minutos e horas vão
# em hhh:mm (unidade 1, qtduration também em minutos), dia e semana corridos como o SE conta (094: 3 dias = 4320)
AFTER_UNITS = {"m": ("1", 1), "h": ("1", 60), "d": ("2", 1440), "w": ("3", 10080)}
AFTER_KEYS = {"minutes": "m", "hours": "h", "days": "d", "weeks": "w"}
AFTER_MAX = {"1": 59999, "2": 3600 * 1440, "3": 514 * 10080}  # 999:59, 3600 dias e 514 semanas (limites da tela)
_AFTER = re.compile(r"(\d+(?:\.\d+)?)\s*([mhdw])")
# quem o escalonamento avisa (deadlineNotifyList.fgnotifiedtype) ou passa a executar (fgnewexecutertype)
WHO = {"iniciador": "7", "gestor do iniciador": "8", "gestor do executor": "9"}
WHO_TEAM, WHO_USER = "5", "1"


class Plan(NamedTuple):
    names: list  # nomes das etapas, na ordem da lista
    steps: list  # [(etapa, saídas)]: botões, ramos da decisão ou o destino da mensagem
    notify: dict  # etapa (atividade) -> (eventos, campos de alerta)
    escalate: dict  # etapa (atividade) -> escalonamentos validados (escalate)
    security: dict
    instances: str
    mail: dict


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


def executor(ex, where: str) -> tuple:
    """Executor de uma etapa -> (quem grava: "iniciador" | "gestor" | {"team": ...}, campo com a matrícula ou None).
    Com campo, a etapa vai para a matrícula do campo e quem grava é a reserva (fallback, padrão: o iniciador)."""
    field = None
    if isinstance(ex, dict) and ex.get("field"):
        field, ex = ex["field"], ex.get("fallback") or "iniciador"
    if ex not in ("iniciador", "gestor") and not (isinstance(ex, dict) and isinstance(ex.get("team"), str) and ex["team"]):
        raise ValueError(f"{where}: executor deve ser 'iniciador', 'gestor', {{'team': '<equipe>'}} ou "
                         "{'field': '<campo com a matrícula>', 'fallback': ...}")
    return ex, field


def new_team(tpl: dict, cd: str, t: dict) -> dict:
    """Equipe {"team": id, "name": ...} no teamList, copiada de outra; o import liga ao cdteam real pelo idteam."""
    return {**copy.deepcopy(tpl), "cdteam": cd, "idteam": t["team"], "nmteam": t.get("name") or t["team"],
            "oidpermission": None, "cdmapping": None}


def _after(a, what: str) -> dict:
    """Tempo do escalonamento: '30m', '4h', '2d', '1w' ou {"minutes"|"hours"|"days"|"weeks": n}."""
    m = _AFTER.fullmatch(a.strip()) if isinstance(a, str) else None
    if m:
        n, u = float(m.group(1)), m.group(2)
    elif (isinstance(a, dict) and len(a) == 1 and set(a) <= set(AFTER_KEYS)
          and isinstance(next(iter(a.values())), (int, float)) and not isinstance(next(iter(a.values())), bool)):
        (k, n), = a.items()
        u = AFTER_KEYS[k]
    else:
        raise ValueError(f"{what}: '30m', '4h', '2d', '1w' ou {{'hours': n}} (mínimo 15 minutos)")
    unit, per = AFTER_UNITS[u]
    minutes = n * per
    if minutes != int(minutes) or (unit != "1" and n != int(n)):
        raise ValueError(f"{what}: {a!r} precisa dar minutos inteiros (dias e semanas inteiros; use horas)")
    if minutes < 15:
        raise ValueError(f"{what}: o SE agenda o escalonamento com no mínimo 15 minutos")
    if minutes > AFTER_MAX[unit]:
        raise ValueError(f"{what}: no máximo 999:59 em horas, 3600 dias ou 514 semanas")
    return {"minutes": int(minutes), "unit": unit, "qty": str(int(minutes) if unit == "1" else int(n))}


def after_text(unit, qty, minutes) -> str:
    """Tempo de um escalonamento como o SE mostra: '4 h 30 min', '2 dia(s)', '1 semana(s)'."""
    names = {"2": "dia(s)", "3": "semana(s)", "4": "mês(es)"}
    if str(unit) in names:
        return f"{qty} {names[str(unit)]}"
    h, m = divmod(int(float(minutes or 0)), 60)
    return " ".join([f"{h} h"] * bool(h) + [f"{m} min"] * bool(m)) or "0 min"


def _who(x, what: str) -> tuple:
    """Quem o escalonamento avisa ou passa a executar -> (código do SE, {"team"} | {"user"} | None)."""
    if isinstance(x, str) and x in WHO:
        return WHO[x], None
    if isinstance(x, dict) and set(x) <= {"team", "name"} and isinstance(x.get("team"), str) and x["team"]:
        return WHO_TEAM, x
    if isinstance(x, dict) and set(x) == {"user"} and isinstance(x["user"], str) and x["user"].strip():
        return WHO_USER, x
    raise ValueError(f"{what}: {x!r} inválido; use 'iniciador', 'gestor do iniciador', 'gestor do executor', "
                     "{'team': '<equipe>'} ou {'user': '<matrícula>'}")


def escalate(step: dict) -> list[dict]:
    """Escalonamentos por prazo da etapa ("escalate": [{"after": "4h", "notify": [quem], "reassign": quem}]), contados
    a partir de quando a etapa chega: avisam (notify) e/ou passam a etapa para outro executor (reassign)."""
    items, where = step.get("escalate"), f"etapa '{step['name']}': escalate"
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError(f"{where}: lista de {{'after': '4h', 'notify': [...], 'reassign': ...}} ([] tira)")
    out = []
    for i, e in enumerate(items):
        w = f"{where}[{i}]"
        if not isinstance(e, dict) or "after" not in e or set(e) - {"after", "notify", "reassign"}:
            raise ValueError(f"{w}: {{'after': '4h', 'notify': [quem avisar], 'reassign': novo executor}}")
        notify = e.get("notify") or []
        if not isinstance(notify, list):
            raise ValueError(f"{w}.notify: lista de quem avisar")
        if not notify and e.get("reassign") is None:
            raise ValueError(f"{w}: informe 'notify' (quem avisar) e/ou 'reassign' (novo executor)")
        out.append({**_after(e["after"], f"{w}.after"), "notify": [_who(x, f"{w}.notify") for x in notify],
                    "reassign": None if e.get("reassign") is None else _who(e["reassign"], f"{w}.reassign")})
    return out


def new_user(cd: str, matricula: str) -> dict:
    """Usuário {"user": matrícula} no userList; o import liga ao cduser real pela matrícula (iduser): com o login ele
    para pedindo o mapeamento do usuário."""
    return {"cduser": cd, "iduser": matricula, "nmuser": matricula}


def deadlines(cdstruct: str, esc: list[dict], nid, team, user) -> tuple[dict, list, dict]:
    """Registros do escalonamento de uma etapa: (deadlineList, structDeadlineList, deadlineNotifyList), com códigos
    temporários de nid() e identificador 00001.. na etapa; team({"team": ...}) e user(matrícula) devolvem o registro do
    teamList / userList (criado se preciso)."""
    lists, rows, notify = {}, [], {}

    def ref(code, who) -> dict:
        return {"cdteam": team(who)["cdteam"] if code == WHO_TEAM else None,
                "cduser": user(who["user"])["cduser"] if code == WHO_USER else None}
    for i, e in enumerate(esc, 1):
        cd = nid()
        code, who = e["reassign"] or (None, None)
        r, when = ref(code, who), after_text(e["unit"], e["qty"], e["minutes"])
        lists[cd] = {"nmdeadline": f"Escalonamento após {when}", "cddepartment": None, "cddeadlinetemp": None,
                     "qtduration": e["qty"], "cdprocessuser": None, "cdoccurrenceuser": None,
                     "qtminutes": str(e["minutes"]), "fgnewexecutertype": code, "cdoccurclassif": None, "cduser": r["cduser"], "iddeadline": f"{i:05d}",
                     "fgenabled": None, "fgdurationunit": e["unit"], "cdrole": None, "cdprocess": None,
                     "cdisosystem": "104", "cdteam": r["cdteam"], "cdposition": None, "cddeadline": cd}
        rows.append({**r, "cdstruct": cdstruct, "cddeadline": cd})  # o SE repete aqui a equipe/usuário do reassign
        for k, (c, w) in enumerate(e["notify"], 1):
            r = ref(c, w)
            notify.setdefault(cd, {})[str(k)] = {
                "fgpermission": "1", "cdrole": None, "cdnotification": str(k), "cddepartment": None,
                "fgnotifiedtype": c, "cdteam": r["cdteam"], "cduser": r["cduser"], "nrsequence": str(k),
                "cdposition": None, "cddeadline": cd}
    return lists, rows, notify


def plan(steps: list[dict], security: dict | None, process_mail: dict | None) -> Plan:
    """Valida as etapas (nomes, destinos, caminhos, laços), avisos, segurança e e-mails do processo."""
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
    if "subprocess" in steps[0]:
        raise ValueError("o processo precisa começar por uma etapa de pessoa, não por um subprocesso")
    if "system" in steps[0]:
        raise ValueError("o processo precisa começar por uma etapa de pessoa, não por uma atividade de sistema")
    out = []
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
        elif "subprocess" in s:
            if (set(s) - {"name", "subprocess", "to", *SUBPROCESS_FLAGS} or not isinstance(s["subprocess"], str)
                    or not s["subprocess"].strip() or not all(isinstance(s.get(k, True), bool) for k in SUBPROCESS_FLAGS)
                    or not isinstance(s.get("to", nxt), str)):
                raise ValueError(f"subprocesso '{s['name']}': {{'subprocess': '<identificador do processo filho>', "
                                 "'wait': bool, 'share_form': bool, 'copy_starter': bool, 'to': '<próxima>'} "
                                 "(sem actions, executor, prazo ou avisos: a etapa só inicia o filho)")
            outs = [{"to": s.get("to", nxt)}]
        elif "system" in s:
            sy = s["system"]
            if (set(s) - {"name", "system", "on_error", "to"} or not isinstance(sy, dict)
                    or set(sy) - {"source", "send", "receive"} or not isinstance(sy.get("source"), str)
                    or not sy["source"].strip() or not isinstance(sy.get("send", {}), dict)
                    or not isinstance(sy.get("receive", {}), dict) or not isinstance(s.get("on_error", ""), str)
                    or not isinstance(s.get("to", nxt), str)):
                raise ValueError(f"atividade de sistema '{s['name']}': {{'system': {{'source': '<fonte REST>', 'send': "
                                 "{'<parâmetro>': '<campo>' | {'value': <fixo>}}, 'receive': {'<parâmetro>': '<campo>'}}, "
                                 "'on_error': '<etapa de pessoa>', 'to': '<próxima>'} (sem actions, executor, prazo ou avisos)")
            outs = [{"name": SYSTEM_ACTION, "to": s.get("to", nxt)}]
            if s.get("on_error"):  # caminho de exceção: a chamada falhou (HTTP de erro, tempo esgotado)
                outs.append({"to": s["on_error"], "error": True})
        else:
            outs = s.get("actions") or [{"name": "Avançar", "to": nxt}]
        for a in outs:
            if a["to"] not in names and a["to"] not in _END_STATUS:
                raise ValueError(f"'{s['name']}': destino '{a['to']}' não existe")
        out.append((s, outs))
    nexts = {s["name"]: [o["to"] for o in outs] for s, outs in out}
    seen, todo = set(), [names[0]]
    while todo:
        n = todo.pop()
        if n in seen or n not in nexts:
            continue
        seen.add(n)
        todo += nexts[n]
    if lost := [n for n in names if n not in seen]:
        raise ValueError(f"nenhum caminho leva a: {', '.join(lost)} (aponte uma ação ou ramo para elas)")
    auto = {s["name"] for s, _ in out if "decision" in s or "message" in s or "system" in s
            or ("subprocess" in s and not s.get("wait", True))}
    human = {s["name"] for s, _ in out if s["name"] not in auto and "subprocess" not in s}
    if bad := [(s["name"], s["on_error"]) for s, _ in out if "system" in s and s.get("on_error") and s["on_error"] not in human]:
        raise ValueError(f"on_error leva a uma etapa de pessoa (o erro precisa de alguém para tratar): {bad}")

    def loops(n, path):  # decisões, mensagens e subprocessos sem espera em laço sem etapa humana giram sem parar
        if n in path:
            raise ValueError(f"laço sem etapa de pessoa: {' → '.join([*path[path.index(n):], n])}")
        for m in nexts.get(n, []):
            if m in auto:
                loops(m, [*path, n])
    for n in names:
        if n in auto:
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
    acts = [s for s in steps if "decision" not in s and "message" not in s and "subprocess" not in s]  # e sistema
    if odd := [s["name"] for s in steps if s not in acts and "escalate" in s]:
        raise ValueError(f"escalate vale só em etapa de pessoa (atividade), não em decisão ou mensagem: {odd}")
    notify = {s["name"]: _notify(s) for s in acts}
    return Plan(names, out, notify, {s["name"]: escalate(s) for s in acts}, sec, instances, mail)
