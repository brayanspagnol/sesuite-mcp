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
