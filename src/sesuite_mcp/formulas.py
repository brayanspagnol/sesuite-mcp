"""Linguagem de fórmulas do SE: termos do export, campos do formulário, condições e as fórmulas do processo
(decisões, executor por campo e a regra que dispensa os obrigatórios)."""
import re

from .formats import seform

LINK_TOKEN = "<#getViewInstanceLink(Clique aqui)#>"
MARK = "8a7c00e240f03d4c0140f482c1d55bd2_"  # prefixo dos marcadores de campo usados pelo export do SE
# códigos dos termos da linguagem de fórmulas, como o export grava
SE, SENAO, FIM, RETORNO, VERDADEIRO, FALSO, VALORCAMPO, E, OU = (
    "$207439", "$207440", "$207406", "$207452", "$207450", "$207404", "$208037", "$202379", "$202377")
ALTERAREXECUTOR = "$314256"  # op.changeExecutor(idActivity, 3, <matrícula>, '') nas fórmulas de executor da atividade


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
         "hidden": it.get("fghidden") == "1",
         # lista: relacionamento com a tabela-lista e a coluna exibida (lidos com VALORLISTA)
         "ref": refs.get(it.get("oidreference") or ""), "refcol": cols.get(it.get("oidattmodeltoview") or "")}
        for oid, it in F["itemList"].items()]


def _find(items: list[dict], name: str) -> dict:
    """Item pelo identificador da coluna, identificador do item ou rótulo (nessa ordem); no rótulo, campos
    vencem legendas e seções. As opções de um grupo (rádio) compartilham a coluna e contam como um campo só."""
    if not isinstance(name, str):
        raise ValueError(f"campo pelo identificador ou rótulo (texto): {name!r}")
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


def _js_lit(v) -> str:
    s = str(v)
    if "'" in s or "\n" in s:
        raise ValueError(f"valor não suportado numa condição: {s!r}")
    return f"'{s}'"


# operadores, na ordem em que valem se a condição trouxer mais de um; a decisão não tem 'before'/'after'
FORM_OPS = ("equals", "not_equals", "in", "not_in", "empty", "checked", "before", "after", "gt", "lt")
GATEWAY_OPS = tuple(k for k in FORM_OPS if k not in ("before", "after"))


def when(c, options, gateway: bool = False) -> tuple:
    """Condição declarativa validada, com a mesma semântica na regra de formulário e na decisão do processo:
    ("all" | "any", [partes]) | ("step", [etapas]) | (operador, campo, valor). options(campo) devolve as opções do
    grupo de opções ({rótulo: valor gravado}; {} nos outros campos) e recusa campo que não existe. O valor sai
    normalizado: texto da opção -> valor gravado, true/false -> 'true'/'false'; opção que não existe é erro. A
    decisão (gateway) não aceita 'step', 'before' e 'after'."""
    where = "decisão: " if gateway else ""
    if not isinstance(c, dict) or not c:
        raise ValueError(f"{where}condição inválida: {c!r}")
    if "all" in c or "any" in c:
        k = "all" if "all" in c else "any"
        if not isinstance(c[k], list) or not c[k]:
            raise ValueError(f"{where}'all'/'any' precisam de uma lista não vazia: {c}")
        return k, [when(x, options, gateway) for x in c[k]]
    if "step" in c:
        if gateway:
            raise ValueError("decisão: 'step' só vale nas regras do formulário (a decisão não fica em nenhuma etapa; "
                             "quem chega nela já vem de uma etapa certa do fluxo)")
        steps = c["step"] if isinstance(c["step"], list) else [c["step"]]
        if not steps:
            raise ValueError(f"'step' precisa de uma etapa ou de uma lista não vazia: {c}")
        return "step", steps
    if "field" not in c:
        raise ValueError(f"decisão: condição sem 'field', 'all' ou 'any': {c}" if gateway
                         else f"condição sem 'field', 'step', 'all' ou 'any': {c}")
    name = c["field"]
    opts = options(name)
    op = next((k for k in FORM_OPS if k in c), None)
    if gateway and op in ("before", "after"):
        raise ValueError("decisão: datas ('before'/'after') só valem nas regras do formulário; o motor das decisões "
                         "não compara datas (marque um campo por regra e decida por ele, ex.: 'checked')")
    if op is None:
        raise ValueError(f"{where}condição do campo '{name}' sem operador ({', '.join(GATEWAY_OPS if gateway else FORM_OPS)})")
    v = c[op]

    def value(x):
        if isinstance(x, bool):
            x = "true" if x else "false"
        if not isinstance(x, (str, int, float)):
            raise ValueError(f"{where}'{op}' compara com texto ou número: {c}")
        if opts and x not in opts and str(x) not in opts.values():
            raise ValueError(f"{where}'{name}' não tem a opção {x!r}; opções: {list(opts)}")
        return opts.get(x, x)
    if op in ("in", "not_in"):
        if not isinstance(v, list) or not v:
            raise ValueError(f"{where}'{op}' precisa de uma lista não vazia: {c}")
        v = [value(x) for x in v]
    elif op in ("equals", "not_equals"):
        v = value(v)
    elif op in ("empty", "checked"):
        v = bool(v)
    elif op in ("before", "after"):
        if v != "hoje" and not (isinstance(v, dict) and "field" in v):
            raise ValueError(f"'before'/'after' comparam com \"hoje\" ou {{'field': campo de data}}: {c}")
    elif isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{where}'gt'/'lt' comparam com um número: {c}")
    return op, name, v


def form_expr(n: tuple, f) -> str:
    """Condição validada (when) -> expressão da regra de formulário; f (rules._Formula) lê os campos e cria as
    variáveis, que ficam no início da fórmula."""
    op = n[0]
    if op in ("all", "any"):
        return "(" + (" E " if op == "all" else " OU ").join(form_expr(x, f) for x in n[1]) + ")"
    if op == "step":
        v = f.value({"from": "etapa"})
        return "(" + " OU ".join(f"{v} = {_lit(s)}" for s in n[1]) + ")"
    _, name, val = n
    v = f.read(name)
    if op in ("equals", "not_equals"):
        return f"{v} {'=' if op == 'equals' else '<>'} {_lit(val)}"
    if op in ("in", "not_in"):
        cmp, join = ("=", " OU ") if op == "in" else ("<>", " E ")
        return "(" + join.join(f"{v} {cmp} {_lit(x)}" for x in val) + ")"
    if op == "empty":
        return f"({v} = NULO OU {v} = '')" if val else f"({v} <> NULO E {v} <> '')"
    if op == "checked":
        return f"{v} = 'true'" if val else f"{v} <> 'true'"
    if op in ("before", "after"):  # datas: ANTES/DEPOIS(a;b) devolvem VERDADEIRO ou FALSO
        fn = "ANTES" if op == "before" else "DEPOIS"
        o = f.value({"from": "hoje"} if val == "hoje" else val)
        return f"({v} <> '' E {f.var((fn, v, o), f'{fn}({v};{o})', 'p')} = VERDADEIRO)"
    num = f.var(("num", v), f"TEXTOPARANUMERO({v})", "p")  # números: o campo vem como texto
    return f"({v} <> '' E {num} {'>' if op == 'gt' else '<'} {val})"


def gateway_expr(n: tuple, read) -> tuple[str, str]:
    """Condição validada (when, gateway=True) -> (texto tokenizado, JavaScript) da decisão; read(campo) devolve a
    variável com o valor do campo, lida uma vez no início da fórmula."""
    op = n[0]
    if op in ("all", "any"):
        parts = [gateway_expr(x, read) for x in n[1]]
        t_op, j_op = (E, "&&") if op == "all" else (OU, "||")
        return f"({f' {t_op} '.join(p[0] for p in parts)})", f"({f' {j_op} '.join(p[1] for p in parts)})"
    _, name, val = n
    v = read(name)
    if op in ("equals", "not_equals"):
        eq, x = op == "equals", _js_lit(val)
        return f"{v} {'=' if eq else '<>'} {x}", f"_se{v} {'==' if eq else '!='} {x}"
    if op == "in":
        vals = [_js_lit(x) for x in val]
        return f"({f' {OU} '.join(f'{v} = {x}' for x in vals)})", f"({' || '.join(f'_se{v} == {x}' for x in vals)})"
    if op == "not_in":
        vals = [_js_lit(x) for x in val]
        return f"({f' {E} '.join(f'{v} <> {x}' for x in vals)})", f"({' && '.join(f'_se{v} != {x}' for x in vals)})"
    if op == "empty":
        if val:
            return f"{v} = ''", f"(_se{v} == '' || _se{v} == 'null')"
        return f"{v} <> ''", f"(_se{v} != '' && _se{v} != 'null')"
    if op == "checked":
        if val:
            return f"{v} = {VERDADEIRO}", f"(_se{v} == '1' || _se{v} == 'true')"
        return f"{v} <> {VERDADEIRO}", f"(_se{v} != '1' && _se{v} != 'true')"
    sym = ">" if op == "gt" else "<"
    # o motor das decisões não tem o op.getTextToNumber das regras de formulário: converte aqui
    # ("1500.00" do banco ou "1.500,00" da tela)
    num = f"Number((/,/.test(_se{v}) ? String(_se{v}).replace(/\\./g, '').replace(',', '.') : _se{v}))"
    return f"({v} <> '' {E} {v} {sym} {val})", f"(_se{v} != '' && _se{v} != 'null' && {num} {sym} {val})"


class Condition:
    """Condição de decisão -> fórmula do SE (texto tokenizado como no export + JavaScript compilado)."""

    def __init__(self, form_doc: dict):
        F = form_doc["form"]
        self.table = F["entityList"][F["oidentity"]]["idname"]
        self.attrs = {a["idname"]: a for a in F["AttListData"].values() if a["oidentity"] == F["oidentity"]}
        self.items = _items(form_doc)[1]
        self.options = {}  # grupo de opções: o SE grava o número da opção, não o texto
        cols = {a["oidattrmodel"]: a["idname"] for a in self.attrs.values()}
        for it in F["itemList"].values():
            col = cols.get(it.get("oidattributemodel"))
            if col and it["fgtype"] == seform.RADIO:
                self.options.setdefault(col, {})[it.get("nmlabel")] = it.get("nmvalue")
        self.marks, self.relations = {}, {"entity": {}, "entityattrib": {}}

    def mark(self, key) -> str:
        return self.marks.setdefault(key, f"{MARK}{len(self.marks) + 1}")

    def col(self, name: str) -> str:
        """Coluna do campo: o identificador da coluna ou, como nas regras, o identificador do item ou o rótulo."""
        if name in self.attrs:
            return name
        col = _find(self.items, name)["column"]
        if col not in self.attrs:
            raise ValueError(f"'{name}' não é um campo com coluna na tabela")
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
        t, j = gateway_expr(when(cond, lambda name: self.options.get(self.col(name), {}), gateway=True),
                            lambda name: self._read(name, reads, tx, js))
        text = "\r\n".join([*tx, "", f"{SE}({t})", f"     {RETORNO} {VERDADEIRO}", SENAO, f"     {RETORNO} {FALSO}",
                            FIM, "", f"{RETORNO} {VERDADEIRO}"])
        code = " ".join([*js, f"if ( {j} )  {{ return true ; }} else {{ return false ; }} ; return true ;"])
        return text, code

    def export(self, cdproc) -> dict:
        empty = ("attributeid", "reference", "externalUser", "role", "position", "team", "department", "user")
        return {"cdproc": cdproc, "debug": False, "cont": len(self.marks),
                "relationList": {**{k: [] for k in empty}, "attribute": {}, **self.relations}}


def optional_formula(form_doc: dict) -> tuple[str, str, dict]:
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
