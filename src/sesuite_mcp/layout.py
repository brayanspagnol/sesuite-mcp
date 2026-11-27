"""Motor de layout dos formulários gerados: grade de 12 colunas, no padrão dos formulários grandes do SE.

Recebe uma árvore de nós (seções, grupos, campos) que já carregam o item do designer e devolve os itens com
posição e tamanho (vlposx, vlposy, vlwidth, vlheight) e ordem de tabulação. Medidas observadas em formulários
reais: área útil de 800 a 1000 px, linhas de 40 px (rótulo + caixa), 4 a 6 campos por linha, seções com título
e subgrupos lado a lado.
"""
import math
import re
import unicodedata
from dataclasses import dataclass, field

COLS, GAP, PAD, LEGEND, ROW_GAP, SECTION_GAP, MARGIN = 12, 10, 12, 26, 10, 14, 15
FIELD_H, LINE_H, CAPTION_H, CHAR_W = 40, 24, 18, 7.0
DATE_ICONS, HOUR_W = 40, 70  # o SE desenha calendário e limpar fora da caixa da data; hora tem largura própria
TITLE_FONT, TEXT_FONT = 20, 12
# largura padrão em colunas por tipo de nó
SPAN = {"text": 4, "number": 2, "date": 2, "hour": 2, "checkbox": 3, "button": 2, "radio": 12, "textarea": 12,
        "note": 12, "group": 12}
SIZES = {"xs": 2, "s": 3, "m": 4, "l": 6, "xl": 8, "full": 12}


@dataclass
class Node:
    kind: str                      # text, number, date, hour, checkbox, button, radio, textarea, note, group
    items: list = field(default_factory=list)   # itens do designer (radio: legenda + opções; group: o painel)
    children: list = field(default_factory=list)
    size: object = None
    newline: bool = False
    height: float | None = None    # texto longo
    label: str = ""


def _fmt(v: float) -> str:
    return f"{v:.12f}"


def _put(it: dict, x: float, y: float, w: float, h: float):
    it.update(vlposx=_fmt(x), vlposy=_fmt(y), vlwidth=_fmt(w), vlheight=_fmt(h))


def _text_w(text: str) -> float:
    return len(text or "") * CHAR_W


# tamanho pelo assunto do campo, quando o "size" não vem (padrões dos formulários reais)
_GUESS = [
    (2, r"\b(cep|uf|ramal|km|qtd|quantidade|n[ºo°]?\.?|numero|num|codigo|cod|idade|ano|sigla|dv|digito|placa)\b"),
    (3, r"\b(telefone|celular|fone|whats\w*|cpf|cnpj|rg|valor|preco|r\$|matricula|pedido|nota fiscal|nf|"
        r"cidade|bairro|area|setor|departamento|filial|regiao|status|situacao|prioridade|login|usuario|cargo|funcao)\b"),
    (6, r"\b(nome|razao social|e-?mail|endereco|rua|logradouro|responsavel|solicitante|cliente|fornecedor|"
        r"empresa|titulo|assunto|produto|equipamento|contato)\b"),
]


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


def guess_span(kind: str, label: str) -> int:
    if kind not in ("text", "number"):
        return SPAN.get(kind, 4)
    words = _plain(label)
    # vale a palavra-chave que aparece primeiro: "Código do cliente" é um código, "Nome do cliente" é um nome
    hits = [(m.start(), span) for span, pattern in _GUESS for m in [re.search(pattern, words)] if m]
    return min(hits)[1] if hits else SPAN.get(kind, 4)


def span_of(node: Node, col_w: float) -> int:
    s = node.size
    span = SIZES.get(s, s) if s is not None else guess_span(node.kind, node.label)
    if not isinstance(span, int) or not 1 <= span <= COLS:
        raise ValueError(f"tamanho inválido '{s}': use {sorted(SIZES)} ou um número de 1 a 12")
    if node.kind in ("text", "number", "date", "hour", "checkbox", "button") and node.label:
        # o rótulo não pode ficar cortado: alarga até caber (o SE corta com reticências)
        need = _text_w(node.label) + (24 if node.kind in ("checkbox", "button") else 4)
        while span < COLS and span * col_w + (span - 1) * GAP < need:
            span += 1
    return span


def _input_w(kind: str, w: float) -> float:
    return w - DATE_ICONS if kind == "date" else min(w, HOUR_W) if kind == "hour" else w


def _place(node: Node, x: float, y: float, w: float) -> float:
    """Posiciona o nó na caixa (x, y, w) e devolve a altura usada."""
    k = node.kind
    if k in ("text", "number", "date", "hour"):
        _put(node.items[0], x, y, _input_w(k, w), FIELD_H)
        return FIELD_H
    if k == "textarea":
        h = node.height or 100
        _put(node.items[0], x, y, w, h)
        return h
    if k == "checkbox":  # alinhada com as caixas dos campos da mesma linha
        _put(node.items[0], x, y + CAPTION_H, w, 22)
        return FIELD_H
    if k == "button":
        _put(node.items[0], x, y + CAPTION_H - 4, w, 26)
        return FIELD_H
    if k == "note":
        node.items[0]["vlfontsize"] = _fmt(TEXT_FONT)
        lines = max(1, math.ceil(_text_w(node.label) / max(w, 1)))
        h = lines * CAPTION_H + 4
        _put(node.items[0], x, y, w, h)
        return h
    if k == "radio":  # legenda e opções em linha, quebrando quando não cabem
        caption, options = node.items[0], node.items[1:]
        caption["vlfontsize"] = _fmt(TEXT_FONT)
        _put(caption, x, y, w, CAPTION_H)
        cx, cy = x, y + CAPTION_H + 4
        for it in options:
            ow = min(w, _text_w(it["nmlabel"]) + 30)
            if cx > x and cx + ow > x + w:
                cx, cy = x, cy + LINE_H
            _put(it, cx, cy, ow, 20)
            cx += ow + 16
        return cy + LINE_H - y
    if k == "group":
        panel = node.items[0]
        top = LEGEND if panel.get("nmlabel") else PAD
        inner = _grid(node.children, x + PAD, y + top, w - 2 * PAD)
        h = top + inner + PAD
        _put(panel, x, y, w, h)
        return h
    raise ValueError(f"nó desconhecido: {k}")


def _grid(nodes: list[Node], x0: float, y0: float, width: float) -> float:
    """Distribui os nós em linhas de 12 colunas; devolve a altura total."""
    col_w = (width - (COLS - 1) * GAP) / COLS
    col, row_y, row_h, row_groups = 0, y0, 0.0, []

    def close_row():  # subgrupos da mesma linha ficam com a mesma altura
        for g in row_groups:
            g["vlheight"] = _fmt(row_h)

    for n in nodes:
        span = span_of(n, col_w)
        if col and (n.newline or col + span > COLS):
            close_row()
            row_y, col, row_h, row_groups = row_y + row_h + ROW_GAP, 0, 0.0, []
        x = x0 + col * (col_w + GAP)
        row_h = max(row_h, _place(n, x, row_y, span * col_w + (span - 1) * GAP))
        if n.kind == "group":
            row_groups.append(n.items[0])
        col += span
    close_row()
    return row_y + row_h - y0 if nodes else 0.0


def layout(header: dict, sections: list[Node], aux: Node | None, width: float = 900) -> list[dict]:
    """header: {"panel", "title", "image" (opcional), "box" (painel opcional), "fields": [itens]}.
    Devolve todos os itens na ordem de tabulação."""
    y = MARGIN
    # cabeçalho: logo à esquerda, título ao centro, quadro de dados à direita
    box_w = 190 if header.get("fields") else 0
    fields_h = len(header.get("fields") or []) * (FIELD_H + 4)
    head_h = max(110, fields_h + 2 * PAD + 4)
    _put(header["panel"], MARGIN, y, width, head_h)
    left = MARGIN + PAD
    if header.get("image"):
        _put(header["image"], left, y + (head_h - 80) / 2, 220, 80)
        left += 232
    right = MARGIN + width - PAD - (box_w + PAD if box_w else 0)
    header["title"]["vlfontsize"] = _fmt(TITLE_FONT)
    tw = min(right - left, len(header["title"].get("nmlabel") or "") * TITLE_FONT * 0.55 + 20)  # centralizado
    _put(header["title"], left + (right - left - tw) / 2, y + (head_h - 40) / 2, tw, 40)
    if box_w:
        bx = MARGIN + width - PAD - box_w
        _put(header["box"], bx, y + PAD / 2, box_w, head_h - PAD)
        for i, it in enumerate(header["fields"]):
            kind = {"14": "date", "15": "hour"}.get(it["fgtype"], "text")
            _put(it, bx + 10, y + PAD / 2 + 8 + i * (FIELD_H + 4), _input_w(kind, box_w - 20), FIELD_H)
    y += head_h + SECTION_GAP
    for sec in sections:
        y += _place(sec, MARGIN, y, width) + SECTION_GAP
    if aux and aux.children:  # área auxiliar à direita, fora da área visível (padrão dos formulários reais)
        _place(aux, MARGIN + width + 60, MARGIN, 320)
    ordered = [header["panel"], *filter(None, [header.get("image"), header["title"], header.get("box")]),
               *header.get("fields", [])]

    def walk(n: Node):
        ordered.extend(n.items)
        for c in n.children:
            walk(c)
    for n in [*sections, *([aux] if aux and aux.children else [])]:
        walk(n)
    tab = 1
    for it in ordered:  # tabulação em ordem de leitura dentro de cada bloco
        if it.get("oidattributemodel") or it.get("fgtype") in ("23",):
            it["nrtaborder"] = str(tab)
            tab += 1
    return ordered
