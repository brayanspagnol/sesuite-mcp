"""Regras de formulário (fórmulas do SE): geradas a partir de uma descrição declarativa ou escritas à mão,
compiladas e salvas pelo próprio editor do SE Suite.

O texto da regra é enviado ao compilador do servidor do SE e gravado pelas mesmas requisições do botão Salvar
do editor. Assim a regra fica idêntica à criada à mão, inclusive a tradução de identificadores de campo para os
códigos internos.

Cada evento (ao carregar, ao salvar, ao alterar um campo, clique em um botão) guarda uma única fórmula; por
isso as regras declarativas do mesmo evento são juntadas em uma fórmula só.
"""
import json
import re
import urllib.parse as up
from pathlib import Path

from . import api
from .api import SEError
from .browser import Session
from .formats import seform
from .workflow import legacy_prefix

EVENTS = {"carregar": 5, "alterar": 2, "clique": 4, "salvar": 6}
CHANGE_EVENT = {seform.CHECKBOX: 4, seform.RADIO: 4, seform.SELECT: 3, "18": 3, "19": 3}  # caixa de seleção e opção usam clique; listas, "ao selecionar"
FIELD_OPS = ("enable", "disable", "require", "optional", "show", "hide", "clear")
# operações de ACAOGRUPO/ACAOITEMGRAFICO: o compilador do servidor só aceita os nomes (número vira vazio)
GROUP_OPS = {"enable": "Habilitar", "disable": "Desabilitar", "require": "Requerido", "optional": "Não requerido",
             "show": "Exibir", "hide": "Ocultar", "clear": "Limpar"}
GRAPHIC_OPS = {k: GROUP_OPS[k] for k in ("enable", "disable", "show", "hide")}
SOURCES = {  # valores do contexto do workflow; o compilador do servidor só aceita o nome da opção, não o número
    "usuario": "USUARIOLOGADO('Nome')", "usuario_login": "USUARIOLOGADO('Login')",
    "usuario_matricula": "USUARIOLOGADO('Matrícula')", "iniciador_matricula": "INICIADOR('Matrícula')",
    "iniciador": "INICIADOR('Nome')", "iniciador_login": "INICIADOR('Login')",
    "etapa": "ATIVIDADE('Identificador')", "etapa_nome": "ATIVIDADE('Nome')",
    "instancia": "IDENTIFICADORSESUITE()", "titulo": "TITULOPROCESSO()", "hoje": "HOJE()",
}
OPTION_NAMES = {"ATIVIDADE": ("Identificador", "Nome"), "USUARIOLOGADO": ("Login", "Matrícula", "Nome", "Código"),
                "INICIADOR": ("Login", "Matrícula", "Nome"), "SOLICITANTE": ("Login", "Matrícula", "Nome")}
THEME_CSS = (  # tema dos formulários gerados (ids do form_builder); sem aspas simples e sem quebra de linha, vai num texto
    "<style>fieldset{border:1px solid #d3dde7!important;border-radius:8px;box-shadow:0 1px 3px rgba(16,42,67,.08)}"
    "legend{color:#1f4e79!important;font-weight:bold!important;font-size:12px!important;padding:0 6px}"
    "legend[id^=fieldset_legend_sec]{background:#1f4e79;color:#fff!important;font-size:11px!important;"
    "padding:3px 12px;border-radius:4px;text-transform:uppercase;letter-spacing:.6px}"
    "#fieldset_legend_secCabecalho,#fieldset_legend_secDadosCabecalho{display:none}"
    "#div_secCabecalho fieldset{border-top:4px solid #1f4e79!important}"
    "#div_secDadosCabecalho fieldset{background:#f5f8fb;box-shadow:none}"
    "#div_lblTitulo{color:#102a43!important;font-weight:600}"
    ".divlabel,label.default span{color:#334e68}"
    "input.default,textarea.default{border:1px solid #bccad6!important;border-radius:4px!important}"
    "input[readonly],textarea[readonly],input:disabled,textarea:disabled{background:#eef2f6!important;"
    "color:#243b53!important;border-color:#d9e2ec!important}"
    "#div_status input,input[label=Status],input[label=Situação]{background:#e3effb!important;color:#1f4e79!important;font-weight:bold;text-align:center;"
    "border:1px solid #9fc3e7!important;border-radius:12px!important}"
    "input:focus,textarea:focus,select:focus{border-color:#1f6fb2!important;box-shadow:0 0 0 3px rgba(31,111,178,.18);"
    "outline:none}"
    "button:not(.defaultZoom){background:#1f6fb2!important;color:#fff!important;border:1px solid #185a91!important;"
    "border-radius:4px!important;font-weight:bold;cursor:pointer;box-shadow:0 1px 2px rgba(16,42,67,.2)}"
    "button:not(.defaultZoom) nobr{color:#fff}"
    "button:not(.defaultZoom):hover{background:#2a82cf!important}"
    "button:disabled{opacity:.5;cursor:default}</style>")
CODES = json.loads((Path(__file__).parent / "data" / "formula_codes.json").read_text())


def _items(doc: dict) -> tuple[str, list[dict]]:
    F = doc["form"]
    cols = {a["oidattrmodel"]: a["idname"] for a in F["AttListData"].values()}
    names = {a["oidattrmodel"]: a.get("nmlabel") for a in F["AttListData"].values()}  # rótulo do grupo de opções
    refs = F.get("referenceList") or {}
    refs = {r["oid"]: r.get("idname") for r in (refs.values() if isinstance(refs, dict) else refs)}
    return F["entityList"][F["oidentity"]]["idname"], [
        {"oid": oid, "type": it["fgtype"], "label": it.get("nmlabel"), "id": it.get("idstruct"),
         "column": cols.get(it.get("oidattributemodel") or ""), "value": it.get("nmvalue"),
         "attr_label": names.get(it.get("oidattributemodel") or ""), "readonly": it.get("fgenabled") == "2",
         # lista: relacionamento com a tabela-lista e a coluna exibida (lidos com VALORLISTA)
         "ref": refs.get(it.get("oidreference") or ""), "refcol": cols.get(it.get("oidattmodeltoview") or "")}
        for oid, it in F["itemList"].items()]


def _find(items: list[dict], name: str) -> dict:
    """Item pelo identificador da coluna, identificador do item ou rótulo (nessa ordem); no rótulo, campos
    vencem legendas e seções. As opções de um grupo (rádio) compartilham a coluna e contam como um campo só."""
    norm = lambda t: (t or "").strip().casefold()
    for match in (lambda i: name in (i["column"], i["id"], i["ref"]), lambda i: name in (i["label"], i["attr_label"]),
                  lambda i: norm(name) in (norm(i["label"]), norm(i["attr_label"]))):
        found = [i for i in items if match(i)]
        fields = [i for i in found if i["column"] or i["ref"]]
        found = fields or found
        if found and len({i["column"] or i["oid"] for i in found}) == 1:
            return found[0]
        if found:
            raise ValueError(f"'{name}' é ambíguo ({len(found)} itens); use o identificador da coluna ou da seção")
    raise ValueError(f"'{name}' não existe no formulário")


def _group(items: list[dict], it: dict) -> list[dict]:
    """Todas as opções do grupo de um item de rádio (ou só o próprio item)."""
    if it["type"] != seform.RADIO or not it["column"]:
        return [it]
    return [i for i in items if i["type"] == seform.RADIO and i["column"] == it["column"]]


def _lit(value) -> str:
    s = "true" if value is True else "false" if value is False else str(value)
    if "\n" in s or ("'" in s and '"' in s):
        raise ValueError(f"valor não suportado numa regra (quebra de linha ou aspas simples e duplas): {s!r}")
    return f'"{s}"' if "'" in s else f"'{s}'"


def _acao(ops: dict, fill_cols=(), fill_vals=()) -> str:
    """ACAO(habilitar; desabilitar; obrigatório; opcional; exibir; ocultar; limpar; recarregar; preencher; valores)."""
    args = [f"'{','.join(dict.fromkeys(ops.get(op, [])))}'" for op in FIELD_OPS] + ["''", f"'{','.join(fill_cols)}'"]
    return f"x = ACAO({';'.join([*args, *fill_vals])})"


class _Formula:
    """Monta o texto de uma fórmula: variáveis criadas no início (o SE exige variável inicializada antes do SE
    e valor de preenchimento em variável), blocos SE/SENAO/FIM e RETORNO VERDADEIRO no fim."""

    def __init__(self, table: str, items: list[dict]):
        self.table, self.items, self.pre, self.body, self.vars, self.field = table, items, [], [], {}, None

    def var(self, key, expr: str, prefix: str) -> str:
        if key not in self.vars:
            self.vars[key] = f"{prefix}{len(self.vars) + 1}"
            self.pre.append(f"{self.vars[key]} = {expr}")
        return self.vars[key]

    def column(self, name: str) -> str:
        """Identificador usado nas listas do ACAO: coluna do campo ou relacionamento da lista."""
        it = _find(self.items, name)
        if not (it["column"] or it["ref"]):
            raise ValueError(f"'{name}' não é um campo com coluna na tabela")
        return it["column"] or it["ref"]

    def read(self, name: str) -> str:
        it = _find(self.items, name)
        if it["ref"]:
            return self.var(("lista", it["ref"]), f"VALORLISTA('{self.table}';'{it['ref']}';'{it['refcol']}')", "c")
        col = self.column(name)
        return self.var(("campo", col), f"VALORCAMPO('{self.table}';'{col}')", "c")

    def option(self, name: str, value):
        """Em grupo de opções o SE guarda o número da opção; aceita o texto da opção e converte."""
        it = _find(self.items, name)
        opts = {i["label"]: i["value"] for i in _group(self.items, it) if i["type"] == seform.RADIO}
        return opts.get(value, value) if opts else value

    def value(self, v) -> str:
        if isinstance(v, dict):
            if "field" in v:
                return self.read(v["field"])
            if v.get("from") == "agora":
                return self.now()
            if v.get("from") in SOURCES:
                return self.var(("ctx", v["from"]), SOURCES[v["from"]], "p")
            raise ValueError(f"valor inválido {v}: use texto, {{'field': campo}} ou {{'from': um de {sorted([*SOURCES, 'agora'])}}}")
        return self.var(("lit", str(v)), _lit(v), "p")

    def now(self) -> str:
        """Data e hora atuais em texto ('DD/MM/AAAA hh:mm:ss'), como os formulários reais montam: HOJE() é uma data
        (serve para campo de data, não para texto) e funções não aninham, então dia, mês e ano vão por variáveis."""
        if ("ctx", "agora") not in self.vars:
            d = self.var(("ctx", "hoje"), SOURCES["hoje"], "p")
            day, month, year = (self.var((fn, d), f"{fn}({d})", "p") for fn in ("DIA", "MES", "ANO"))
            for v in (day, month):  # dois dígitos
                self.pre += [f"SE({v} < 10)", f"     {v} = '0' + {v}", "SENAO", "     x = 0", "FIM"]
            hour = self.var(("ctx", "hora"), "HORASERVIDOR()", "p")
            self.var(("ctx", "agora"), f"{day} + '/' + {month} + '/' + {year} + ' ' + {hour}", "p")
        return self.vars[("ctx", "agora")]

    def cond(self, c: dict) -> str:
        if not isinstance(c, dict) or not c:
            raise ValueError(f"condição inválida: {c!r}")
        if "all" in c or "any" in c:
            parts = [self.cond(x) for x in (c.get("all") or c.get("any"))]
            return "(" + (" E " if "all" in c else " OU ").join(parts) + ")"
        if "step" in c:
            steps = c["step"] if isinstance(c["step"], list) else [c["step"]]
            v = self.var(("ctx", "etapa"), SOURCES["etapa"], "p")
            return "(" + " OU ".join(f"{v} = {_lit(s)}" for s in steps) + ")"
        if "field" not in c:
            raise ValueError(f"condição sem 'field', 'step', 'all' ou 'any': {c}")
        v, f = self.read(c["field"]), c["field"]
        lit = lambda x: _lit(self.option(f, x))
        if "equals" in c:
            return f"{v} = {lit(c['equals'])}"
        if "not_equals" in c:
            return f"{v} <> {lit(c['not_equals'])}"
        if "in" in c:
            return "(" + " OU ".join(f"{v} = {lit(x)}" for x in c["in"]) + ")"
        if "not_in" in c:
            return "(" + " E ".join(f"{v} <> {lit(x)}" for x in c["not_in"]) + ")"
        if "empty" in c:
            return f"({v} = NULO OU {v} = '')" if c["empty"] else f"({v} <> NULO E {v} <> '')"
        if "checked" in c:
            return f"{v} = 'true'" if c["checked"] else f"{v} <> 'true'"
        if "before" in c or "after" in c:  # datas: ANTES/DEPOIS(a;b) devolvem VERDADEIRO ou FALSO
            other = c["before"] if "before" in c else c["after"]
            if other != "hoje" and not (isinstance(other, dict) and "field" in other):
                raise ValueError(f"'before'/'after' comparam com \"hoje\" ou {{'field': campo de data}}: {c}")
            fn = "ANTES" if "before" in c else "DEPOIS"
            o = self.value({"from": "hoje"} if other == "hoje" else other)
            return f"({v} <> '' E {self.var((fn, v, o), f'{fn}({v};{o})', 'p')} = VERDADEIRO)"
        if "gt" in c or "lt" in c:  # números: o campo vem como texto
            lim = c["gt"] if "gt" in c else c["lt"]
            if isinstance(lim, bool) or not isinstance(lim, (int, float)):
                raise ValueError(f"'gt'/'lt' comparam com um número: {c}")
            n = self.var(("num", v), f"TEXTOPARANUMERO({v})", "p")
            return f"({v} <> '' E {n} {'>' if 'gt' in c else '<'} {lim})"
        raise ValueError(f"condição do campo '{c['field']}' sem operador "
                         "(equals, not_equals, in, not_in, empty, checked, before, after, gt, lt)")

    def actions(self, a: dict) -> list[str]:
        unknown = set(a) - {*FIELD_OPS, "fill", "fill_once", "append", "text", "alert", "run", "theme"}
        if unknown:
            raise ValueError(f"ação desconhecida: {sorted(unknown)}")
        cols = {op: [] for op in FIELD_OPS}
        groups, graphics, lines = {}, {}, []
        for op in FIELD_OPS:
            for name in ([a[op]] if isinstance(a.get(op), str) else a.get(op) or []):
                it = _find(self.items, name)
                if it["column"] or it["ref"]:
                    col = it["column"] or it["ref"]
                    cols[op].append(col)
                    if op == "hide" and col not in cols["require"]:  # campo oculto e obrigatório trava a etapa
                        cols["optional"].append(col)
                elif it["id"] and it["type"] == seform.PANEL:
                    groups.setdefault(it["id"], set()).update({GROUP_OPS[op], *((GROUP_OPS["optional"],) if op == "hide" else ())})
                    if op in GRAPHIC_OPS:
                        graphics.setdefault(it["id"], set()).add(GRAPHIC_OPS[op])
                elif it["id"] and op in GRAPHIC_OPS:
                    graphics.setdefault(it["id"], set()).add(GRAPHIC_OPS[op])
                else:
                    raise ValueError(f"'{name}' não aceita '{op}' (seções e botões precisam de identificador)")
        # seções antes dos campos: o campo citado vale mais que a seção dele (ex.: seção bloqueada, campo liberado)
        for gid, ops in groups.items():
            lines.append(f"x = ACAOGRUPO('{gid}';'{','.join(sorted(ops, key=list(GROUP_OPS.values()).index))}';'')")
        for gid, ops in graphics.items():
            lines.append(f"x = ACAOITEMGRAFICO('{gid}';'{','.join(sorted(ops, key=list(GROUP_OPS.values()).index))}';'')")
        fill_cols, fill_vals = self.fills(a.get("fill") or {})
        if any(cols.values()) or fill_cols:
            lines.append(_acao(cols, fill_cols, fill_vals))
        for name, v in (a.get("fill_once") or {}).items():  # só se vazio: não sobrescreve o que já foi gravado
            fc, fv = self.fills({name: v})
            lines += [f"SE({self.cond({'field': name, 'empty': True})})", "     " + _acao({}, fc, fv), "SENAO", "     x = 0", "FIM"]
        for name, parts in (a.get("append") or {}).items():
            lines += self.append(name, parts)
        for name, v in (a.get("text") or {}).items():
            it = _find(self.items, name)
            if not it["id"]:
                raise ValueError(f"'{name}' precisa de identificador para receber texto")
            lines.append(f"x = ACAOITEMGRAFICO('{it['id']}';'';{self.value(v)})")
        if a.get("theme"):  # o CSS entra no lugar do texto de um botão oculto e passa a valer na tela toda
            it = _find(self.items, "cssTema" if a["theme"] is True else a["theme"])
            if not it["id"]:
                raise ValueError("o portador do tema precisa de identificador")
            lines.append(f"x = ACAOITEMGRAFICO('{it['id']}';'';{self.value(THEME_CSS)})")
        if a.get("alert"):
            lines.append(f"x = ALERT({_lit(a['alert'])})")
        for name in ([a["run"]] if isinstance(a.get("run"), str) else a.get("run") or []):
            it = _find(self.items, name)
            if it["type"] != seform.BUTTON or not it["id"]:
                raise ValueError(f"'{name}' não é um botão com identificador")
            lines.append(f"x = EXECUTESCRIPT('{it['id']}';'Clique')")  # o compilador do servidor quer o nome do evento
        return lines

    def fills(self, mapping: dict) -> tuple[list[str], list[str]]:
        """Colunas e variáveis de valor de um preenchimento {"Campo": valor}."""
        cols, vals = [], []
        for name, v in mapping.items():
            if _find(self.items, name)["ref"]:
                raise ValueError(f"'{name}' é uma lista: o valor vem da tabela-lista e não é preenchido por regra")
            cols.append(self.column(name))
            vals.append(self.value(self.option(name, v) if isinstance(v, str) else v))
        return cols, vals

    def append(self, name: str, parts) -> list[str]:
        """Acrescenta uma linha ao fim de um texto longo (histórico): partes ligadas com + e quebra de linha '\\n',
        como nos formulários reais."""
        if _find(self.items, name)["ref"]:
            raise ValueError(f"'{name}' é uma lista: não recebe texto")
        expr = " + ".join(_lit(p) if isinstance(p, (str, int, float)) else self.value(p)
                          for p in (parts if isinstance(parts, list) else [parts]))
        cur, col = self.read(name), self.column(name)
        new = self.var(("append", col, len(self.vars)), "''", "p")  # criada antes do SE, como o SE exige
        return [f"SE({self.cond({'field': name, 'empty': True})})", f"     {new} = {expr}", "SENAO",
                f"     {new} = {cur} + '\\n' + {expr}", "FIM", _acao({}, [col], [new])]

    def matrix(self, rule: dict):
        """Matriz por etapa, como a regra de carregar dos formulários reais: o que a etapa edita fica habilitado,
        o das etapas anteriores só leitura e o das seguintes oculto; campos só leitura no formulário continuam."""
        stages, ro, hide = rule["stages"], rule.get("readonly_others", True), rule.get("hide_future", True)
        if not isinstance(stages, dict) or not stages:
            raise ValueError('\'stages\' deve ser {"Etapa": {"edit": [...], "require": [...]}, ...} na ordem do processo')
        if set(rule) - {"on", "stages", "readonly_others", "hide_future"}:
            raise ValueError(f"a matriz aceita 'stages', 'readonly_others' e 'hide_future': {sorted(rule)}")
        listed = lambda v: [v] if isinstance(v, str) else list(v or [])
        key = lambda n: (lambda it: it["column"] or it["ref"] or it["id"] or n)(_find(self.items, n))
        first = {}  # alvo -> primeira etapa que o edita (a ordem das etapas é a do processo)
        for i, (step, cfg) in enumerate(stages.items()):
            if not isinstance(cfg, dict) or set(cfg) - {"edit", "require"}:
                raise ValueError(f"etapa '{step}' da matriz aceita 'edit' e 'require': {cfg}")
            for n in listed(cfg.get("edit")):
                first.setdefault(key(n), i)
        if ro:  # base: tudo só leitura (vale também fora das etapas da matriz, ex.: consulta depois do fim)
            self.add({"then": {"disable": list(first)}})
        for i, (step, cfg) in enumerate(stages.items()):
            own = [key(n) for n in listed(cfg.get("edit"))]
            past = [n for n, j in first.items() if j < i and n not in own]
            future = [n for n, j in first.items() if j > i and n not in own]
            a = {"enable": own, "require": listed(cfg.get("require")), "optional": past + future if ro else []}
            if hide:
                a.update(show=own + past, hide=future)
            self.add({"when": {"step": step}, "then": {k: v for k, v in a.items() if v}})
        locked = list(dict.fromkeys(i["column"] for i in self.items if i["readonly"] and i["column"]))
        if locked:  # habilitar a seção libera tudo nela, inclusive os campos preenchidos por regra
            self.add({"then": {"disable": locked}})

    def add(self, rule: dict):
        if "stages" in rule:
            return self.matrix(rule)
        then = self.actions(rule.get("then") or {})
        if not then:
            raise ValueError(f"regra sem ação em 'then': {rule}")
        if "when" not in rule:
            self.body += then + [""]
            return
        other = self.actions(rule.get("else") or {}) or ["x = 0"]  # o SE exige instrução no SENAO
        ind = lambda ls: ["     " + l for l in ls]
        self.body += [f"SE({self.cond(rule['when'])})", *ind(then), "SENAO", *ind(other), "FIM", ""]

    def text(self) -> str:
        return "\n".join(["// gerado pelo sesuite-mcp", *self.pre, "", *self.body, "RETORNO VERDADEIRO"])


def build_rules(doc: dict, rules: list[dict]) -> list[dict]:
    """Regras declarativas -> uma fórmula por evento/item: [{"event", "field", "item", "source"}].
    "alterar" num grupo de opções vira a mesma fórmula no clique de cada opção.
    A matriz por etapa ({"stages": ...}) entra no "carregar", na posição em que aparece na lista."""
    table, items = _items(doc)
    groups: dict[tuple, tuple[_Formula, list[dict]]] = {}
    for r in rules:
        event = r.get("on", "carregar" if "stages" in r else None)
        if "stages" in r and event != "carregar":
            raise ValueError(f"a matriz por etapa ('stages') vale só no 'carregar': {r}")
        if event not in EVENTS:
            raise ValueError(f"'on' deve ser um de {sorted(EVENTS)}: {r}")
        field = r.get("field") if event in ("alterar", "clique") else None
        if event in ("alterar", "clique") and not field:
            raise ValueError(f"o evento '{event}' precisa de 'field': {r}")
        targets = _group(items, _find(items, field)) if field else [None]
        key = (event, targets[0]["column"] or targets[0]["oid"] if field else None)
        f, _ = groups.setdefault(key, (_Formula(table, items), targets))
        f.field = field
        f.add(r)
    return [{"event": e, "field": f.field, "item": t and t["oid"], "source": f.text()}
            for (e, _), (f, targets) in groups.items() for t in targets]


def decode(text: str, doc: dict | None = None) -> str:
    """Fórmula exportada (com códigos $NNNNNN e marcadores de campo) -> texto legível."""
    text = re.sub(r"\$(\d{6})", lambda m: CODES.get(m.group(1), m.group(0)), text or "")
    if doc:
        F = doc["form"]
        ex = F.get("exportFormula") or {}
        marks = {}
        for oid, mark in (ex.get("markAttribList") or {}).items():
            a = next((a for a in F["AttListData"].values() if oid in (a["oid"], a["oidattrmodel"])), None)
            if a:
                marks[mark] = a["idname"]
        for oid, mark in (ex.get("markEntityList") or {}).items():
            e = F["entityList"].get(oid)
            if e:
                marks[mark] = e["idname"]
        for oid, mark in (ex.get("markReferenceList") or {}).items():  # relacionamento de lista
            ref = (ex.get("refList") or {}).get(oid) or {}
            if ref.get("idreference"):
                marks[mark] = ref["idreference"]
        for kind, names in (("markStructList", "structList"), ("markDatasetList", "datasetList")):
            for oid, mark in (ex.get(kind) or {}).items():  # item da tela (opção, botão) e fonte de dados
                ref = (ex.get(names) or {}).get(oid) or {}
                if ref.get("idstruct") or ref.get("idname"):
                    marks[mark] = ref.get("idstruct") or ref["idname"]
        if marks:
            text = re.sub(r"[0-9a-f]{32}_\d+", lambda m: marks.get(m.group(0), m.group(0)), text)
    # o SE grava opções como número; volta para os nomes que o compilador aceita (texto copiável)
    ops = {str(i): n for i, n in enumerate(GROUP_OPS.values(), 1)}
    text = re.sub(r"(ACAOGRUPO|ACAOITEMGRAFICO)\(('[^']*');'([\d,]+)'",
                  lambda m: f"{m.group(1)}({m.group(2)};'{','.join(ops.get(x, x) for x in m.group(3).split(','))}'", text)
    for fn, names in OPTION_NAMES.items():
        text = re.sub(rf"\b{fn}\((\d)\)", lambda m, n=names: f"{fn}('{n[int(m.group(1)) - 1]}')"
                      if 0 < int(m.group(1)) <= len(n) else m.group(0), text)
    return text.replace("\r\n", "\n").strip()


def existing_rules(doc: dict) -> list[dict]:
    """Regras gravadas num formulário exportado, legíveis: [{"event", "field", "source"}]."""
    F = doc["form"]
    names = {v: k for k, v in EVENTS.items()}
    names.update({3: "alterar", 6: "salvar"})
    events = F.get("efstructformEventList") or []
    formulas = F.get("formulaList") or {}
    formulas = formulas if isinstance(formulas, dict) else {f["cdformula"]: f for f in formulas}
    out = []
    for e in (events.values() if isinstance(events, dict) else events):
        it = F["itemList"].get(e.get("oidstructform") or "", {})
        f = formulas.get(e["cdformula"]) or formulas.get(str(e["cdformula"])) or {}
        out.append({"event": names.get(int(e["fgevent"]), f"evento {e['fgevent']}"),
                    "field": it.get("nmlabel") or it.get("idstruct"), "source": decode(f.get("txformula"), doc)})
    return out


async def save_rule(s: Session, form_doc: dict, event: str, source: str, field: str | None = None,
                    item_oid: str | None = None) -> dict:
    """Cria ou substitui a fórmula do evento (carregar | salvar | alterar <campo> | clique <botão>).
    item_oid escolhe o item exato (ex.: uma opção de um grupo); senão o item é achado por field."""
    if event not in EVENTS:
        raise ValueError(f"evento deve ser um de {sorted(EVENTS)}")
    if event in ("alterar", "clique") and not (field or item_oid):
        raise ValueError(f"o evento '{event}' precisa do campo")
    items = _items(form_doc)[1]
    item = (next(i for i in items if i["oid"] == item_oid) if item_oid else _find(items, field)) \
        if event in ("alterar", "clique") else None
    code = CHANGE_EVENT.get(item["type"], 2) if event == "alterar" else EVENTS[event]
    item = item and item["oid"]
    refs = seform.form_refs(form_doc)
    rev, ent = refs["revisionformoid"], refs["oidentity"]
    # regra que já existe para o mesmo evento/campo é substituída, não duplicada
    current = seform.loads(await api.export_form(s, rev, ent))["form"]
    events = current["efstructformEventList"]
    existing = next((e for e in (events.values() if isinstance(events, dict) else events)
                     if str(e["fgevent"]) == str(code) and (e.get("oidstructform") or None) == item), None)
    cdformula, event_oid = (existing["cdformula"], existing["oid"]) if existing else ("", "")
    q = {"cdprod": "49", "cdformula": cdformula, "oidstructform": item or "", "oidrevisionform": rev,
         "classname": "formeditor", "idfield": str(code), "cdfield": f"{code},{cdformula},{event_oid},{item or ''},{rev}",
         "view": "2"}
    pre = f"{await legacy_prefix(s)}generic/gn_editor/1.0/"
    # o mesmo que o botão Salvar do editor (saveForm): compilador do servidor, depois a gravação da fórmula
    page = (await s.request("GET", f"{pre}editor_frame.php?{up.urlencode(q)}"))["body"]
    form, action = re.search(r'<form id="f" name="f" action="([^"]+)"', page), re.search(r'var action = "(\d+)"', page)
    if not (form and action):
        raise SEError("o editor de fórmulas não abriu (permissão ou formulário fora de revisão?)")
    r = await s.request("POST", f"{await legacy_prefix(s)}form/efms_formula_compiler/form_formula_compiler.php?" + up.urlencode(
        {"action": action.group(1), "oidrevisionform": rev, "oidentityform": ent, "showcomp": "2", "fieldkeys": q["cdfield"]}),
        form={"formula": source})
    parts = r["body"].split("$#$")  # sucesso: 5 partes; recusa: mensagem e "Linha - N"
    if len(parts) != 5:
        raise SEError("compilador do SE: " + (" ".join(parts[:2]).strip() or f"resposta vazia (HTTP {r['status']})").replace("\n", " "))
    saved = await s.request("POST", f"{pre}{form.group(1)}&editorview=horizontal&type=2",
                            form={"txformula": parts[2], "txcompiled": parts[1], "debugFunctions": ""})
    cd = re.search(r"&cdformula=(\d+)&'", saved["body"])  # a resposta recarrega o editor com a fórmula nova
    if saved["status"] != 200 or not cd:
        alert = re.search(r"alert\(['\"]([^'\"]{3,300})", saved["body"])
        raise SEError(f"o SE não gravou a fórmula: {alert.group(1) if alert else 'HTTP ' + str(saved['status'])}")
    return {"event": event, "field": field, "cdformula": cd.group(1), "replaced": bool(existing)}
