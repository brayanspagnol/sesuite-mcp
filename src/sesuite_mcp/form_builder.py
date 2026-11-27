"""Gera um formulário (.seform) a partir de um formulário-modelo exportado do próprio ambiente.

O modelo empresta um registro de cada tipo (tabela, atributo, item de tela); tudo recebe OIDs novos.
Requisitos do modelo: uma seção (FieldSet), um título e um campo de cada tipo usado (texto, texto longo, data).
Caixa de seleção, grupo de opções e botão são derivados do campo de texto e do título quando o modelo não os
tem. Lista (combo ligado a outra tabela) não é gerada: o import do SE não cria o relacionamento; para opções
fixas use o grupo de opções ("radio").
"""
import copy
import re
import secrets
import unicodedata

from .formats import seform

# tipo do campo -> (fgtype do item, fgtypeattribute do atributo)
KINDS = {"text": (seform.TEXT, "1"), "textarea": (seform.TEXTAREA, "2"), "date": (seform.DATE, "6"),
         "checkbox": (seform.CHECKBOX, "7")}
DERIVED = {seform.CHECKBOX: (seform.TEXT, "1")}  # tipo ausente no modelo -> (item, atributo) de onde clonar
IDENT = re.compile(r"^[a-z][a-z0-9_]{0,29}$")


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(w.capitalize() for w in re.findall(r"[A-Za-z0-9]+", plain))[:40] or "Secao"


def build_form(template: dict, idform: str, name: str, table: str, sections: list[dict]) -> dict:
    """sections: [{"title": "Solicitação", "id": "secSolicitacao", "fields": [{"id": "nome", "label": "Nome",
    "type": "text", "required": True}, {"id": "buscar", "label": "Buscar", "type": "button"},
    {"id": "tipo", "label": "Tipo", "type": "radio", "options": ["Entrega", "Coleta"]}]}].
    O "id" da seção (opcional; padrão "sec" + título) é o que as regras usam para exibir/ocultar a seção.
    table: identificador da tabela nova (minúsculas, sem espaço)."""
    if not IDENT.match(table):
        raise ValueError("identificador da tabela: minúsculas, números e _, começando por letra (até 30)")
    doc = copy.deepcopy(template)
    F = doc["form"]
    main = F["oidentity"]
    attrs_tpl, items_tpl = {}, {}
    for a in F["AttListData"].values():
        if a["oidentity"] == main:
            attrs_tpl.setdefault(a["fgtypeattribute"], a)
    for it in F["itemList"].values():
        if it["fgtype"] in (seform.PANEL, seform.LABEL) or it.get("oidattributemodel") in {a["oidattrmodel"] for a in attrs_tpl.values()}:
            items_tpl.setdefault(it["fgtype"], it)
    for need in (seform.PANEL, seform.LABEL):
        if need not in items_tpl:
            raise ValueError("o formulário-modelo precisa ter uma seção (FieldSet) e um título")

    F["entityList"] = {main: {**F["entityList"][main], "idname": table, "nmdisplayname": name, "dsdescription": "",
                              "txsqlinsert": f"INSERT INTO DYN{table.upper()} (OID, FGSYSTEM, NRVERSION, FGENABLED) VALUES (?, 0, 0, 1)"}}
    for k in ("referenceList", "referenceConfigFromList", "referenceConfigToList", "refSubForm"):
        F[k] = {}
    for k in ("dataSourceList", "datasetTypeList", "datasetList", "parameterDatasetList", "columnDatasetList",
              "queryList", "queryParamsList", "configParamDatasetList", "persistenceDatasetList",
              "formulaList", "efstructformEventList"):
        F[k] = []
    rev = next(iter(F["formData"].values()))
    rev.update(idform=idform, nmform=name, dsform=None, cdtranslation=None)
    F["entityList"][main]["cdtranslation"] = None
    F["nameRDM"] = secrets.token_hex(4)

    attrs, items, order, seen = {}, {}, [], set()
    title = copy.deepcopy(items_tpl[seform.PANEL])
    title.update(nmlabel="Cabeçalho", idstruct="secCabecalho", oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16))
    head = copy.deepcopy(items_tpl[seform.LABEL])
    head.update(nmlabel=name, oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16))
    order += [title, head]
    for sec in sections:
        panel = copy.deepcopy(items_tpl[seform.PANEL])
        sid = sec.get("id") or "sec" + _slug(sec["title"])
        if sid in seen:
            raise ValueError(f"identificador de seção repetido: {sid}")
        seen.add(sid)
        panel.update(nmlabel=sec["title"], idstruct=sid, oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16))
        order.append(panel)
        for f in sec["fields"]:
            kind = f.get("type", "text")
            if kind not in (*KINDS, "button", "radio"):
                raise ValueError(f"tipo de campo '{kind}' não suportado; use {sorted([*KINDS, 'button', 'radio'])}")
            if not IDENT.match(f["id"]) or f["id"] in seen:
                raise ValueError(f"identificador de campo inválido ou repetido: {f['id']}")
            seen.add(f["id"])
            if kind == "button":  # botão não tem coluna; é o título clonado com outro tipo
                it = copy.deepcopy(items_tpl[seform.LABEL])
                it.update(fgtype=seform.BUTTON, nmlabel=f["label"], idstruct=f["id"], oid=secrets.token_hex(16),
                          oidrefstruct=secrets.token_hex(16))
                order.append(it)
                continue
            if kind == "radio":  # grupo: um atributo numérico, um item por opção com o valor 1..n
                opts = f.get("options") or []
                if len(opts) < 2:
                    raise ValueError(f"opções '{f['label']}': informe ao menos 2 em 'options'")
                a = copy.deepcopy(attrs_tpl.get("3") or attrs_tpl["1"])
                a.update(fgtypeattribute="3", oid=secrets.token_hex(16), oidattrmodel=secrets.token_hex(16), idname=f["id"],
                         nmlabel=f["label"], cdtranslation=None, cdtranslationhelp=None, oidefaultvalue=None)
                attrs[a["oidattrmodel"]] = a
                cap = copy.deepcopy(items_tpl[seform.LABEL])
                cap.update(nmlabel=f["label"], oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16))
                order.append(cap)
                for i, opt in enumerate(opts, 1):
                    it = copy.deepcopy(items_tpl[seform.TEXT])
                    it.update(fgtype=seform.RADIO, oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16), nmlabel=opt,
                              idstruct=f"{f['id']}{i}", nmvalue=str(i), oidattributemodel=a["oidattrmodel"],
                              fgrequired="1" if f.get("required") else "2")
                    order.append(it)
                continue
            item_type, attr_type = KINDS[kind]
            src_item, src_attr = (item_type, attr_type) if item_type in items_tpl and attr_type in attrs_tpl \
                else DERIVED.get(item_type, (item_type, attr_type))
            if src_attr not in attrs_tpl or src_item not in items_tpl:
                raise ValueError(f"o formulário-modelo não tem um campo do tipo '{kind}'")
            a = copy.deepcopy(attrs_tpl[src_attr])
            a["fgtypeattribute"] = attr_type
            a.update(oid=secrets.token_hex(16), oidattrmodel=secrets.token_hex(16), idname=f["id"], nmlabel=f["label"],
                     cdtranslation=None, cdtranslationhelp=None)
            if a.get("oidefaultvalue"):
                a["oidefaultvalue"] = secrets.token_hex(16)
            attrs[a["oidattrmodel"]] = a
            it = copy.deepcopy(items_tpl[src_item])
            it.update(fgtype=item_type, oid=secrets.token_hex(16), oidrefstruct=secrets.token_hex(16), nmlabel=f["label"],
                      idstruct=f["id"], oidattributemodel=a["oidattrmodel"], fgrequired="1" if f.get("required") else "2")
            if kind == "textarea":
                it["vlheight"] = f"{float(f.get('height', 120)):.12f}"
            order.append(it)
    seform.layout(order)
    F["AttListData"] = attrs
    F["itemList"] = {it["oid"]: it for it in order}
    out = seform.remap_oids(doc, keep=set(F["categoryList"]))
    return out
