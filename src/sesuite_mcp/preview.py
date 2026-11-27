"""Pré-visualização do layout de um formulário (.seform) em HTML, sem acessar o SE Suite.

Desenha cada item na posição e no tamanho gravados (layout absoluto do designer), com a aparência aproximada
da tela de execução: seções com título, rótulo acima do campo, caixas de texto, datas, opções e botões.
Itens fora da área visível (botões auxiliares, que os formulários reais escondem à direita) são omitidos.
"""
import html

from .formats import seform

LIMIT_X = 1400  # além disso ficam os itens auxiliares escondidos

CSS = """
body{margin:0;background:#eef1f4;font:12px Arial,Helvetica,sans-serif;color:#333}
.canvas{position:relative;margin:16px;background:#fff;box-shadow:0 1px 4px rgba(0,0,0,.15)}
.it{position:absolute;box-sizing:border-box;overflow:hidden}
.panel{border:1px solid #c9d1d9;border-radius:4px}
.panel>.legend{position:absolute;top:-1px;left:8px;padding:0 6px;background:#fff;font-weight:bold;color:#2f4f6f;transform:translateY(-50%)}
.label{display:flex;align-items:center;font-weight:bold;color:#2f4f6f}
.field>.cap{height:16px;line-height:16px;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
.field>.box{position:absolute;left:0;right:0;bottom:0;top:17px;border:1px solid #b7c0c8;border-radius:3px;background:#fff}
.req>.cap:after{content:' *';color:#c62828}
.date{overflow:visible}.date>.box:after{content:'\\1F4C5';position:absolute;right:-30px;top:2px;font-size:12px}
.list>.box:after{content:'\\25BE';position:absolute;right:6px;top:2px}
.check,.radio{display:flex;align-items:center;gap:5px}
.check:before{content:'';width:12px;height:12px;border:1px solid #8a959f;border-radius:2px;flex:none}
.radio:before{content:'';width:12px;height:12px;border:1px solid #8a959f;border-radius:50%;flex:none}
.button{display:flex;align-items:center;justify-content:center;background:#2f6fa7;color:#fff;border-radius:3px;font-weight:bold}
.grid{border:1px solid #b7c0c8;background:repeating-linear-gradient(#fff 0 22px,#f3f5f7 22px 44px)}
.other{border:1px dashed #b7c0c8;color:#888;display:flex;align-items:center;justify-content:center}
"""

_FIELD = {seform.TEXT: "", seform.TEXTAREA: "", seform.DATE: "date", seform.SELECT: "list", "18": "list",
          "15": "", "24": "", "27": ""}


def form_html(doc: dict, title: str | None = None) -> str:
    F = doc["form"]
    rev = next(iter(F["formData"].values()))
    num = lambda it, k: float(it.get(k) or 0)
    items = [it for it in F["itemList"].values() if num(it, "vlposx") < LIMIT_X and it.get("fghidden") != "1"]
    width = max((num(i, "vlposx") + num(i, "vlwidth") for i in items), default=800) + 15
    height = max((num(i, "vlposy") + num(i, "vlheight") for i in items), default=400) + 15
    out = []
    # seções primeiro (fundo), depois o resto por ordem de camada
    for it in sorted(items, key=lambda i: (i["fgtype"] != seform.PANEL, int(i.get("nrzindex") or 0))):
        t, label = it["fgtype"], html.escape(it.get("nmlabel") or "")
        style = (f"left:{num(it, 'vlposx'):.0f}px;top:{num(it, 'vlposy'):.0f}px;"
                 f"width:{num(it, 'vlwidth'):.0f}px;height:{num(it, 'vlheight'):.0f}px")
        req = " req" if it.get("fgrequired") == "1" else ""
        if t == seform.PANEL:
            out.append(f'<div class="it panel" style="{style}">' + (f'<span class="legend">{label}</span>' if label else "") + "</div>")
        elif t == seform.LABEL:  # o SE usa a fonte do item (título grande, instruções em 12)
            out.append(f'<div class="it label" style="{style};font-size:{num(it, "vlfontsize") or 12:.0f}px">{label}</div>')
        elif t in _FIELD:
            out.append(f'<div class="it field {_FIELD[t]}{req}" style="{style}"><div class="cap">{label}</div><div class="box"></div></div>')
        elif t == seform.CHECKBOX:
            out.append(f'<div class="it check{req}" style="{style}">{label}</div>')
        elif t == seform.RADIO:
            out.append(f'<div class="it radio{req}" style="{style}">{label}</div>')
        elif t == seform.BUTTON:
            out.append(f'<div class="it button" style="{style}">{label}</div>')
        elif t == seform.GRID:
            out.append(f'<div class="it grid" style="{style}"></div>')
        else:
            out.append(f'<div class="it other" style="{style}">{label or "tipo " + t}</div>')
    name = html.escape(title or f"{rev.get('idform')} - {rev.get('nmform')}")
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{name}</title><style>{CSS}</style></head>"
            f"<body><div class='canvas' style='width:{width:.0f}px;height:{height:.0f}px'>{''.join(out)}</div></body></html>")


_PROC_STYLE = {"1": "act", "5": "start", "34": "end", "8": "gw", "9": "gw", "23": "evt", "22": "evt", "40": "link",
               "41": "link", "10": "act", "81": "act"}


def process_html(doc: dict, scale: float = 1.0) -> str:
    """Desenho do processo (.procx) em SVG: raias, etapas, decisões, eventos e fluxos nas posições gravadas."""
    out = []
    for P in doc["data"]["PROCESS"][:1]:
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
                if label:
                    mx, my = pts[len(pts) // 2 - 1]
                    svg.append(f'<text x="{mx + 4}" y="{my - 4}" fill="#1f4e79" font-size="11">{html.escape(label)}</text>')
        for n in nodes.values():
            x, y, w, h = boxes[n["cdstruct"]]
            kind = _PROC_STYLE.get(n["fgtype"], "act")
            name = html.escape(n.get("nmactivity") or n.get("idstruct") or "")
            if kind == "act":
                svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{n.get("nmcolor") or "#cfe8f7"}" '
                           f'stroke="#5b7083"/><foreignObject x="{x}" y="{y}" width="{w}" height="{h}"><div xmlns='
                           f'"http://www.w3.org/1999/xhtml" style="display:flex;align-items:center;justify-content:center;'
                           f'height:100%;text-align:center;font:11px Arial;padding:2px">{name}</div></foreignObject>')
            elif kind == "gw":
                cx, cy = x + w / 2, y + h / 2
                svg.append(f'<polygon points="{cx},{y} {x + w},{cy} {cx},{y + h} {x},{cy}" fill="#f9c590" stroke="#cb7000"/>'
                           f'<text x="{cx}" y="{y - 4}" text-anchor="middle" font-size="11">{name}</text>')
            else:
                color = {"start": "#c8f0c8", "end": "#f5c2c2", "evt": "#fff3c4", "link": "#e3e3e3"}[kind]
                svg.append(f'<circle cx="{x + w / 2}" cy="{y + h / 2}" r="{min(w, h) / 2}" fill="{color}" stroke="#666" '
                           f'stroke-width="{3 if kind == "end" else 1.5}"/><text x="{x + w / 2}" y="{y + h + 13}" '
                           f'text-anchor="middle" font-size="10">{name}</text>')
        svg.append("</svg>")
        out.append("".join(svg))
    return f"<!doctype html><html><head><meta charset='utf-8'></head><body style='margin:0'>{''.join(out)}</body></html>"
