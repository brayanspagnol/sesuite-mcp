"""Pré-visualização do layout de um formulário (.seform) em HTML, sem acessar o SE Suite.

Desenha cada item na posição e no tamanho gravados (layout absoluto do designer), com a aparência aproximada
da tela de execução: seções com título, rótulo acima do campo, caixas de texto, datas, opções e botões.
Itens fora da área visível (botões auxiliares, que os formulários reais escondem à direita) são omitidos.
"""
import html
from string import Template

from .formats import procx, seform
from .rules import label_tokens, theme_tokens

LIMIT_X = 1400  # além disso ficam os itens auxiliares escondidos

CSS = """
body{margin:0;background:#e9edf1;font:12px "Open Sans","Noto Sans",Arial,sans-serif;color:#333}
.canvas{position:relative;margin:16px;background:#fff;box-shadow:0 1px 4px rgba(0,0,0,.15)}
.it{position:absolute;box-sizing:border-box;overflow:hidden}
.panel,.label{overflow:visible}
.panel>.frame{position:absolute;left:0;right:0;bottom:0;top:0;border:1px solid #c9d1d9;border-radius:4px}
.panel.lg>.frame{top:8px}
.panel>.legend{position:absolute;top:0;left:8px;padding:0 4px;background:#fff;line-height:16px;white-space:nowrap}
.label{line-height:1.35}
.field>.cap{height:16px;line-height:16px;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
.field>.box{position:absolute;left:0;right:0;bottom:0;top:17px;border:1px solid #9fb3c8;border-radius:2px;background:#fff}
.ta>.box{top:18px;overflow:hidden}
.ta>.box:after{content:'0/4000';position:absolute;left:0;right:0;bottom:0;height:15px;line-height:15px;background:#eceff2;border-top:1px solid #d5dbe1;font-size:10px;text-align:right;padding-right:4px;color:#777}
.ro>.box{background:#eceff2}
.rq{color:#c62828;font-style:normal}.hl{color:#1f6fb2;font-style:normal;font-size:11px}
.date{overflow:visible}.date>.cap{width:calc(100% + 36px)}.date>.box:after{content:'\\1F4C5';position:absolute;right:-30px;top:2px;font-size:12px}
.list>.box:after{content:'\\25BE';position:absolute;right:6px;top:2px}
.check,.radio{display:flex;align-items:center;gap:5px;white-space:nowrap}
.check:before{content:'';width:12px;height:12px;border:1px solid #8a959f;border-radius:2px;flex:none;background:#fff}
.radio:before{content:'';width:12px;height:12px;border:1px solid #8a959f;border-radius:50%;flex:none;background:#fff}
.ro.check:before,.ro.radio:before{background:#e4e8ec;border-color:#b8c2cc}
.on.radio:before{background:radial-gradient(#1f6fb2 0 3px,#fff 4px)}.on.check:before{background:#1f6fb2}
.button{display:flex;align-items:center;justify-content:center;background:#e8e8e8;border:1px solid #999;border-radius:3px}
.grid{border:1px solid #b7c0c8;background:repeating-linear-gradient(#fff 0 22px,#f3f5f7 22px 44px)}
.grid>.gt{height:22px;line-height:22px;padding:0 6px;background:#eceff2;font-weight:600}
.grid>.gh{display:flex;height:22px;line-height:22px;background:#f7f9fa;border-bottom:1px solid #b7c0c8}
.grid>.gh>span{flex:none;box-sizing:border-box;padding:0 6px;border-right:1px solid #dde3ea;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.other{border:1px dashed #b7c0c8;color:#888;display:flex;align-items:center;justify-content:center}
"""

# o mesmo tema de rules.theme_css, traduzido para as classes desta prévia
THEMED = Template("""
.themed .panel>.frame{border:0;border-radius:0}
.themed .panel>.legend{left:10px;right:10px;padding:0 0 3px;line-height:16px;border-bottom:1px solid $line;color:$ink_2;font-weight:600}
.themed .panel.sec>.legend{color:$brand_dark;font-size:14px;line-height:18px;border-bottom-color:$tint_line}
.themed .panel.head>.frame{border-bottom:2px solid $accent}
.themed .panel.hbox>.frame{border:1px solid $line;border-radius:3px}
.themed .label,.themed .field>.cap,.themed .check,.themed .radio{color:$ink_2}
.themed .title{color:$ink;font-weight:600}
.themed .field>.box{border-color:$field;border-radius:3px}
.themed .ro>.box{background:$surface;border-color:$line}
.themed .status>.box{background:$tint;border-color:$tint_line;border-radius:3px}
.themed .on.radio:before{background:radial-gradient($brand 0 3px,#fff 4px)}.themed .on.check:before{background:$brand}
.themed .button{background:$brand;border:1px solid $brand;color:#fff;font-weight:600;border-radius:3px}
""")

_FIELD = {seform.TEXT: "", seform.TEXTAREA: "ta", seform.DATE: "date", seform.SELECT: "list", "18": "list",
          "15": "", "24": "", "27": ""}
_PANEL = {"secCabecalho": " head", "secDadosCabecalho": " hbox"}


def form_html(doc: dict, title: str | None = None, theme: dict | None = None) -> str:
    """Com o botão cssTema no formulário, desenha com o tema que a regra {"theme": ...} aplica: as cores gravadas
    no rótulo dele, trocadas pelas de theme (os mesmos tokens da regra)."""
    F = doc["form"]
    rev = next(iter(F["formData"].values()))
    attrs = {a["oidattrmodel"]: a for a in F["AttListData"].values()}
    carrier = next((it for it in F["itemList"].values() if it.get("idstruct") == "cssTema"), None)
    themed = carrier is not None
    css = CSS + (THEMED.substitute(theme_tokens(**{**label_tokens(carrier.get("nmlabel")), **(theme or {})})) if themed else "")
    num = lambda it, k: float(it.get(k) or 0)
    items = [it for it in F["itemList"].values() if num(it, "vlposx") < LIMIT_X and it.get("fghidden") != "1"]
    width = max((num(i, "vlposx") + num(i, "vlwidth") for i in items), default=800) + 15
    height = max((num(i, "vlposy") + num(i, "vlheight") for i in items), default=400) + 15
    out = []
    # seções primeiro (fundo), depois o resto por ordem de camada
    for it in sorted(items, key=lambda i: (i["fgtype"] != seform.PANEL, int(i.get("nrzindex") or 0))):
        t, label, ident = it["fgtype"], html.escape(it.get("nmlabel") or ""), it.get("idstruct") or ""
        style = (f"left:{num(it, 'vlposx'):.0f}px;top:{num(it, 'vlposy'):.0f}px;"
                 f"width:{num(it, 'vlwidth'):.0f}px;height:{num(it, 'vlheight'):.0f}px")
        a = attrs.get(it.get("oidattributemodel") or "") or {}
        on = a.get("fgdefaultvalue") == "1" or (it.get("nmvalue") or "x") == a.get("bndefaultvalue")  # valor padrão
        cls = (" req" if it.get("fgrequired") == "1" else "") + (" ro" if it.get("fgenabled") == "2" else "") + \
            (" status" if ident == "status" else "") + (" on" if on else "")
        marks = (' <i class="rq">*</i>' if it.get("fgrequired") == "1" else "") + \
            (' <i class="hl">&#9432;</i>' if a.get("dshelp") else "")
        if t == seform.PANEL:  # a borda do quadro passa no meio da legenda, como no fieldset do SE
            kind = (" lg" if label else "") + (" sec" if ident.startswith("sec") else "") + _PANEL.get(ident, "")
            out.append(f'<div class="it panel{kind}" style="{style}"><div class="frame"></div>' +
                       (f'<span class="legend">{label}</span>' if label else "") + "</div>")
        elif t == seform.LABEL:  # o SE usa a fonte do item (título grande, instruções em 12)
            kind = " title" if ident == "lblTitulo" else ""
            out.append(f'<div class="it label{kind}" style="{style};font-size:{num(it, "vlfontsize") or 12:.0f}px">{label}</div>')
        elif t in _FIELD:
            out.append(f'<div class="it field {_FIELD[t]}{cls}" style="{style}"><div class="cap">{label}{marks}</div>'
                       '<div class="box"></div></div>')
        elif t == seform.CHECKBOX:
            out.append(f'<div class="it check{cls}" style="{style}">{label}{marks}</div>')
        elif t == seform.RADIO:
            out.append(f'<div class="it radio{cls}" style="{style}">{label}</div>')
        elif t == seform.BUTTON:
            out.append(f'<div class="it button" style="{style}">{label}</div>')
        elif t == seform.GRID:  # título e cabeçalho com as colunas mostradas (gridForm)
            cols = sorted((c for c in (F.get("gridForm") or {}).values() if c["oidstructform"] == it["oid"]),
                          key=lambda c: int(c["nrorderfield"]))
            head = "".join(f'<span style="width:{float(c["vlwidth"] or 100):.0f}px">'
                           f'{html.escape(c["idtitle"] or (attrs.get(c["oidattributemodel"]) or {}).get("idname") or "")}</span>'
                           for c in cols)
            out.append(f'<div class="it grid" style="{style}"><div class="gt">{label}{marks}</div><div class="gh">{head}</div></div>')
        else:
            out.append(f'<div class="it other" style="{style}">{label or "tipo " + t}</div>')
    name = html.escape(title or f"{rev.get('idform')} - {rev.get('nmform')}")
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{name}</title><style>{css}</style></head>"
            f"<body><div class='canvas{' themed' if themed else ''}' style='width:{width:.0f}px;height:{height:.0f}px'>"
            f"{''.join(out)}</div></body></html>")


_PROC_STYLE = {"1": "act", "5": "start", "34": "end", "8": "gw", "9": "gw", "23": "evt", "22": "evt", "40": "link",
               "41": "link", "10": "act", "81": "act"}


def process_html(doc: dict, scale: float = 1.0) -> str:
    """Desenho do processo (.procx) em SVG: raias, etapas, decisões, eventos e fluxos nas posições gravadas."""
    out = []
    for P in [procx.main_process(doc)]:  # num pacote com subprocesso, o pai (não o filho)
        nodes = {**P["itemList"], **P["eventList"], **P["elmStructList"]}
        xy = lambda s: tuple(float(v) for v in s.split(","))
        boxes = {}
        for n in nodes.values():
            (x, y), (w, h) = xy(n["nmpositionxpdl"]), xy(n["nmsize"])
            boxes[n["cdstruct"]] = (x, y, w, h)
        lanes = [(xy(l["nmpositionxpdl"]), xy(l["nmsize"]), l.get("nmlane") or "") for l in P["laneList"].values()]
        W = max([x + w for (x, _), (w, _), _ in lanes] + [b[0] + b[2] for b in boxes.values()]) + 20
        H = max([y + h for (_, y), (_, h), _ in lanes] + [b[1] + b[3] for b in boxes.values()]) + 20
        svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W * scale:.0f}" height="{H * scale:.0f}" '
               f'viewBox="0 0 {W:.0f} {H:.0f}" font-family="Arial" font-size="12">',
               '<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
               '<path d="M0,0 L8,4 L0,8 z" fill="#555"/></marker></defs><rect width="100%" height="100%" fill="#fff"/>']
        for (x, y), (w, h), name in lanes:
            svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#fafbfc" stroke="#9aa5b1"/>'
                       f'<rect x="{x}" y="{y}" width="{w}" height="28" fill="#dde3ea" stroke="#9aa5b1"/>'
                       f'<text x="{x + w / 2}" y="{y + 18}" text-anchor="middle" font-weight="bold">{html.escape(name)}</text>')
        for f in P["sequenceFlowList"].values():
            if f.get("fghidden") == "1":  # ligação entre links: o SE não desenha
                continue
            pts = [xy(p) for p in (f.get("nmpositionxpdl") or "").split(";") if p]
            if len(pts) < 2 and f["cdstructfrom"] in boxes and f["cdstructto"] in boxes:
                a, b = boxes[f["cdstructfrom"]], boxes[f["cdstructto"]]
                pts = [(a[0] + a[2] / 2, a[1] + a[3] / 2), (b[0] + b[2] / 2, b[1] + b[3] / 2)]
            if len(pts) >= 2:
                svg.append(f'<polyline points="{" ".join(f"{x},{y}" for x, y in pts)}" fill="none" stroke="#555" '
                           f'stroke-width="1.5" marker-end="url(#a)"/>')
                label = f.get("nmflow") or f.get("idflow")
                if label and f.get("fglabelhide") == "2":  # o SE só mostra o rótulo com fglabelhide 2
                    lx, ly = xy(f["nmpositionlabel"]) if f.get("nmpositionlabel") else pts[len(pts) // 2 - 1]
                    svg.append(f'<text x="{lx}" y="{ly + 11}" fill="#1f4e79" font-size="11">{html.escape(label)}</text>')
        for n in nodes.values():
            x, y, w, h = boxes[n["cdstruct"]]
            kind = _PROC_STYLE.get(n["fgtype"], "act")
            name = html.escape(n.get("nmactivity") or n.get("idstruct") or "")
            fill, stroke = n.get("nmcolor"), n.get("nmbordercolor")
            sw = float(n.get("nrbordersize") or 1.5) or 0
            cx, cy = x + w / 2, y + h / 2
            if kind == "act":
                svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill or "#cfe8f7"}" '
                           f'stroke="{stroke or "#5b7083"}" stroke-width="{sw}"/><foreignObject x="{x}" y="{y}" width="{w}" '
                           f'height="{h}"><div xmlns="http://www.w3.org/1999/xhtml" style="display:flex;align-items:center;'
                           f'justify-content:center;height:100%;text-align:center;font:11px Arial;padding:2px">{name}</div>'
                           f'</foreignObject>')
                continue
            if kind == "gw":
                svg.append(f'<polygon points="{cx},{y} {x + w},{cy} {cx},{y + h} {x},{cy}" fill="{fill or "#f9c590"}" '
                           f'stroke="{stroke or "#cb7000"}" stroke-width="{sw}"/>')
            else:
                color = {"start": "#c8f0c8", "end": "#f5c2c2", "evt": "#fff3c4", "link": "#e3e3e3"}[kind]
                svg.append(f'<circle cx="{cx}" cy="{cy}" r="{min(w, h) / 2}" fill="{fill or color}" '
                           f'stroke="{stroke or "#666"}" stroke-width="{3 if kind == "end" else sw}"/>')
                if kind == "link":  # seta do link: cheia no envio, vazada no recebimento
                    svg.append(f'<polygon points="{cx - 9},{cy - 4} {cx + 1},{cy - 4} {cx + 1},{cy - 9} {cx + 10},{cy} '
                               f'{cx + 1},{cy + 9} {cx + 1},{cy + 4} {cx - 9},{cy + 4}" stroke="#335" stroke-width="1.2" '
                               f'fill="{"#335" if n["fgtype"] == "40" else "#fff"}"/>')
            # rótulo como no SE: largura nmsizelabel, acima (13), dentro (9) ou abaixo (11)
            lw, pos = float(n.get("nmsizelabel") or 100), n.get("fgposlabel")
            ly, va = (y - 64, "flex-end") if pos == "13" else (cy - 30, "center") if pos == "9" else (y + h + 2, "flex-start")
            svg.append(f'<foreignObject x="{cx - lw / 2}" y="{ly}" width="{lw}" height="62"><div xmlns="http://www.w3.org/1999/'
                       f'xhtml" style="display:flex;align-items:{va};justify-content:center;height:100%;text-align:center;'
                       f'font:11px Arial;line-height:13px">{name}</div></foreignObject>')
        svg.append("</svg>")
        out.append("".join(svg))
    return f"<!doctype html><html><head><meta charset='utf-8'></head><body style='margin:0'>{''.join(out)}</body></html>"
