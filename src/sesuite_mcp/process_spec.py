"""Especificação de processo (etapas, destinos, prazos, avisos, executor, segurança): validação e plano, antes de
desenhar; vale para o gerador (process_builder) e para o patch (process_patch)."""
import copy
from typing import NamedTuple

FINISHED, CANCELED = "@finalizado", "@cancelado"
_END_STATUS = {FINISHED: r"finaliz|conclu|encerr", CANCELED: r"cancel"}
# eventos (pmnotifyassocctrl.cdaccessrolefield) da atividade: início, término, alerta de vencimento e de atraso;
# 5 = destinatário do e-mail do evento de mensagem
ON_START, ON_FINISH, ON_DUE, ON_LATE, ON_MESSAGE = "1", "2", "3", "4", "5"
PROCESS_MAIL = {"start": "fgmailstartmanager", "finish": "fgmailfinishuser", "cancel": "fgmailcancel"}
SECURITY_KEYS = {"manager", "owner", "inherit_type", "instances"}
EXEC_STARTER, EXEC_TEAM = "4", "1"  # executor = iniciador do workflow | equipe
EXEC_MANAGER = "13"  # executor = gestor do iniciador (visto em processo real; não testado em execução)


class Plan(NamedTuple):
    names: list  # nomes das etapas, na ordem da lista
    steps: list  # [(etapa, saídas)]: botões, ramos da decisão ou o destino da mensagem
    notify: dict  # etapa (atividade) -> (eventos, campos de alerta)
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
    auto = {s["name"] for s, _ in out if "decision" in s or "message" in s}

    def loops(n, path):  # decisões e mensagens em laço sem etapa humana giram sem parar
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
    notify = {s["name"]: _notify(s) for s in steps if "decision" not in s and "message" not in s}
    return Plan(names, out, notify, sec, instances, mail)
