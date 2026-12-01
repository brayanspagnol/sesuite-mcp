"""Desenho dos processos (gerados e alterados): tipos de elemento, padrão visual, medidas e as contas de traçado."""

ACT, START, END, XOR, LINK_SEND, LINK_RECV, MSG = "1", "5", "34", "9", "40", "41", "23"
# padrão visual dos processos reais (preenchimento, borda, espessura): etapa azul, decisão laranja, início amarelo,
# fim vermelho; links azuis sem borda e, para cancelar, vermelhos
STYLE = {ACT: ("#8FD9ED", "#0078B3", "2"), XOR: ("#F9C590", "#CB7000", "4"), START: ("#FBEE8C", "#D1AB00", "2"),
         END: ("#F3A28A", "#B02200", "2"), "link": ("#8FD9ED", "#FFFFFF", "0"), "cancel": ("#F3A28A", "#B02200", "2"),
         "sub": ("#E5E5E5", "#CCCCCC", "2"),  # subprocesso: caixa cinza, como nos reais
         "system": ("#CCCCCC", "#999999", "2")}  # atividade de sistema (integração), como nos reais
BELOW, ABOVE, CENTER = "11", "13", "9"  # posição do rótulo (fgposlabel): abaixo, acima, dentro
LANE_W, CANCEL_W, ROW_H, AW, AH, EV, LABEL_W = 340, 240, 190, 130, 80, 40, 100


def _text_box(text: str, cx: float, cy: float, pos: str, width: float = LABEL_W) -> tuple:
    """Caixa aproximada do rótulo de um evento: quebra na largura do rótulo, ~6 px por letra, 14 px por linha."""
    lines, cur = [], ""
    for w in text.split():
        if cur and len(f"{cur} {w}") * 6 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    tw, th = min(width, max(map(len, lines)) * 6), 14 * len(lines)
    y0 = cy + EV / 2 + 2 if pos == BELOW else cy - EV / 2 - 2 - th
    return cx - tw / 2, y0, cx + tw / 2, y0 + th


def _hits(p, q, r, m: float) -> bool:
    """O trecho (ou caixa) de p a q encosta na caixa r ampliada em m px (m negativo: só o interior)."""
    return (min(p[0], q[0]) < r[2] + m and max(p[0], q[0]) > r[0] - m
            and min(p[1], q[1]) < r[3] + m and max(p[1], q[1]) > r[1] - m)


def _overlap(a, b) -> int:
    """Penalidade entre dois trechos ortogonais: correr por cima do outro (300) ou cruzar (40)."""
    (p, q), (s, t) = a, b
    ah, bh = abs(p[1] - q[1]) < 1, abs(s[1] - t[1]) < 1
    if ah == bh:  # paralelos: na mesma linha e com trecho em comum
        i, j = (1, 0) if ah else (0, 1)
        common = min(max(p[j], q[j]), max(s[j], t[j])) - max(min(p[j], q[j]), min(s[j], t[j]))
        return 300 if abs(p[i] - s[i]) < 6 and common > 6 else 0
    (h0, h1), (v0, v1) = (a, b) if ah else (b, a)
    x, y = v0[0], h0[1]
    crosses = min(h0[0], h1[0]) + 1 < x < max(h0[0], h1[0]) - 1 and min(v0[1], v1[1]) + 1 < y < max(v0[1], v1[1]) - 1
    return 40 if crosses else 0


def _xy(s: str) -> tuple:
    return tuple(map(float, s.split(",")))


def _box(n: dict) -> tuple:
    """Caixa (x0, y0, x1, y1) de um elemento ou raia."""
    (x, y), (w, h) = _xy(n["nmpositionxpdl"]), _xy(n["nmsize"])
    return x, y, x + w, y + h


def cost(pts, own, rects, segs, msg=()) -> float:
    """Custo de um traçado: atravessar etapa, evento ou rótulo é proibitivo; correr por cima de outro fluxo é ruim;
    cruzar, tolerável; curvas e comprimento desempatam. rects: (x0, y0, x1, y1, dono; rótulo = dono + '#'); segs:
    (p, q, ...); own: donos das pontas, cujo rótulo não conta, menos o das mensagens em msg (rótulo embaixo, por
    onde a saída não pode passar)."""
    c = 15 * (len(pts) - 2)
    for p, q in zip(pts, pts[1:]):
        c += (abs(p[0] - q[0]) + abs(p[1] - q[1])) / 100
        for r in rects:
            o = r[4].rstrip("#")
            if o in own and r[4].endswith("#") and o not in msg:
                continue  # rótulo do próprio nó (ex.: decisão com o fluxo entrando por cima)
            c += 1000 * _hits(p, q, r, -1 if r[4] in own else 4)
        c += sum(_overlap((p, q), s[:2]) for s in segs)
    return c


def paths(a: tuple, b: tuple, half: float | None = None):
    """Traçados ortogonais entre duas caixas: reto, lado -> cima/baixo, cima/baixo -> lado, pelo vão antes do destino
    ou, na mesma coluna, contornando pelo lado a half + 30 do centro (padrão: metade da caixa maior); etapas aceitam
    saída/entrada deslocada do centro."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    acx, acy, bcx, bcy = (ax0 + ax1) / 2, (ay0 + ay1) / 2, (bx0 + bx1) / 2, (by0 + by1) / 2
    offs = lambda r: (0, -25, 25) if r[2] - r[0] >= 100 and r[3] - r[1] >= 70 else (0,)
    down = bcy > acy
    ya, yb = (ay1, by0) if down else (ay0, by1)
    for oa in offs(a):
        for ob in offs(b):
            pen = 3 * (oa != 0) + 3 * (ob != 0)  # centro primeiro
            if abs(acx - bcx) < 1:
                if oa == ob:
                    yield pen, [(acx + oa, ya), (bcx + ob, yb)]
                for side in (1, -1):
                    xs = acx + side * ((max(ax1 - ax0, bx1 - bx0) / 2 if half is None else half) + 30)
                    yield pen, [(acx + side * (ax1 - ax0) / 2, acy + oa), (xs, acy + oa), (xs, bcy + ob),
                                (bcx + side * (bx1 - bx0) / 2, bcy + ob)]
                continue
            xa, xb = (ax1, bx0) if bcx > acx else (ax0, bx1)
            if abs(acy + oa - bcy - ob) < 1:
                yield pen, [(xa, acy + oa), (xb, bcy + ob)]
            yield pen, [(xa, acy + oa), (bcx + ob, acy + oa), (bcx + ob, yb)]
            yield pen, [(acx + oa, ya), (acx + oa, bcy + ob), (xb, bcy + ob)]
            gy = yb - (ROW_H - AH) / 2 * (1 if down else -1)
            yield pen, [(acx + oa, ya), (acx + oa, gy), (bcx + ob, gy), (bcx + ob, yb)]


def label_at(text: str, pts, rects, segs) -> tuple:
    """Caixa do rótulo de um fluxo (texto já cortado em 50), junto ao início do traçado, do lado mais livre."""
    w, h = len(text) * 6, 14
    (px, py), (qx, qy) = pts[0], pts[1]
    if abs(px - qx) < 1:
        y0 = py + 4 if qy > py else py - 4 - h
        spots = [(px + 5, y0), (px - 5 - w, y0)]
    else:
        x0 = px + 6 if qx > px else px - 6 - w
        spots = [(x0, py - 3 - h), (x0, py + 3)]
    bad = lambda p: (sum(_hits(p, (p[0] + w, p[1] + h), r, 1) for r in rects) +
                     sum(_hits(s[0], s[1], (*p, p[0] + w, p[1] + h), 0) for s in segs))
    x0, y0 = min(spots, key=bad)
    return x0, y0, x0 + w, y0 + h


def link_spot(n: dict, label: str, receive: bool, rects, segs, rings=(55,)) -> tuple:
    """Lugar livre para um link junto ao nó n: o que menos esbarra no que já está desenhado, nas distâncias de
    rings (a mais perto primeiro). Envio prefere a direita e embaixo; recebimento, em cima (seta descendo para a
    etapa). Devolve (x, y, trecho até o nó, posição do rótulo)."""
    x0, y0, x1, y1 = _box(n)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    d = (40, -40) if x1 - x0 >= 120 else (0,)
    opts = []
    for k in rings:
        right = [((x1 + k, cy), [(x1, cy), (x1 + k - 20, cy)], BELOW)]
        left = [((x0 - k, cy), [(x0, cy), (x0 - k + 20, cy)], BELOW)]
        below = [((cx + o, y1 + k - 10), [(cx + o, y1), (cx + o, y1 + k - 30)], BELOW) for o in d]
        above = [((cx + o, y0 - k + 10), [(cx + o, y0), (cx + o, y0 - k + 30)], ABOVE) for o in d]
        opts += [*above[::-1], *left, *right, *below[::-1]] if receive else [*right, *below, *above, *left]
        if n["fgtype"] == MSG:  # o rótulo da mensagem fica embaixo: ao lado, o do link vai para cima
            opts += [(p, c, ABOVE) for p, c, _ in (*right, *left)]
    own = {n["cdstruct"]}
    msg = own if n["fgtype"] == MSG else ()

    def score(i_opt):
        i, ((lx, ly), conn, pos) = i_opt
        k = 5 * i + cost(conn[::-1] if receive else conn, own, rects, segs, msg)
        for r in ((lx - 20, ly - 20, lx + 20, ly + 20), _text_box(label, lx, ly, pos)):
            k += 1000 * sum(_hits(r[:2], r[2:4], o, 2) for o in rects)
            k += 500 * sum(_hits(s[0], s[1], r, 0) for s in segs)
        return k
    _, ((lx, ly), conn, pos) = min(enumerate(opts), key=score)
    return lx, ly, (conn[::-1] if receive else conn), pos
