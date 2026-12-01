"""Gera um formulário (.seform) a partir de um formulário-modelo exportado do próprio ambiente.

O modelo empresta um registro de cada tipo (tabela, atributo, item de tela); tudo recebe OIDs novos.
Requisitos do modelo: uma seção (FieldSet), um título e um campo de cada tipo usado (texto, texto longo, data).
Se o modelo tiver a imagem do logo (item de imagem ligado a um arquivo-modelo), ela vai para o cabeçalho.
Caixa de seleção, grupo de opções e botão são derivados do campo de texto e do título quando o modelo não os
tem. Lista ("list") mostra os registros de uma tabela que já existe no SE: o arquivo leva a tabela, a coluna e o
relacionamento com OIDs provisórios, que o import (api.import_form) troca pelos reais. Grade ("grid") é igual, com
a tabela filha, o subformulário dela e as colunas mostradas (gridForm, gravadas depois do import).
"""
import copy
import re
import secrets
import string
import unicodedata

from . import layout
from .formats import seform

# tipo do campo -> (fgtype do item, fgtypeattribute do atributo)
KINDS = {"text": (seform.TEXT, "1"), "number": (seform.TEXT, "3"), "textarea": (seform.TEXTAREA, "2"),
         "date": (seform.DATE, "6"), "hour": ("15", "5"), "checkbox": (seform.CHECKBOX, "7")}
DERIVED = {seform.CHECKBOX: (seform.TEXT, "1"), "15": (seform.TEXT, "1")}  # tipo ausente no modelo -> de onde clonar
IDENT = re.compile(r"^[a-z][a-z0-9_]{0,15}$")  # coluna com mais de 16 caracteres o import descarta sem erro
SECTION_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
AREA_ID = re.compile(r"^[\w.\-/ ]{1,50}$")  # identificador da área no SE (ex.: TI.01); vai dentro do SQL
AUX_FIELD = "auxvisivel"  # campo e consulta da área auxiliar restrita; a regra de carregar sai do rules.build_rules


def area_query(areas: list[str]) -> str:
    """SQL da consulta do formulário: 'S' se o login (:ParamLogin) está em alguma das áreas, senão 'N'. Vale qualquer
    área do usuário, não só a principal; uma linha sempre (COUNT), para o campo nunca ficar com valor antigo."""
    ids = ", ".join(f"'{a}'" for a in areas)
    return ("SELECT CASE WHEN COUNT(*) > 0 THEN 'S' ELSE 'N' END AS visivel FROM ADUSER U "
            "INNER JOIN ADUSERDEPTPOS P ON P.CDUSER = U.CDUSER "
            "INNER JOIN ADDEPARTMENT D ON D.CDDEPARTMENT = P.CDDEPARTMENT "
            f"WHERE U.IDLOGIN = :ParamLogin AND D.IDDEPARTMENT IN ({ids})")


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(w.capitalize() for w in re.findall(r"[A-Za-z0-9]+", plain))[:40] or "Secao"


def _new(tpl: dict, **kw) -> dict:
    it = copy.deepcopy(tpl)
    it.update(oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16), **kw)
    return it


def _fk() -> str:
    """Nome da chave estrangeira no padrão do SE (ABC + 12 letras/números)."""
    return "ABC" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(12))


def build_form(template: dict, idform: str, name: str, table: str, sections: list[dict],
               header_fields: list[dict] | None = None, width: int = 900, theme: dict | None = None,
               auxiliary: dict | None = None) -> dict:
    """Formulário com cabeçalho (logo, título e quadro de dados), seções e layout em grade de 12 colunas.

    sections: [{"title": "Solicitação", "id": "secSolicitacao", "fields": [...]}]. Campos:
      {"id": "nome", "label": "Nome", "type": "text", "required": true, "size": "m"}
      tipos: text, number, textarea (height), date, hour, checkbox, radio (options), button,
      list (registros de uma tabela que já existe no SE: "table" = identificador da tabela, "show" = coluna exibida),
      grid (linhas da tabela filha "table", que já existe com o subformulário dela; "columns": ["coluna" ou
      {"id", "title", "width" 30-600}], "height"),
      note (texto de instrução: "text"; "font" 10-36 para título de bloco), group (subgrupo com "title" e
      "fields", lado a lado conforme "size").
      size: xs, s, m, l, xl, full ou 1-12 colunas (padrão por tipo); "newline": true começa nova linha;
      "hidden": true leva o campo para a área auxiliar oculta (campos de apoio das regras e botões que só executam
      regra); o rótulo não pode repetir o de um campo visível (auxiliar é só o que não está na tela).
      "readonly": true (caixa bloqueada, preenchida por regra); "help": dica do campo (ícone ao lado);
      "default": valor inicial (texto, texto longo, número, caixa de seleção, ou o texto de uma opção);
      "decimals": casas decimais de um número (1-6); "options_columns": opções em N colunas.
    header_fields: campos pequenos no quadro à direita do cabeçalho (ex.: número, data de abertura, status);
      com mais de 2, ficam em pares e o último sozinho ocupa a largura do quadro. O campo com id "status"
      ganha o visual de selo no tema.
    O "id" da seção ou do grupo é o que as regras usam para exibir/ocultar o bloco inteiro.
    table: identificador da tabela nova (minúsculas, sem espaço).
    theme: cores da marca {"brand": "#rrggbb", "accent": "#rrggbb" (opcional)}, gravadas no rótulo do portador do
      tema; a regra {"theme": true} e a prévia usam essas cores.
    auxiliary: {"visible_to": {"area": "TI.01" | ["TI.01", ...]}} mostra a área auxiliar, na execução, só a
      quem é de uma dessas áreas (identificador da área no SE); sem isso ela fica oculta para todos. Cria o campo
      auxiliar "auxvisivel" e a consulta do formulário de mesmo nome; a regra de carregar que usa os dois é gerada
      pelo rules.build_rules."""
    if not IDENT.match(table):
        raise ValueError("identificador da tabela: minúsculas, números e _, começando por letra (até 16)")
    vt = (auxiliary or {}).get("visible_to") or {}
    areas = [vt["area"]] if isinstance(vt.get("area"), str) else vt.get("area")
    if auxiliary is not None and (set(auxiliary) != {"visible_to"} or set(vt) != {"area"} or not isinstance(areas, list)
                                  or not areas or not all(isinstance(a, str) and AREA_ID.match(a) for a in areas)):
        raise ValueError('auxiliary: {"visible_to": {"area": "<identificador da área>" | [...]}} (letras, números, '
                         f'. - / e espaço, até 50): {auxiliary}')
    if not 600 <= width <= 1400:
        raise ValueError("largura do formulário entre 600 e 1400 px")
    theme = theme or {}
    if theme and (set(theme) - {"brand", "accent"} or "brand" not in theme or
                  not all(isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) for v in theme.values())):
        raise ValueError('theme: {"brand": "#rrggbb", "accent": "#rrggbb"} (accent opcional)')
    doc = copy.deepcopy(template)
    F = doc["form"]
    main = F["oidentity"]
    attrs_tpl, items_tpl = {}, {}
    for a in F["AttListData"].values():
        if a["oidentity"] == main:
            attrs_tpl.setdefault(a["fgtypeattribute"], a)
    for it in F["itemList"].values():
        if it["fgtype"] in (seform.PANEL, seform.LABEL, seform.IMAGE) or \
                it.get("oidattributemodel") in {a["oidattrmodel"] for a in attrs_tpl.values()}:
            items_tpl.setdefault(it["fgtype"], it)
    for need in (seform.PANEL, seform.LABEL):
        if need not in items_tpl:
            raise ValueError("o formulário-modelo precisa ter uma seção (FieldSet) e um título")
    logo = next((it for it in F["itemList"].values() if it["fgtype"] == seform.IMAGE and it.get("cdtemplatefile")), None)

    F["entityList"] = {main: {**F["entityList"][main], "idname": table, "nmdisplayname": name, "dsdescription": "",
                              "txsqlinsert": f"INSERT INTO DYN{table.upper()} (OID, FGSYSTEM, NRVERSION, FGENABLED) VALUES (?, 0, 0, 1)"}}
    for k in ("referenceList", "referenceConfigFromList", "referenceConfigToList", "refSubForm", "gridForm"):
        F[k] = {}
    for k in ("dataSourceList", "datasetTypeList", "datasetList", "parameterDatasetList", "columnDatasetList",
              "queryList", "queryParamsList", "configParamDatasetList", "persistenceDatasetList",
              "formulaList", "efstructformEventList"):
        F[k] = []
    rev = next(iter(F["formData"].values()))
    rev.update(idform=idform, nmform=name, dsform=None, cdtranslation=None)
    F["entityList"][main]["cdtranslation"] = None
    F["nameRDM"] = secrets.token_hex(4)

    attrs, seen, lists = {}, set(), {}
    template_entity = template["form"]["entityList"][main]

    def unique(ident: str, what: str, pattern=IDENT):
        if not ident or not pattern.match(ident) or ident in seen:
            raise ValueError(f"identificador de {what} inválido ou repetido: {ident} (campo: minúsculas, números e _,"
                             " até 16 caracteres, começando por letra)")
        seen.add(ident)

    def attribute(f: dict, attr_type: str, src_attr: str) -> dict:
        a = copy.deepcopy(attrs_tpl[src_attr])
        a.update(fgtypeattribute=attr_type, oid=secrets.token_hex(16), oidattrmodel=secrets.token_hex(16), idname=f["id"],
                 nmlabel=f["label"], cdtranslation=None, cdtranslationhelp=None, dshelp=f.get("help") or "",
                 oidefaultvalue=secrets.token_hex(16) if a.get("oidefaultvalue") else None)
        for k, v in (("dsdata", ""), ("bndefaultvalue", None), ("fgdefaultvalue", "0")):  # sem herdar padrão do modelo
            if k in a:
                a[k] = v
        if attr_type == "4":  # decimal: campos do tipo como nos formulários reais
            a.update(vldefaltvalue=None, vlmaxvalue=None, vlminvalue=None, qtdatalength=str(f["decimals"]))
        attrs[a["oidattrmodel"]] = a
        return a

    def default(f: dict, kind: str, a: dict):
        """Valor inicial gravado no atributo (o SE preenche ao abrir o formulário)."""
        v = f.get("default")
        if v is None:
            return
        if kind in ("text", "textarea"):
            a["dsdata"] = str(v)
        elif kind == "checkbox":
            a["fgdefaultvalue"] = "1" if v else "0"
        elif kind == "radio":
            if v not in f["options"]:
                raise ValueError(f"valor padrão de '{f['label']}' tem de ser uma das opções: {f['options']}")
            a["bndefaultvalue"] = str(f["options"].index(v) + 1)
        elif kind == "number" and a["fgtypeattribute"] == "4":
            a["vldefaltvalue"] = f"{float(v):.12f}"
        elif kind == "number":
            a["bndefaultvalue"] = str(int(v))
        else:
            raise ValueError(f"valor padrão não suportado em '{kind}' ({f['label']}): preencha por regra ao carregar")

    def foreign(f: dict, what: str, show: list[str]) -> dict:
        """Tabela que já existe no SE (lista ou grade) e as colunas usadas, com OIDs provisórios: o import liga aos
        reais pelo identificador e recusa tabela ou coluna que não existe."""
        if not IDENT.match(str(f.get("table") or "")) or not all(IDENT.match(str(c or "")) for c in show) or not show:
            raise ValueError(f"{what} '{f['label']}': informe os identificadores exatos da tabela e das colunas no SE")
        if f["table"] == table:
            raise ValueError(f"{what} '{f['label']}': a tabela não pode ser a do próprio formulário")
        if seform.TEXT not in items_tpl or "1" not in attrs_tpl:
            raise ValueError("o formulário-modelo não tem um campo do tipo 'text' (lista e grade são derivadas dele)")
        ent, cols = lists.get(f["table"]) or lists.setdefault(f["table"], ({
            **template_entity, "oid": secrets.token_hex(16), "idname": f["table"], "nmdisplayname": f["table"],
            "dsdescription": "", "cdtranslation": None, "oidbytecode": secrets.token_hex(16),
            "oidtempbytecode": secrets.token_hex(16),
            "txsqlinsert": f"INSERT INTO DYN{f['table'].upper()} (OID, FGSYSTEM, NRVERSION, FGENABLED) VALUES (?, 0, 0, 1)"}, {}))
        for c in show:
            if c not in cols:
                a = copy.deepcopy(attrs_tpl["1"])
                a.update(oid=secrets.token_hex(16), oidattrmodel=secrets.token_hex(16), oidentity=ent["oid"], idname=c,
                         nmlabel=c, cdtranslation=None, cdtranslationhelp=None, dshelp="", oidefaultvalue=None)
                attrs[a["oidattrmodel"]] = cols[c] = a
        return {"entity": ent, "columns": cols}

    def relationship(f: dict, src: str, dst: str, subform: str | None = None) -> str:
        """Relacionamento src → dst (a chave estrangeira fica em dst): até 15 caracteres e diferente das colunas da
        outra tabela (o SE recusa), como nos reais."""
        rid = ("rel" + f["id"].lower())[:15]
        if any(r["idname"] == rid for r in F["referenceList"].values()):
            raise ValueError(f"'{f['label']}': os 12 primeiros caracteres do identificador repetem os de outra lista ou grade")
        ref, cfrom, cto = (secrets.token_hex(16) for _ in range(3))
        F["referenceList"][ref] = {"oidsubform": subform, "oid": ref, "nrversion": "0", "nmdescription": f["label"],
                                   "idname": rid, "fgstatus": "2", "oidconfigfrom": cfrom, "oidconfigto": cto,
                                   "oidentityfrom": src, "oidentityto": dst, "fgdisable": "0", "fgdisplayingrid": "0"}
        F["referenceConfigFromList"][cfrom] = {"oid": cfrom, "nrversion": "0", "fgcardinality": "0", "nmname": _fk()}
        F["referenceConfigToList"][cto] = {"oid": cto, "nrversion": "0", "fgcardinality": "1", "nmname": _fk()}
        F["refSubForm"][subform or ""] = dict(F["referenceList"][ref])
        return ref

    def list_field(f: dict, flags: dict) -> layout.Node:
        """Lista: item tipo 1 ligado por um relacionamento (tabela-lista → tabela do formulário) à coluna exibida."""
        if f.get("default") is not None:
            raise ValueError(f"valor padrão não suportado em lista ({f['label']}): preencha por regra")
        t = foreign(f, "lista", [f.get("show")])
        ref = relationship(f, t["entity"]["oid"], main)
        it = _new(items_tpl[seform.TEXT], fgtype=seform.SELECT, nmlabel=f["label"], idstruct=f["id"], nmvalue=None,
                  oidattributemodel=None, oidattmodeltoview=t["columns"][f["show"]]["oidattrmodel"], oidreference=ref, **flags)
        return layout.Node("list", [it], size=f.get("size"), newline=bool(f.get("newline")), label=f["label"])

    def grid_field(f: dict, flags: dict) -> layout.Node:
        """Grade: item tipo 16 com as linhas da tabela filha (relacionamento tabela do formulário → filha) e as
        colunas mostradas; as linhas são incluídas pelo subformulário da filha (o import acha e liga)."""
        cols = [c if isinstance(c, dict) else {"id": c} for c in f.get("columns") or []]
        for c in cols:
            w = c.get("width")
            if w is not None and not (isinstance(w, (int, float)) and 30 <= w <= 600):
                raise ValueError(f"grade '{f['label']}': largura da coluna '{c.get('id')}' entre 30 e 600 px")
        t = foreign(f, "grade", [c.get("id") for c in cols])
        sub = secrets.token_hex(16)  # oidform provisório do subformulário
        ref = relationship(f, main, t["entity"]["oid"], sub)
        it = _new(items_tpl[seform.TEXT], fgtype=seform.GRID, nmlabel=f["label"], idstruct=f["id"], nmvalue=None,
                  oidattributemodel=None, oidattmodeltoview=None, oidreference=ref, oidsubform=sub, **flags)
        for i, c in enumerate(cols, 1):
            o = secrets.token_hex(16)
            F["gridForm"][o] = {"nrversion": "0", "idtitle": c.get("title"), "vlwidth": c.get("width"),
                                "oidstructform": it["oid"], "oidentitymodel": t["entity"]["oid"],
                                "oidattributemodel": t["columns"][c["id"]]["oidattrmodel"], "nrorderfield": str(i),
                                "oid": o, "oidreference": None}
        return layout.Node("grid", [it], height=f.get("height"), label=f["label"])

    def panel(title: str | None, ident: str) -> dict:
        return _new(items_tpl[seform.PANEL], nmlabel=title, idstruct=ident)

    def node(f: dict) -> layout.Node:
        kind = f.get("type", "text")
        common = {"size": f.get("size"), "newline": bool(f.get("newline")), "label": f.get("label") or f.get("text") or ""}
        if kind == "note":
            if f.get("id"):
                unique(f["id"], "nota", SECTION_ID)
            font = f.get("font")
            if font is not None and not 10 <= font <= 36:
                raise ValueError(f"fonte da nota entre 10 e 36: {font}")
            return layout.Node("note", [_new(items_tpl[seform.LABEL], nmlabel=f["text"], idstruct=f.get("id"))],
                               font=font, **common)
        if kind == "group":
            gid = f.get("id") or "grp" + _slug(f.get("title") or "Grupo")
            unique(gid, "grupo", SECTION_ID)
            return layout.Node("group", [panel(f.get("title"), gid)], [node(c) for c in f["fields"]], **common)
        if kind not in (*KINDS, "button", "radio", "list", "grid"):
            raise ValueError(f"tipo de campo '{kind}' não suportado; use "
                             f"{sorted([*KINDS, 'button', 'radio', 'list', 'grid', 'note', 'group'])}")
        unique(f.get("id"), "campo")
        # só leitura: o SE desenha a caixa bloqueada (fgenabled 2, como os campos calculados dos formulários reais)
        flags = {"fgrequired": "1" if f.get("required") else "2", "fgenabled": "2" if f.get("readonly") else "1"}
        if kind == "button":  # botão não tem coluna; é o título clonado com outro tipo
            return layout.Node("button", [_new(items_tpl[seform.LABEL], fgtype=seform.BUTTON, nmlabel=f["label"], idstruct=f["id"])], **common)
        if kind == "list":
            return list_field(f, flags)
        if kind == "grid":
            return grid_field(f, flags)
        if kind == "radio":  # grupo: um atributo numérico, um item por opção com o valor 1..n
            opts = f.get("options") or []
            if len(opts) < 2:
                raise ValueError(f"opções '{f['label']}': informe ao menos 2 em 'options'")
            cols = f.get("options_columns")
            if cols is not None and not (isinstance(cols, int) and 1 <= cols <= len(opts)):
                raise ValueError(f"options_columns de '{f['label']}': de 1 a {len(opts)}")
            a = attribute(f, "3", "3" if "3" in attrs_tpl else "1")
            default(f, kind, a)
            cap = _new(items_tpl[seform.LABEL], nmlabel=f["label"])
            for i in range(1, len(opts) + 1):  # a opção i é o item "<id><i>", que as regras acham pelo identificador
                if f"{f['id']}{i}" in seen:
                    raise ValueError(f"a opção {i} de '{f['label']}' teria o identificador '{f['id']}{i}', que já existe")
                seen.add(f"{f['id']}{i}")
            radios = [_new(items_tpl[seform.TEXT], fgtype=seform.RADIO, nmlabel=opt, idstruct=f"{f['id']}{i}", nmvalue=str(i),
                           oidattributemodel=a["oidattrmodel"], **flags) for i, opt in enumerate(opts, 1)]
            return layout.Node("radio", [cap, *radios], columns=cols, **common)
        item_type, attr_type = KINDS[kind]
        if f.get("decimals") is not None:
            if kind != "number" or not (isinstance(f["decimals"], int) and 1 <= f["decimals"] <= 6):
                raise ValueError(f"decimals de '{f['label']}': só em número, de 1 a 6")
            attr_type = "4"
        src_item, src_attr = (item_type, attr_type) if item_type in items_tpl and attr_type in attrs_tpl \
            else DERIVED.get(item_type, (item_type, attr_type))
        if item_type == seform.TEXT and src_attr not in attrs_tpl:  # decimal sai do número inteiro, se houver
            src_attr = "3" if attr_type == "4" and "3" in attrs_tpl else "1"
        if src_attr not in attrs_tpl or src_item not in items_tpl:
            raise ValueError(f"o formulário-modelo não tem um campo do tipo '{kind}'")
        a = attribute(f, attr_type, src_attr)
        default(f, kind, a)
        it = _new(items_tpl[src_item], fgtype=item_type, nmlabel=f["label"], idstruct=f["id"],
                  oidattributemodel=a["oidattrmodel"], **flags)
        return layout.Node(kind, [it], height=f.get("height"), **common)

    # o tema visual (THEME_CSS) estiliza o cabeçalho, o quadro e o título por estes identificadores
    header = {"panel": panel(None, "secCabecalho"), "title": _new(items_tpl[seform.LABEL], nmlabel=name, idstruct="lblTitulo"),
              "image": _new(logo, nmlabel="Logo") if logo else None, "fields": []}
    unique("secCabecalho", "seção", SECTION_ID)
    unique("lblTitulo", "título", SECTION_ID)
    if header_fields:
        header["box"] = panel(None, "secDadosCabecalho")
        unique("secDadosCabecalho", "seção", SECTION_ID)
        for f in header_fields:
            n = node(f)
            if n.kind not in ("text", "number", "date", "hour"):
                raise ValueError("o quadro do cabeçalho aceita só campos de texto, número, data e hora")
            header["fields"].append(n.items[0])
    secs, aux = [], layout.Node("group", [panel("Campos auxiliares", "secAuxiliar")])
    for sec in sections:
        sid = sec.get("id") or "sec" + _slug(sec["title"])
        unique(sid, "seção", SECTION_ID)
        visible = []
        for f in sec["fields"]:
            (aux.children if f.get("hidden") else visible).append(node(f))
        secs.append(layout.Node("group", [panel(sec["title"], sid)], visible))
    flat = lambda ns: [m for n in ns for m in (flat(n.children) if n.kind == "group" else [n] if n.kind != "note" else [])]
    shown = {n.label.strip().casefold() for n in flat(secs)} | \
        {(it["nmlabel"] or "").strip().casefold() for it in header["fields"]}
    dup = [n.label for n in flat(aux.children) if n.label.strip().casefold() in shown]
    if dup:
        raise ValueError(f"campo auxiliar com o rótulo de um campo visível: {dup}; nas regras use o campo visível "
                         "(auxiliar é só o que não aparece na tela)")
    if areas:  # o login entra no campo, a consulta devolve S/N no mesmo campo e a regra de carregar exibe a área
        flag = node({"id": AUX_FIELD, "label": "Área auxiliar visível (S/N)", "type": "text", "readonly": True})
        aux.children.append(flag)
        q = secrets.token_hex(16)  # nmvalue do parâmetro: valor de teste da tela de consultas (ela exige um)
        F["queryList"] = {q: {"oid": q, "oidrevisionform": rev["oid"], "fgtype": "1", "idquery": AUX_FIELD,
                              "txquery": area_query(areas), "bninsert": None, "bnupdate": None, "nmuserupdate": None,
                              "nrversion": "0"}}
        F["queryParamsList"] = {q: [{"oid": secrets.token_hex(16), "oidquery": q, "oidstructform": flag.items[0]["oid"],
                                     "idparam": ":ParamLogin", "fgtype": "1", "nmvalue": "login", "nrvalue": None,
                                     "vlvalue": None, "dtvalue": None, "nrversion": "0"}]}
    # portador do tema visual: a regra {"theme": true} injeta o CSS no lugar do texto dele; o rótulo guarda as cores
    carrier = " ".join(["Tema", *(theme[k] for k in ("brand", "accent") if k in theme)])
    aux.children.append(layout.Node("button", [_new(items_tpl[seform.LABEL], fgtype=seform.BUTTON, nmlabel=carrier,
                                                     idstruct="cssTema")], label="Tema"))
    for n in aux.children:  # área auxiliar: os itens ficam ocultos na tela de execução
        for it in n.items:
            it["fghidden"] = "1"
    aux.items[0]["fghidden"] = "1"
    ordered = layout.layout(header, secs, aux, width)
    for it in ordered:  # colunas sem largura dividem o que sobra da largura da grade
        cols = [c for c in F["gridForm"].values() if c["oidstructform"] == it["oid"]]
        free = sum(c["vlwidth"] is None for c in cols)
        rest = float(it["vlwidth"] or 0) - 30 - sum(c["vlwidth"] for c in cols if c["vlwidth"] is not None)
        for c in cols:
            c["vlwidth"] = layout._fmt(max(30.0, rest / free) if c["vlwidth"] is None else c["vlwidth"])
    F["entityList"].update({e["oid"]: e for e, _ in lists.values()})
    F["AttListData"] = attrs
    F["itemList"] = {it["oid"]: it for it in ordered}
    return seform.remap_oids(doc, keep=set(F["categoryList"]))
