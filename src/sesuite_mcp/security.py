"""Lista de segurança do processo: quem inicia e vê as instâncias e quem acessa o processo.

É a tela "Segurança do processo" do cadastro (PM022), que grava na hora, sem revisão. O SE guarda duas listas,
cada linha com um tipo de acesso (equipe, usuário, todos, iniciador...) e um perfil de permissão; a mesma equipe
pode ter várias linhas e vale a união dos perfis.
- instância ("controls"): iniciar, visualizar, alterar, excluir, cancelar, suspender, reativar. Quem inicia o
  processo é quem tem "iniciar" aqui (verificado: sem ele o processo some da lista de processos iniciáveis);
- processo ("process"): visualizar, alterar, excluir, incluir, conhecimento, revisar, imprimir, cancelar,
  salvar_localmente (acesso ao cadastro do processo em si, não às instâncias).
Os controles pedidos viram o perfil com exatamente esses controles ou a união de perfis contidos neles.
"""
import html
import re
from urllib.parse import quote

from .api import SEError
from .browser import Session
from .workflow import _machete, legacy_prefix, process_info

_GAC = "generic/gn_access_control/1.0/"
_OBJ = {"instance": "101201448", "process": "101100377"}
_CTRL = {"instance": {1: "iniciar", 2: "alterar", 3: "excluir", 6: "visualizar", 12: "cancelar", 22: "suspender",
                      23: "reativar"},
         "process": {1: "incluir", 2: "alterar", 3: "excluir", 6: "visualizar", 7: "conhecimento", 8: "revisar",
                     11: "imprimir", 12: "cancelar", 13: "salvar_localmente"}}
_ALIAS = {"instance": {"incluir": "iniciar", "instanciar": "iniciar", "editar": "alterar"},
          "process": {"editar": "alterar", "salvar": "salvar_localmente"}}
_LISTS = {"controls": "instance", "process": "process"}
_WHO = {"team": 1, "user": 5, "all": 6, "starter": 30, "starter_leader": 31}  # tipos de acesso que dá para gravar
_TYPES = {v: k for k, v in _WHO.items()}
_READONLY = {"type", "name", "profiles"}  # vêm de process_security; ignorados na gravação
_ROW = re.compile(r'<tr class="[^"]*"[^>]*\bvalue="([^"]*)"[^>]*>(.*?)</tr>', re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def _text(cell: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", cell)).split("  ")[0].strip()


async def _screen(s: Session, cdproc: int, edit: bool = True) -> dict:
    """Tela de segurança (editável, como no PM022): herança do tipo e as duas listas, com token e código de cada."""
    pre = await legacy_prefix(s)
    page = (await s.request("GET", f"{pre}pmapping/pm_activity/process_security_frame.php?cdprocess={cdproc}"
                                   + ("" if edit else "&view=1")))["body"]
    if edit and "readSecurity = false" not in page:
        raise SEError("a tela de segurança do processo veio só para leitura (sem permissão de alterar o processo?)")
    inherit = re.search(r'<input name="fgusetypeaccess" [^>]*>', page)
    out = {"inherit_type": bool(inherit and "checked" in inherit.group(0)), "lists": {}}
    for kind, frame in (("process", "Process"), ("instance", "Instance")):
        src = re.search(rf'id="frameSecurity{frame}" src="https?://[^/]+([^"]+)"', page)
        if not src:
            raise SEError("a tela de segurança do processo não tem o formato esperado (versão do SE diferente?)")
        out["lists"][kind] = await _list(s, html.unescape(src.group(1)))
    return out


async def _list(s: Session, src: str) -> dict:
    body = (await s.request("GET", src))["body"]
    zoom = re.search(r"profile_access_control_zoom\.php\?ZOOM=([A-Za-z0-9=]+)", body)
    sec = re.search(r'const cdsecurity = parseInt\("(\d+)"\)', body)
    if not (zoom and sec):
        raise SEError("a lista de segurança não tem o formato esperado (versão do SE diferente?)")
    rows = []
    for value, row in _ROW.findall(body):
        cells = _CELL.findall(row)
        if len(cells) < 4:
            continue
        kind = re.search(r'title="([^"]*)"', cells[1])
        tip = re.search(r"showTooltip\((\d+)", row)
        fgtype, cdprofile = (int(x) for x in value.split(";")[1:3])
        name = _text(cells[2])
        rows.append({"codes": value, "fgaccesstype": fgtype, "cdprofile": int(tip.group(1)) if tip else cdprofile,
                     "ident": name.upper() if fgtype in (1, 5) else "",  # equipe/usuário: "ID - Nome", como na busca
                     "type": html.unescape(kind.group(1)) if kind else "", "name": name, "profile": _text(cells[3])})
    shown = re.search(r"numberRecordsDisplayed: parseInt\('(\d+)'\)", body)
    if shown and int(shown.group(1)) >= 100:  # shortcut: lê só a 1ª página (100 linhas); paginar se aparecer
        raise SEError("a lista de segurança tem 100 linhas ou mais; leitura paginada não implementada")
    return {"src": src, "zoom": zoom.group(1), "cdsecurity": sec.group(1), "rows": rows}


async def _profiles(s: Session, kind: str, zoom: str) -> dict[int, dict]:
    """Perfis que a lista oferece, com os controles marcados no objeto da lista (cache na sessão)."""
    cache = s.__dict__.setdefault("_sec_profiles", {})
    if kind in cache:
        return cache[kind]
    pre = await legacy_prefix(s)
    page = (await s.request("GET", f"{pre}{_GAC}profile_access_control_zoom.php?ZOOM={zoom}&action=1"))["body"]
    sel = re.search(r'<select name="idprofile".*?</select>', page, re.S)
    out = {}
    for cd, label in re.findall(r'<option value="(\d+);([^"]*)"', sel.group(0) if sel else ""):
        data = (await s.request("POST", f"{pre}generic/profile_permission/profile_permission_data.php", form={
            "action": "2", "view": "1", "module": "PROCESS", "cdprofilepermission": cd}))["body"]
        on = re.findall(rf'<input name="controlList\[(\d+)\]" id="{_OBJ[kind]}-\1"[^>]*checked', data)
        out[int(cd)] = {"label": html.unescape(label),
                        "controls": sorted(_CTRL[kind].get(int(c), f"controle {c}") for c in on)}
    if not out:
        raise SEError("o SE não ofereceu perfis de permissão para a lista de segurança")
    cache[kind] = out
    return out


async def process_security(s: Session, identifier: str) -> dict:
    """Lista de segurança do processo, no formato aceito por set_process_security (mais tipo, nome e perfis)."""
    info = await process_info(s, identifier)
    scr = await _screen(s, info["cdactivity"], edit=False)
    entries, untouched = await _entries(s, scr)
    out = {"process": identifier, "cdproc": info["cdactivity"], "inherit_type": scr["inherit_type"],
           "entries": entries, "untouched": untouched}
    if untouched:
        out["warning"] = ("as linhas de 'untouched' (tipo de acesso que o MCP não grava, como área ou cargo, ou perfil "
                          "com controles que ele não conhece) ficam fora de 'entries'; set_process_security não mexe nelas")
    return out


def _known(row: dict, profiles: dict, kind: str) -> bool:
    """Linha que set_process_security sabe regravar: tipo de acesso gravável e perfil só com controles conhecidos."""
    ctrls = profiles.get(row["cdprofile"], {}).get("controls")
    return row["fgaccesstype"] in _TYPES and bool(ctrls) and set(ctrls) <= set(_CTRL[kind].values())


async def _entries(s: Session, scr: dict) -> tuple[list[dict], list[dict]]:
    entries, untouched = {}, []
    for key, kind in _LISTS.items():
        lst = scr["lists"][kind]
        profiles = await _profiles(s, kind, lst["zoom"])
        for r in lst["rows"]:
            if not _known(r, profiles, kind):
                untouched.append({"list": key, "type": r["type"], "name": r["name"], "profile": r["profile"]})
                continue
            who = _TYPES[r["fgaccesstype"]]
            e = entries.setdefault((r["fgaccesstype"], r["name"]), {
                who: r["name"].split(" - ")[0] if who == "team" else r["name"].split(" - ", 1)[-1]
                if who == "user" else True, "type": r["type"], "name": r["name"], "profiles": {}})
            e[key] = sorted(set(e.get(key, [])) | set(profiles[r["cdprofile"]]["controls"]))
            e["profiles"].setdefault(key, []).append(r["profile"])
    return list(entries.values()), untouched


def _parse(entries) -> list[dict]:
    """Valida as entradas declarativas; devolve tipo de acesso, quem e controles por lista."""
    if not isinstance(entries, list) or not entries:
        raise ValueError("entries: informe uma lista com pelo menos uma entrada")
    out, seen = [], set()
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            raise ValueError(f"entrada {i}: use um objeto, ex. {{'team': 'EQUIPE', 'controls': ['iniciar']}}")
        extra = set(e) - set(_WHO) - set(_LISTS) - _READONLY
        if extra:
            raise ValueError(f"entrada {i}: chave desconhecida {sorted(extra)}; use uma de {sorted(_WHO)} e "
                             f"'controls' (instância) e/ou 'process' (processo)")
        who = [k for k in _WHO if k in e]
        if len(who) != 1:
            raise ValueError(f"entrada {i}: informe exatamente um de {sorted(_WHO)}")
        k, v = who[0], e[who[0]]
        if k in ("team", "user"):
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"entrada {i}: '{k}' precisa ser o identificador (equipe) ou nome (usuário)")
        elif v is not True:  # "todos" só quando pedido explicitamente
            raise ValueError(f"entrada {i}: '{k}' só aceita true")
        item = {"fgaccesstype": _WHO[k], "who": v.strip() if isinstance(v, str) else "", "label": f"{k}={v}"}
        for key, kind in _LISTS.items():
            if key not in e:
                continue
            ctrls = e[key]
            if not isinstance(ctrls, list) or not ctrls or not all(isinstance(c, str) for c in ctrls):
                raise ValueError(f"entrada {i}: '{key}' precisa ser uma lista de controles")
            names = {_ALIAS[kind].get(c.strip().lower(), c.strip().lower()) for c in ctrls}
            bad = names - set(_CTRL[kind].values())
            if bad:
                raise ValueError(f"entrada {i}: controle desconhecido em '{key}': {sorted(bad)}; "
                                 f"válidos: {sorted(_CTRL[kind].values())}")
            item[kind] = names
        if not any(kind in item for kind in _LISTS.values()):
            raise ValueError(f"entrada {i}: informe 'controls' (instância) e/ou 'process' (processo)")
        if k in ("starter", "starter_leader") and "process" in item:
            raise ValueError(f"entrada {i}: '{k}' só existe na lista de instância ('controls')")
        key = (item["fgaccesstype"], item["who"].lower())
        if key in seen:
            raise ValueError(f"entrada {i}: '{item['label']}' repetido; junte os controles numa entrada só")
        seen.add(key)
        out.append(item)
    return out


def _cover(profiles: dict, want: set, label: str) -> list[int]:
    """Perfis cuja união dá exatamente os controles pedidos (o de nome padrão primeiro, o maior primeiro)."""
    def rank(cd):
        p = profiles[cd]["label"]
        return -len(profiles[cd]["controls"]), not p.startswith(("Instance", "Process")) or "Exception" in p, cd
    chosen, got = [], set()
    for cd in sorted((cd for cd, p in profiles.items() if p["controls"] and set(p["controls"]) <= want), key=rank):
        if set(profiles[cd]["controls"]) - got:
            chosen.append(cd)
            got |= set(profiles[cd]["controls"])
    if got != want:
        raise SEError(f"{label}: nenhum perfil de permissão do SE cobre exatamente {sorted(want)}; perfis: "
                      + "; ".join(f"{p['label']} {p['controls']}" for p in profiles.values()))
    return chosen


async def _resolve(s: Session, lst: dict, item: dict) -> tuple[str, str]:
    """Código e nome exibido do 'quem', pela mesma busca da tela (equipe pelo identificador, usuário pelo nome)."""
    t = item["fgaccesstype"]
    if t not in (1, 5):
        return str(t), ""  # tipos sem "quem": a tela manda o próprio tipo no lugar do código
    q = {"nmarea": "", "nmcargo": "", "nmuser": quote(item["who"]) if t == 5 else "",
         "nmteam": quote(item["who"]) if t == 1 else ""}
    pre = await legacy_prefix(s)
    r = await s.request("POST", f"{pre}{_GAC}profile_access_control_zoom_list.php?ZOOM={lst['zoom']}&action=1"
                                f"&typeSearch={t}" + "".join(f"&{k}={v}" for k, v in q.items()) + "&codigo=&pesq=1",
                        form={"codigo": "", "TypeSearch": str(t), "fgAccessType": str(t), "permission": "1"})
    found = []
    for value, row in _ROW.findall(r["body"]):
        cells = [_text(c) for c in _CELL.findall(row)]
        if len(cells) < (2 if t == 1 else 3):
            continue
        if t == 1 and cells[1].split(" - ")[0].upper() == item["who"].upper():
            found.append((value, cells[1].upper()))
        elif t == 5 and item["who"].upper() in (cells[1].upper(), cells[2].upper()):
            found.append((value, f"{cells[1]} - {cells[2]}".upper()))
    if len(found) != 1:
        what = "equipe" if t == 1 else "usuário"
        raise SEError(f"{what} '{item['who']}': {'nenhum' if not found else 'mais de um'} resultado na busca do SE")
    return found[0]


async def _add(s: Session, lst: dict, fgaccesstype: int, codigo: str, cdprofile: int, label: str) -> None:
    """O mesmo que Incluir > tipo, quem e perfil > Salvar e sair, na lista."""
    pre = await legacy_prefix(s)
    # sic: a tela monta "cdsecurity=<n>typeSearch=<t>" sem "&"
    url = (f"{pre}{_GAC}profile_access_control_action.php?ZOOM={lst['zoom']}&oldCode=0&cdsecurity={lst['cdsecurity']}"
           f"typeSearch={fgaccesstype}&type=3&fgsubdept=2&action=1&caption=Sele%C3%A7%C3%A3o+de+registro")
    r = await s.request("POST", url, form={
        "codigo": codigo.replace(";", "-"), "gridType": "", "TypeSearch": str(fgaccesstype), "params": "",
        "permission": "1", "fgAccessType": str(fgaccesstype), "cdprofilepermission": str(cdprofile),
        "idprofile": f"{cdprofile};{label}", "user": "", "area": "", "func": "", "team": "", "elms_filters": "",
        "elms_allfilters": ""})
    if r["status"] != 200:
        raise SEError(f"o SE recusou incluir na lista de segurança: HTTP {r['status']}")


async def _delete(s: Session, lst: dict, row: dict) -> None:
    """O mesmo que selecionar a linha > Excluir na lista (a rota exclui na hora, por GET)."""
    pre = await legacy_prefix(s)
    r = await s.request("GET", f"{pre}{_GAC}profile_access_control_action.php?ZOOM={lst['zoom']}&codes={row['codes']}"
                               f"&cdsecuritydef={row['codes'].split(';')[0]}&cdsecurity={lst['cdsecurity']}&action=3"
                               f"&referrerback={quote(lst['src'], safe='')}")
    if r["status"] != 200:
        raise SEError(f"o SE recusou excluir da lista de segurança: HTTP {r['status']}")


async def set_process_security(s: Session, identifier: str, entries: list[dict], allow_lockout: bool = False) -> dict:
    """Troca a lista de segurança do processo pelas entradas (vale na hora, para o processo e novas instâncias).

    entries: [{"team": "EQUIPE", "controls": ["iniciar", "visualizar"], "process": ["visualizar"]},
              {"starter": true, "controls": ["visualizar"]}]. Quem: team (identificador), user (nome), all (todos,
    só com true explícito), starter (iniciador), starter_leader (líder do iniciador). Cada lista só é trocada se
    alguma entrada a mencionar: sem nenhum "process", a lista do processo fica como está (idem "controls").
    Se o processo herda a segurança do tipo, a herança é desligada antes (a lista passa a ser do processo).
    Linhas que process_security deixa em "untouched" ficam como estão. Trocar a lista "process" sem nenhuma entrada
    com "alterar" tiraria de todos (inclusive do administrador) o acesso de alterar o processo e a segurança: só com
    allow_lockout=True.
    """
    items = _parse(entries)
    if not allow_lockout and any("process" in it for it in items) and \
            not any("alterar" in it.get("process", ()) for it in items):
        raise ValueError("a lista 'process' ficaria sem nenhuma entrada com 'alterar' e ninguém mais alteraria o processo "
                         "nem a segurança; inclua a equipe de quem administra com 'alterar' em 'process' ou, se for "
                         "isso mesmo, passe allow_lockout=True")
    info = await process_info(s, identifier)
    cd = info["cdactivity"]
    scr = await _screen(s, cd)
    plans = {}  # resolve equipes, usuários e perfis antes de gravar qualquer coisa
    for kind in (k for k in _LISTS.values() if any(k in it for it in items)):
        lst = scr["lists"][kind]
        profiles = await _profiles(s, kind, lst["zoom"])
        want = {}
        for it in (it for it in items if kind in it):
            code, ident = await _resolve(s, lst, it)
            for cdp in _cover(profiles, it[kind], it["label"]):
                want[(it["fgaccesstype"], ident, cdp)] = code
        plans[kind] = profiles, want
    inherited = scr["inherit_type"]
    if inherited:
        pre = await legacy_prefix(s)
        r = await s.request("POST", f"{pre}pmapping/rest/security/changeInheritTypeSecurity.php",
                            form={"cdProcess": str(cd), "inheritTypeSecurity": "false", "view": "2"})
        scr = await _screen(s, cd)
        if r["status"] != 200 or scr["inherit_type"]:
            raise SEError(f"o SE não desligou a herança da segurança do tipo (bloqueada no tipo de processo?): "
                          f"HTTP {r['status']} {r['body'][:200]}")
    for kind, (profiles, want) in plans.items():
        lst = scr["lists"][kind]
        have = [((r["fgaccesstype"], r["ident"], r["cdprofile"]), r) for r in lst["rows"] if _known(r, profiles, kind)]
        for key, code in want.items():  # inclui antes de excluir: a lista nunca fica vazia no meio
            if key not in {k for k, _ in have}:
                await _add(s, lst, key[0], code, key[2], profiles[key[2]]["label"])
        for key, row in have:
            if key not in want:
                await _delete(s, lst, row)
        now = {(r["fgaccesstype"], r["ident"], r["cdprofile"]) for r in (await _list(s, lst["src"]))["rows"]
               if _known(r, profiles, kind)}
        if now != set(want):
            raise SEError(f"a lista de {'instância' if kind == 'instance' else 'processo'} não ficou como pedido; "
                          f"faltam {sorted(set(want) - now)}, sobram {sorted(now - set(want))}")
    cards = await _machete(s, "workflow/workflow-initializer/process/cards/search",
                           {"filters": [], "columns": ["code", "idText"], "offset": 0, "pageSize": 5000})
    return {**await process_security(s, identifier), "inherit_type_removed": inherited,
            "startable_by_me": any(c.get("code") == cd for c in cards.get("results", []))}


async def modeling_menus(s: Session) -> dict:
    """Telas de cadastro que o perfil de acesso do usuário libera (o mesmo menu que o workspace carrega).

    Sem PM022 o usuário não cria, importa nem modela processos; sem FO005, formulários. Ter a tela não garante a
    operação "Incluir" do perfil de acesso, que o SE só confere ao gravar."""
    r = await s.request("POST", "/softexpert/json/WorkspaceMenuLogic/getMenusWorkspace")
    if r["status"] != 200 or '"oid"' not in r["body"]:
        raise SEError(f"menus do usuário: HTTP {r['status']}")
    found = set(re.findall(r'"nmShortCut"\s*:\s*"(PM022|FO005)"', r["body"]))
    return {"process_modeling": "PM022" in found, "form_modeling": "FO005" in found}
