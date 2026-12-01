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

COLS, GAP, PAD, LEGEND, ROW_GAP, SECTION_GAP, MARGIN = 12, 10, 12, 28, 10, 18, 15
FIELD_H, LINE_H, CAPTION_H, CHAR_W = 40, 24, 18, 7.0
DATE_ICONS, HOUR_W = 40, 70  # o SE desenha calendário e limpar fora da caixa da data; hora tem largura própria
TITLE_FONT, TEXT_FONT, OPT_GAP = 20, 12, 16
# largura padrão em colunas por tipo de nó
SPAN = {"text": 4, "list": 4, "number": 2, "date": 2, "hour": 2, "checkbox": 3, "button": 2, "radio": 12, "textarea": 12,
        "grid": 12, "note": 12, "group": 12}
SIZES = {"xs": 2, "s": 3, "m": 4, "l": 6, "xl": 8, "full": 12}
MIN_BOX = {"text": 60, "list": 80, "number": 60, "date": 85 + DATE_ICONS, "hour": HOUR_W}  # caixa mínima em px (dd/mm/aaaa)
GROW = ("text", "list", "textarea", "radio", "note", "group")  # recebem as colunas que sobram na linha; número e data não


@dataclass
class Node:
    kind: str                      # text, list, number, date, hour, checkbox, button, radio, textarea, grid, note, group
    items: list = field(default_factory=list)   # itens do designer (radio: legenda + opções; group: o painel)
    children: list = field(default_factory=list)
    size: object = None
    newline: bool = False
    height: float | None = None    # texto longo e grade
    label: str = ""
    columns: int | None = None     # opções: colunas fixas
    font: float | None = None      # nota: tamanho da fonte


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


def _min_span(node: Node, col_w: float) -> int:
    """Menor largura em colunas com o rótulo inteiro (o SE corta com reticências) e a caixa utilizável."""
    need = MIN_BOX.get(node.kind, 0)
    if node.kind in ("text", "list", "number", "date", "hour", "checkbox", "button") and node.label:
        need = max(need, _text_w(node.label) + (24 if node.kind in ("checkbox", "button") else 4))
    return min(COLS, max(1, math.ceil((need + GAP) / (col_w + GAP))))


def span_of(node: Node, col_w: float) -> int:
    s = node.size
    span = SIZES.get(s, s) if s is not None else guess_span(node.kind, node.label)
    if not isinstance(span, int) or not 1 <= span <= COLS:
        raise ValueError(f"tamanho inválido '{s}': use {sorted(SIZES)} ou um número de 1 a 12")
    return max(span, _min_span(node, col_w))


def _input_w(kind: str, w: float) -> float:
    return w - DATE_ICONS if kind == "date" else min(w, HOUR_W) if kind == "hour" else w


def _place(node: Node, x: float, y: float, w: float) -> float:
    """Posiciona o nó na caixa (x, y, w) e devolve a altura usada."""
    k = node.kind
    if k in ("text", "list", "number", "date", "hour"):
        _put(node.items[0], x, y, _input_w(k, w), FIELD_H)
        return FIELD_H
    if k in ("textarea", "grid"):
        h = node.height or (200 if k == "grid" else 100)
        _put(node.items[0], x, y, w, h)
        return h
    if k == "checkbox":  # alinhada com as caixas dos campos da mesma linha
        _put(node.items[0], x, y + CAPTION_H, w, 22)
        return FIELD_H
    if k == "button":
        _put(node.items[0], x, y + CAPTION_H - 4, w, 26)
        return FIELD_H
    if k == "note":
        font = node.font or TEXT_FONT
        node.items[0]["vlfontsize"] = _fmt(font)
        lines = max(1, math.ceil(_text_w(node.label) * font / TEXT_FONT / max(w, 1)))
        h = lines * math.ceil(font * 1.5) + 4
        _put(node.items[0], x, y, w, h)
        return h
    if k == "radio":  # legenda e opções: em linha quando cabem, senão em colunas iguais
        caption, options = node.items[0], node.items[1:]
        caption["vlfontsize"] = _fmt(TEXT_FONT)
        _put(caption, x, y, w, CAPTION_H)
        widths = [_text_w(it["nmlabel"]) + 30 for it in options]
        inline = not node.columns and sum(widths) + OPT_GAP * (len(widths) - 1) <= w
        cols = len(widths) if inline else node.columns or max(1, int((w + OPT_GAP) // (max(widths) + OPT_GAP)))
        cw = (w - OPT_GAP * (cols - 1)) / cols
        cx = x
        for i, (it, ow) in enumerate(zip(options, widths)):
            r, c = divmod(i, cols)
            ox = cx if inline else x + c * (cw + OPT_GAP)
            _put(it, ox, y + CAPTION_H + 4 + r * LINE_H, ow if inline else cw, 20)
            cx += ow + OPT_GAP
        return CAPTION_H + 4 + math.ceil(len(options) / cols) * LINE_H
    if k == "group":
        panel = node.items[0]
        top = LEGEND if panel.get("nmlabel") else PAD
        inner = _grid(node.children, x + PAD, y + top, w - 2 * PAD)
        h = top + inner + PAD
        _put(panel, x, y, w, h)
        return h
    raise ValueError(f"nó desconhecido: {k}")


def _rows(nodes: list[Node], col_w: float) -> list[list[list]]:
    """Quebra os nós em linhas de 12 colunas ([[nó, colunas], ...]) sem deixar buraco no fim da linha:
    um campo de texto que passa por uma coluna encolhe para caber, e o que sobra vai para os nós flexíveis."""
    rows, col = [[]], 0
    for n in nodes:
        span = span_of(n, col_w)
        if col and (n.newline or col + span > COLS):
            free = COLS - col
            if not n.newline and n.kind in ("text", "number") and free == span - 1 and free >= _min_span(n, col_w):
                span = free
            else:
                rows.append([])
                col = 0
        rows[-1].append([n, span])
        col += span
    for row in rows:  # bordas alinhadas entre as linhas (linha de um nó só fica como está)
        grow = sorted((c for c in row if c[0].kind in GROW), key=lambda c: -c[1])
        if len(row) > 1 and grow:
            for i in range(COLS - sum(s for _, s in row)):
                grow[i % len(grow)][1] += 1
    return rows


def _grid(nodes: list[Node], x0: float, y0: float, width: float) -> float:
    """Distribui os nós em linhas de 12 colunas; devolve a altura total."""
    if not nodes:
        return 0.0
    col_w = (width - (COLS - 1) * GAP) / COLS
    row_y = y0
    for row in _rows(nodes, col_w):
        col, row_h = 0, 0.0
        for n, span in row:
            row_h = max(row_h, _place(n, x0 + col * (col_w + GAP), row_y, span * col_w + (span - 1) * GAP))
            col += span
        for n, _ in row:  # subgrupos da mesma linha ficam com a mesma altura
            if n.kind == "group":
                n.items[0]["vlheight"] = _fmt(row_h)
        row_y += row_h + ROW_GAP
    return row_y - ROW_GAP - y0


def layout(header: dict, sections: list[Node], aux: Node | None, width: float = 900) -> list[dict]:
    """header: {"panel", "title", "image" (opcional), "box" (painel opcional), "fields": [itens]}.
    Devolve todos os itens na ordem de tabulação."""
    y = MARGIN
    # cabeçalho: logo à esquerda, título ao centro, quadro de dados à direita (com mais de 2 campos, em pares)
    fields = header.get("fields") or []
    pairs = len(fields) > 2
    box_w = (300 if pairs else 190) if fields else 0
    box_h = (math.ceil(len(fields) / 2) if pairs else len(fields)) * (FIELD_H + 6) + 14
    head_h = max(110, box_h + PAD)
    _put(header["panel"], MARGIN, y, width, head_h)
    left = MARGIN + PAD
    if header.get("image"):
        _put(header["image"], left, y + (head_h - 80) / 2, 220, 80)
        left += 232
    right = MARGIN + width - PAD - (box_w + PAD if box_w else 0)
    title = header["title"]
    title["vlfontsize"] = _fmt(TITLE_FONT)
    text_w = len(title.get("nmlabel") or "") * TITLE_FONT * 0.55
    tw = min(right - left, text_w + 20)  # centralizado; quebra em linhas quando não cabe
    th = math.ceil(text_w / max(tw - 20, 1)) * TITLE_FONT * 1.4
    _put(title, left + (right - left - tw) / 2, y + (head_h - th) / 2, tw, th)
    if box_w:
        bx, by = MARGIN + width - PAD - box_w, y + (head_h - box_h) / 2
        _put(header["box"], bx, by, box_w, box_h)
        cw = (box_w - 30) / 2 if pairs else box_w - 20
        for i, it in enumerate(fields):
            r, c = divmod(i, 2) if pairs else (i, 0)
            w = box_w - 20 if pairs and c == 0 and i == len(fields) - 1 else cw
            kind = {"14": "date", "15": "hour"}.get(it["fgtype"], "text")
            _put(it, bx + 10 + c * (cw + 10), by + 8 + r * (FIELD_H + 6), _input_w(kind, w), FIELD_H)
    y += head_h + SECTION_GAP
    for sec in sections:
        y += _place(sec, MARGIN, y, width) + SECTION_GAP
    if aux and aux.children:  # área auxiliar à direita, fora da área visível (padrão dos formulários reais)
        _place(aux, MARGIN + width + 60, MARGIN, 320)
    # camadas: seção embaixo, subgrupo e quadro por cima dela, campos, logo e título por cima de tudo
    header["panel"]["nrzindex"] = "1"
    for it in filter(None, [header.get("image"), title, *fields]):
        it["nrzindex"] = "5"
    if header.get("box"):
        header["box"]["nrzindex"] = "2"
    ordered = [header["panel"], *filter(None, [header.get("image"), title, header.get("box")]), *fields]

    def walk(n: Node, depth: int):
        for i, it in enumerate(n.items):
            it["nrzindex"] = str(min(depth, 4) if n.kind == "group" and i == 0 else 5)
        ordered.extend(n.items)
        for c in n.children:
            walk(c, depth + 1)
    for n in [*sections, *([aux] if aux and aux.children else [])]:
        walk(n, 1)
    tab = 1
    for it in ordered:  # tabulação em ordem de leitura dentro de cada bloco
        if it.get("oidattributemodel") or it.get("oidreference") or it.get("fgtype") in ("23",):
            it["nrtaborder"] = str(tab)
            tab += 1
    return ordered
