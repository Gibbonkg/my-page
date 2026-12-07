"""Процедурная мультяшная отрисовка котика.

Никаких картинок: кот рисуется векторами через QPainter, поэтому любая поза
анимируется плавно и масштабируется без потерь.

Система координат позы: начало (0, 0) — точка опоры (лапы на земле),
кот стоит «вверх» (отрицательный y) и смотрит вправо (+x).
Тело занимает примерно x ∈ [-70, 65], y ∈ [-110, 5] условных единиц.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF, QTransform

OL = 2.6  # толщина контура


@dataclass(frozen=True)
class Palette:
    name: str
    title: str
    fur: str
    stripe: str
    belly: str
    outline: str
    eye: str
    inner_ear: str = "#F4A3B5"
    nose: str = "#F0889E"
    muzzle: str | None = None   # цвет мордочки (None — как живот)
    patch: str | None = None    # пятнышко на груди


PALETTES: dict[str, Palette] = {
    # Савва: угольно-чёрный, жёлто-зелёные глаза, белое пятнышко на груди
    "savva": Palette("savva", "Савва", "#24242C", "#24242C", "#24242C", "#050507", "#C6D43C",
                     inner_ear="#B86A7C", nose="#3A3038", muzzle="#2E2E37", patch="#F4F1EA"),
    "ginger": Palette("ginger", "Рыжий", "#F5A443", "#D9762A", "#FFF4E3", "#4A2A12", "#8BC34A"),
    "grey": Palette("grey", "Серый", "#A7B0BA", "#7B848E", "#F3F5F7", "#2C333B", "#F2B134"),
    "black": Palette("black", "Чёрный", "#3D3D48", "#30303A", "#5C5C69", "#111116", "#E9D84F",
                     inner_ear="#C27486", nose="#C27486"),
    "white": Palette("white", "Белый", "#FAF6F0", "#E9DCCB", "#FFFFFF", "#5C4D40", "#5FB8E0"),
}


@dataclass
class Pose:
    kind: str = "stand"        # stand | sit | type | groom | loaf | stretch | sleep | air | fall | dangle
    phase: float = 0.0         # фаза шага 0..1
    stride: float = 0.0        # амплитуда шага 0..1 (0 — стоит на месте)
    tail: float = 0.0          # фаза покачивания хвоста, радианы
    blink: float = 0.0         # 0 — глаза открыты, 1 — закрыты
    look: tuple[float, float] = (0.0, 0.0)  # направление взгляда, -1..1
    ears_back: float = 0.0     # 0 — ушки торчком, 1 — прижаты
    paw: int = 0               # type: какая передняя лапа поднята (0/1/2)
    mouth: str = "smile"       # smile | open | none
    happy: bool = False        # глаза-дужки ^^
    vy: float = 0.0            # air: -1 взлёт .. 1 падение
    swing: float = 0.0         # dangle: угол раскачивания, градусы
    squash: float = 0.0        # сплющивание при приземлении 0..1
    breath: float = 0.0        # фаза дыхания (сон)
    wide_eyes: bool = False    # испуг/азарт: зрачки-точки
    mood: str = ""             # angry | love | sleepy | sad | smug | curious
    tilt: float = 0.0          # наклон головы, градусы
    yawn: float = 0.0          # зевок 0..1
    tongue: bool = False       # язычок наружу (умывается)
    head_down: float = 0.0     # голова опущена к миске 0..1
    puff: float = 0.0          # распушился (злится) 0..1
    swat: float = 0.0          # stand: передняя лапа поднята для удара 0..1


# ---------------------------------------------------------------- helpers

def _pen(color, width: float) -> QPen:
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _ellipse(cx, cy, rx, ry, rot: float = 0.0) -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(-rx, -ry, 2 * rx, 2 * ry))
    t = QTransform()
    t.translate(cx, cy)
    t.rotate(rot)
    return t.map(path)


def _smooth(pts) -> QPainterPath:
    """Гладкая кривая через точки (квадратичные сплайны по серединам)."""
    path = QPainterPath(QPointF(*pts[0]))
    if len(pts) == 2:
        path.lineTo(QPointF(*pts[1]))
        return path
    for i in range(1, len(pts) - 1):
        mx = (pts[i][0] + pts[i + 1][0]) / 2
        my = (pts[i][1] + pts[i + 1][1]) / 2
        path.quadTo(QPointF(*pts[i]), QPointF(mx, my))
    path.lineTo(QPointF(*pts[-1]))
    return path


def _shape(p: QPainter, path: QPainterPath, fill, pal: Palette, outline: bool = True):
    p.setPen(_pen(pal.outline, OL) if outline else Qt.NoPen)
    p.setBrush(QColor(fill))
    p.drawPath(path)


def _limb(p: QPainter, pts, width: float, fill, pal: Palette):
    """Толстая «колбаска» с контуром — лапы и хвост."""
    path = _smooth(pts)
    p.setBrush(Qt.NoBrush)
    p.setPen(_pen(pal.outline, width + 2 * OL))
    p.drawPath(path)
    p.setPen(_pen(fill, width))
    p.drawPath(path)


def _taper(pts, w0: float, w1: float, n: int = 18) -> QPainterPath:
    """Сужающаяся «лапа» по гладкой кривой: толщина w0 в начале, w1 в конце."""
    path = _smooth(pts)
    left, right = [], []
    for i in range(n + 1):
        t = i / n
        pt = path.pointAtPercent(t)
        a = math.radians(path.angleAtPercent(t))
        dx, dy = math.cos(a), -math.sin(a)
        nx, ny = -dy, dx
        hw = (w0 + (w1 - w0) * t) / 2
        left.append(QPointF(pt.x() + nx * hw, pt.y() + ny * hw))
        right.append(QPointF(pt.x() - nx * hw, pt.y() - ny * hw))
    out = QPainterPath()
    out.addPolygon(QPolygonF(left + right[::-1]))
    out.closeSubpath()
    p0, p1 = path.pointAtPercent(0), path.pointAtPercent(1)
    return out.united(_ellipse(p0.x(), p0.y(), w0 / 2, w0 / 2)).united(_ellipse(p1.x(), p1.y(), w1 / 2, w1 / 2))


PAW_W = 9.5


def _paw_ry(w: float = PAW_W) -> float:
    return w * 0.5


def ground_y(lift: float = 0.0, w: float = PAW_W) -> float:
    """Центр ступни, стоящей на земле (с учётом толщины контура)."""
    return -(_paw_ry(w) + OL / 2) - lift


def _leg(pts, w_top: float, w_bot: float, fwd: float = 1.0, paw_w: float = PAW_W) -> QPainterPath:
    """Нога целиком: сужается от бедра/плеча к ступне, внизу — овальная подушечка."""
    fx, fy = pts[-1]
    return _taper(pts, w_top, w_bot).united(_ellipse(fx + 2.0 * fwd, fy, paw_w * 0.8, _paw_ry(paw_w)))


def _toes(p: QPainter, pal: Palette, pts_list, fwd: float = 1.0, paw_w: float = PAW_W):
    """Пальчики: две короткие чёрточки на передней части каждой ступни."""
    ink = QColor(_ink(pal))
    ink.setAlpha(190)
    p.setPen(_pen(ink, 1.1))
    ry = _paw_ry(paw_w)
    for fx, fy in pts_list:
        cx = fx + 2.0 * fwd
        for off in (0.12, 0.5):
            x = cx + fwd * paw_w * 0.8 * off
            p.drawLine(QPointF(x, fy + ry * 0.05), QPointF(x, fy + ry * 0.75))


def _contour(p: QPainter, pal: Palette, pts, width: float = 2.0, alpha: int = 150):
    """Тонкая внутренняя линия (бедро на фоне тела)."""
    c = QColor(pal.outline)
    c.setAlpha(alpha)
    p.setBrush(Qt.NoBrush)
    p.setPen(_pen(c, width))
    p.drawPath(_smooth(pts))


def _fill(p: QPainter, path: QPainterPath, color):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(path)


def _outline(p: QPainter, path: QPainterPath, pal: Palette):
    """Контур рисуем ПОСЛЕ полосок и живота — чтобы они его не перекрывали."""
    p.setBrush(Qt.NoBrush)
    p.setPen(_pen(pal.outline, OL))
    p.drawPath(path)


def _belly(p: QPainter, body: QPainterPath, path: QPainterPath, pal: Palette):
    p.save()
    p.setClipPath(body)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(pal.belly))
    p.drawPath(path)
    p.restore()


def _stripes(p: QPainter, clip: QPainterPath, strokes, pal: Palette, width=4.5):
    p.save()
    p.setClipPath(clip, Qt.IntersectClip)
    p.setBrush(Qt.NoBrush)
    p.setPen(_pen(pal.stripe, width))
    for pts in strokes:
        p.drawPath(_smooth(pts))
    p.restore()


def _patch(p: QPainter, pal: Palette, cx: float, cy: float, k: float = 1.0):
    """Белое пятнышко на груди (у Саввы)."""
    if not pal.patch:
        return
    path = _ellipse(cx, cy, 3.6 * k, 4.6 * k).united(_ellipse(cx + 1.6 * k, cy + 3.4 * k, 2.4 * k, 2.6 * k))
    _shape(p, path, pal.patch, pal, outline=False)


def _ink(pal: Palette) -> str:
    """Цвет черт морды: на тёмной шерсти контур не видно — берём светлый."""
    return "#A9A9B8" if QColor(pal.fur).lightness() < 80 else pal.outline


def _lerp(a, b, t):
    return a + (b - a) * t


def _lerp2(a, b, t):
    return (_lerp(a[0], b[0], t), _lerp(a[1], b[1], t))


def _dark(color: str, factor: int = 115) -> QColor:
    return QColor(color).darker(factor)


# ---------------------------------------------------------------- head

def draw_head(p: QPainter, cx: float, cy: float, pose: Pose, pal: Palette,
              r: float = 22.0, sleeping: bool = False):
    if pose.tilt:
        p.save()
        p.translate(cx, cy)
        p.rotate(pose.tilt)
        p.translate(-cx, -cy)
        _draw_head(p, cx, cy, pose, pal, r, sleeping)
        p.restore()
    else:
        _draw_head(p, cx, cy, pose, pal, r, sleeping)


def _draw_head(p: QPainter, cx: float, cy: float, pose: Pose, pal: Palette, r: float, sleeping: bool):
    k = r / 22.0
    ink = _ink(pal)
    # --- уши
    eb = max(0.0, min(1.0, pose.ears_back))
    for side in (-1, 1):
        base_out = (cx + side * 18 * k, cy - 9 * k)
        base_in = (cx + side * 4 * k, cy - 19 * k)
        tip_up = (cx + side * 17 * k, cy - 37 * k)
        tip_back = (cx + side * 32 * k, cy - 22 * k)
        tip = _lerp2(tip_up, tip_back, eb)
        ear = QPainterPath(QPointF(*base_out))
        ear.lineTo(QPointF(*tip))
        ear.lineTo(QPointF(*base_in))
        ear.closeSubpath()
        _shape(p, ear, pal.fur, pal)
        c = ((base_out[0] + tip[0] + base_in[0]) / 3, (base_out[1] + tip[1] + base_in[1]) / 3)
        inner = QPainterPath()
        for i, pt in enumerate((base_out, tip, base_in)):
            q = QPointF(_lerp(c[0], pt[0], 0.55), _lerp(c[1], pt[1], 0.55) + 2 * k)
            inner.moveTo(q) if i == 0 else inner.lineTo(q)
        inner.closeSubpath()
        _shape(p, inner, pal.inner_ear, pal, outline=False)

    # --- голова
    head = _ellipse(cx, cy, r + 2.5 * k, r)
    _shape(p, head, pal.fur, pal)
    _stripes(p, head, [
        [(cx - 6 * k, cy - r), (cx - 5 * k, cy - r + 8 * k)],
        [(cx, cy - r - 1), (cx, cy - r + 10 * k)],
        [(cx + 6 * k, cy - r), (cx + 5 * k, cy - r + 8 * k)],
    ], pal, width=2.8 * k)

    # --- мордочка
    muzzle = _ellipse(cx - 5 * k, cy + 9 * k, 8 * k, 6 * k).united(
        _ellipse(cx + 5 * k, cy + 9 * k, 8 * k, 6 * k))
    _shape(p, muzzle, pal.muzzle or pal.belly, pal, outline=False)
    blush = QColor("#FF7F9A")
    blush.setAlpha(90)
    p.setPen(Qt.NoPen)
    p.setBrush(blush)
    for side in (-1, 1):
        p.drawPath(_ellipse(cx + side * 14 * k, cy + 5 * k, 4.2 * k, 2.4 * k))

    # --- глаза
    lx, ly = pose.look
    for side in (-1, 1):
        ex, ey = cx + side * 9 * k, cy - 2 * k
        if sleeping or pose.blink >= 0.85:
            arc = QPainterPath(QPointF(ex - 5.5 * k, ey))
            arc.quadTo(QPointF(ex, ey + 4.5 * k), QPointF(ex + 5.5 * k, ey))
            p.setBrush(Qt.NoBrush)
            p.setPen(_pen(ink, 2.2 * k))
            p.drawPath(arc)
            continue
        if pose.happy:
            arc = QPainterPath(QPointF(ex - 5.5 * k, ey + 2 * k))
            arc.quadTo(QPointF(ex, ey - 5 * k), QPointF(ex + 5.5 * k, ey + 2 * k))
            p.setBrush(Qt.NoBrush)
            p.setPen(_pen(ink, 2.4 * k))
            p.drawPath(arc)
            continue
        if pose.mood == "love":
            p.save()
            p.translate(ex, ey + 3.5 * k)
            heart = heart_path(8.5 * k)
            p.setPen(_pen(pal.outline, 1.4 * k))
            p.setBrush(QColor("#FF4F7B"))
            p.drawPath(heart)
            p.restore()
            continue
        p.save()
        p.translate(ex, ey)
        p.scale(1.0, max(0.1, 1.0 - pose.blink))
        _shape(p, _ellipse(0, 0, 6.6 * k, 7.6 * k), "#FFFFFF", pal)
        ox, oy = lx * 2.0 * k, ly * 2.2 * k
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.eye))
        p.drawPath(_ellipse(ox, oy, 5.0 * k, 5.9 * k))
        p.setBrush(QColor("#15110E"))
        if pose.wide_eyes:
            p.drawPath(_ellipse(ox, oy, 2.0 * k, 2.4 * k))
        elif pose.mood == "angry":
            p.drawPath(_ellipse(ox, oy, 1.4 * k, 4.8 * k))
        elif pose.mood == "sad":
            p.drawPath(_ellipse(ox, oy, 3.8 * k, 4.8 * k))
        else:
            p.drawPath(_ellipse(ox, oy, 3.1 * k, 4.6 * k))
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(_ellipse(ox - 1.8 * k, oy - 2.6 * k, 1.8 * k, 1.8 * k))
        p.drawPath(_ellipse(ox + 1.9 * k, oy + 1.8 * k, 0.9 * k, 0.9 * k))
        lid = {"sleepy": 0.55, "smug": 0.42, "angry": 0.34}.get(pose.mood, 0.0)
        if lid:
            slope = 0.4 * -side if pose.mood == "angry" else 0.0
            base = -7.6 * k + 15.2 * k * lid
            y_l, y_r = base + slope * -8 * k, base + slope * 8 * k
            p.save()
            p.setClipPath(_ellipse(0, 0, 6.6 * k, 7.6 * k))
            lid_path = QPainterPath(QPointF(-8 * k, -9 * k))
            lid_path.lineTo(QPointF(8 * k, -9 * k))
            lid_path.lineTo(QPointF(8 * k, y_r))
            lid_path.lineTo(QPointF(-8 * k, y_l))
            lid_path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pal.fur))
            p.drawPath(lid_path)
            p.restore()
            p.setPen(_pen(pal.outline, 2.0 * k))
            p.drawLine(QPointF(-6.4 * k, y_l), QPointF(6.4 * k, y_r))
        p.restore()

    # --- брови (злость / грусть)
    if pose.mood in ("angry", "sad") and not sleeping:
        p.setPen(_pen(ink, 2.2 * k))
        for side in (-1, 1):
            ex = cx + side * 9 * k
            outer_y, inner_y = (-13.5, -9.5) if pose.mood == "angry" else (-10.5, -14.5)
            p.drawLine(QPointF(ex + side * 6 * k, cy + outer_y * k),
                       QPointF(ex - side * 4 * k, cy + inner_y * k))

    # --- носик и рот
    nose = QPainterPath(QPointF(cx - 2.8 * k, cy + 5.0 * k))
    nose.lineTo(QPointF(cx + 2.8 * k, cy + 5.0 * k))
    nose.lineTo(QPointF(cx, cy + 7.8 * k))
    nose.closeSubpath()
    p.setPen(_pen(pal.outline, 1.2 * k))
    p.setBrush(QColor(pal.nose))
    p.drawPath(nose)

    if pose.yawn > 0.05:
        y = max(0.0, min(1.0, pose.yawn))
        mouth = _ellipse(cx, cy + (11 + 3 * y) * k, 4.2 * k, (3 + 6 * y) * k)
        _shape(p, mouth, "#6B1F2A", pal)
        p.save()
        p.setClipPath(mouth)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F37B8E"))
        p.drawPath(_ellipse(cx, cy + (15 + 6 * y) * k, 3.6 * k, 3.0 * k))
        p.restore()
    elif pose.mouth == "open":
        mouth = _ellipse(cx, cy + 11.5 * k, 3.4 * k, 3.8 * k)
        _shape(p, mouth, "#6B1F2A", pal)
        p.save()
        p.setClipPath(mouth)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F37B8E"))
        p.drawPath(_ellipse(cx, cy + 14.5 * k, 3.0 * k, 2.2 * k))
        p.restore()
        if pose.mood == "angry":  # клычки
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            for side in (-1, 1):
                fang = QPainterPath(QPointF(cx + side * 2.6 * k, cy + 8.6 * k))
                fang.lineTo(QPointF(cx + side * 0.8 * k, cy + 8.6 * k))
                fang.lineTo(QPointF(cx + side * 1.8 * k, cy + 11.6 * k))
                fang.closeSubpath()
                p.drawPath(fang)
    elif pose.mouth == "smile":
        m = QPainterPath(QPointF(cx - 4.2 * k, cy + 9.6 * k))
        m.quadTo(QPointF(cx - 2.0 * k, cy + 11.6 * k), QPointF(cx, cy + 7.8 * k))
        m.quadTo(QPointF(cx + 2.0 * k, cy + 11.6 * k), QPointF(cx + 4.2 * k, cy + 9.6 * k))
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(ink, 1.5 * k))
        p.drawPath(m)
    if pose.tongue:
        _shape(p, _ellipse(cx + 1 * k, cy + 11.5 * k, 2.4 * k, 3.0 * k), "#F37B8E", pal)

    # --- усы
    wc = QColor("#D8D8E0") if QColor(pal.fur).lightness() < 80 else QColor(pal.outline)
    wc.setAlpha(170)
    p.setPen(_pen(wc, 1.0 * k))
    for side in (-1, 1):
        for i in range(3):
            x0, y0 = cx + side * 11 * k, cy + (7.5 + i * 2.2) * k
            x1, y1 = cx + side * 27 * k, cy + (4.5 + i * 4.2) * k
            p.drawLine(QPointF(x0, y0), QPointF(x1, y1))


# ---------------------------------------------------------------- poses

def _stub(hx: float, hy: float, length: float, w: float, angle: float = 0.0) -> tuple[QPainterPath, tuple]:
    """Короткая пухлая лапка-«булочка» от (hx, hy) вниз; angle > 0 — вперёд (+x).
    Возвращает (путь, центр нижнего скругления)."""
    a = math.radians(angle)
    fx, fy = hx + math.sin(a) * length, hy + math.cos(a) * length
    path = QPainterPath()
    path.addRoundedRect(QRectF(-w / 2, -w / 2, w, length + w), w / 2, w / 2)
    t = QTransform()
    t.translate(hx, hy)
    t.rotate(-angle)
    return t.map(path), (fx, fy)


def _ground_len(hy: float, w: float) -> float:
    """Длина лапки, чтобы низ стоял ровно на земле."""
    return -hy - w / 2 - OL / 2


LEG_W = 13.0


def _draw_stand(p: QPainter, pose: Pose, pal: Palette):
    """Чиби: тельце-фасолинка на четырёх коротких лапках."""
    ph = pose.phase * 2 * math.pi
    amp = pose.stride
    bob = -abs(math.sin(ph)) * 1.5 * amp
    far = _dark(pal.fur, 112)
    puff = max(0.0, min(1.0, pose.puff))
    hip = -22 + bob - 5 * puff
    L = _ground_len(hip, LEG_W)

    def leg(hx, off):
        return _stub(hx, hip, L, LEG_W, math.sin(ph + off) * 22 * amp)

    # дальние лапки
    f1, _ = leg(-22, 0.0)
    f2, _ = leg(16, math.pi)
    _shape(p, f1.united(f2).simplified(), far, pal)

    # хвост
    s = math.sin(pose.tail) * 4.0
    _limb(p, [(-30, hip - 12), (-46, hip - 18), (-52, hip - 34 + s * 0.3), (-48, hip - 50 + s * 0.6),
              (-40 + s, hip - 55)], 9.5 * (1 + 0.8 * puff), pal.fur, pal)

    # тело + ближние лапки одним силуэтом
    body = _ellipse(-2, hip - 12, 36, 18 + 3 * puff)
    n1, _ = leg(-15, math.pi)
    sil = body.united(n1)
    if pose.swat <= 0:
        n2, _ = leg(23, 0.0)
        sil = sil.united(n2)
    sil = sil.simplified()
    _fill(p, sil, pal.fur)
    _belly(p, body, _ellipse(4, hip, 26, 8), pal)
    _stripes(p, body, [[(-24, hip - 30), (-21, hip - 18)], [(-12, hip - 31), (-10, hip - 17)],
                       [(0, hip - 31), (1, hip - 19)]], pal)
    _outline(p, sil, pal)
    _patch(p, pal, 28, hip - 4)
    hd = max(0.0, min(1.0, pose.head_down))
    draw_head(p, _lerp(30, 44, hd), _lerp(hip - 32, -28, hd), pose, pal)
    if pose.swat > 0:  # замах лапкой — перед мордочкой
        sw, _ = _stub(24, hip - 2, 22, 12, 70 + 25 * pose.swat)
        _shape(p, sw, pal.fur, pal)


def _draw_sit(p: QPainter, pose: Pose, pal: Palette):
    """Чиби сидит: грушка, круглое бедро, две передние лапки-столбики."""
    far = _dark(pal.fur, 112)
    typing = pose.kind == "type"
    hy = -26
    L = _ground_len(hy, 12)

    def front(hx, raised):
        if raised:
            return _stub(hx, hy, 13, 12, 115)[0]
        return _stub(hx, hy, L, 12, 0)[0]

    _shape(p, front(5, typing and pose.paw == 1), far, pal)

    body = _ellipse(-3, -27, 21, 24, rot=8)
    haunch = _ellipse(-12, -13, 15, 13)
    back_paw = _ellipse(2, -(5 + OL / 2), 8, 5)
    sil = body.united(haunch).united(back_paw)
    near = None
    if pose.kind != "groom":
        near = front(15, typing and pose.paw == 2)
        sil = sil.united(near)
    sil = sil.simplified()
    _fill(p, sil, pal.fur)
    _belly(p, body, _ellipse(7, -26, 10, 15, rot=8), pal)
    _stripes(p, body, [[(-22, -36), (-14, -34)], [(-23, -26), (-14, -25)]], pal)
    _contour(p, pal, [(-24, -6), (-22, -19), (-10, -25), (1, -18)])
    _patch(p, pal, 9, -30)
    if near is not None:  # передняя лапка перед грудкой — со своим контуром
        _fill(p, near, pal.fur)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(pal.outline, OL))
        p.drawPath(near)
    _outline(p, sil, pal)

    # хвост вокруг лапок
    s = math.sin(pose.tail) * 3.0
    _limb(p, [(-22, -8), (-27, -4), (-12, -2.5), (8, -3), (22, -7 + s), (26, -14 + s)], 8.5, pal.fur, pal)

    draw_head(p, 8, -58, pose, pal)
    if pose.kind == "groom":  # лапка у мордочки — поверх головы
        osc = math.sin(pose.phase * 2 * math.pi) * 6
        g, _ = _stub(15, hy, 18, 12, 150 + osc)
        _shape(p, g, pal.fur, pal)


def _draw_stretch(p: QPainter, pose: Pose, pal: Palette):
    """Потягушки: передние лапки вперёд, попа вверх."""
    far = _dark(pal.fur, 112)
    s = math.sin(pose.tail) * 3.0
    bh, _ = _stub(-24, -34, _ground_len(-34, LEG_W), LEG_W)
    fh, _ = _stub(10, -16, 22, 12, 72)
    _shape(p, bh.united(fh).simplified(), far, pal)
    _limb(p, [(-26, -42), (-38, -56), (-36, -74 + s), (-27, -82)], 9.5, pal.fur, pal)
    body = _ellipse(-4, -30, 32, 15, rot=20)
    nb, _ = _stub(-16, -34, _ground_len(-34, LEG_W), LEG_W)
    nf, _ = _stub(18, -14, 24, 12, 76)
    sil = body.united(nb).united(nf).simplified()
    _fill(p, sil, pal.fur)
    _belly(p, body, _ellipse(2, -20, 24, 7, rot=20), pal)
    _stripes(p, body, [[(-24, -48), (-18, -38)], [(-12, -42), (-8, -33)]], pal)
    _outline(p, sil, pal)
    draw_head(p, 30, -22, pose, pal, r=21)


def _draw_sleep(p: QPainter, pose: Pose, pal: Palette):
    br = 1.0 + 0.035 * math.sin(pose.breath)
    body = _ellipse(-6, -19 * br, 36, 19 * br)
    _shape(p, body, pal.fur, pal)
    _stripes(p, body, [[(-26, -38), (-22, -26)], [(-13, -40), (-11, -27)], [(0, -39), (0, -28)]], pal)
    _limb(p, [(-38, -12), (-36, -3), (-10, -1), (16, -2), (30, -7)], 8, pal.fur, pal)
    _shape(p, _ellipse(40, -6, 8, 5), pal.fur, pal)
    sp = Pose(**{**pose.__dict__, "ears_back": 0.25, "mouth": "none"})
    draw_head(p, 24, -24, sp, pal, r=20, sleeping=True)


def _draw_loaf(p: QPainter, pose: Pose, pal: Palette):
    """«Буханка»: лежит, лапки поджаты, голова поднята, смотрит по сторонам."""
    br = 1.0 + 0.025 * math.sin(pose.breath)
    s = math.sin(pose.tail) * 3.0
    _limb(p, [(-34, -12), (-46, -6 + s), (-56, -4 + s), (-64, -8 + s)], 8, pal.fur, pal)
    body = _ellipse(-4, -21 * br, 37, 21 * br)
    _shape(p, body, pal.fur, pal)
    _stripes(p, body, [[(-26, -40), (-22, -27)], [(-13, -42), (-11, -29)], [(0, -41), (0, -30)]], pal)
    far = _dark(pal.fur, 112)
    _shape(p, _ellipse(30, -5.5, 9, 5.5), far, pal)
    _shape(p, _ellipse(40, -5.5, 9, 5.5), pal.fur, pal)
    _patch(p, pal, 27, -20)
    draw_head(p, 26, -40, pose, pal, r=21)


def _draw_air(p: QPainter, pose: Pose, pal: Palette, scared: bool):
    v = max(-1.0, min(1.0, pose.vy))
    t = (v + 1) / 2
    far = _dark(pal.fur, 112)
    fl = math.sin(pose.phase * 2 * math.pi) * 15 if scared else 0.0

    p.save()
    p.translate(0, -34)
    p.rotate(16 * v if not scared else 0)
    p.translate(0, 34)

    hip = -24
    if scared:   # растопырил лапки
        angles = {"bf": -60 + fl, "ff": 60 - fl, "bn": -35 - fl, "fn": 35 + fl}
    else:        # взлёт — вытянулся, падение — лапки вниз
        angles = {"bf": _lerp(-70, -10, t), "ff": _lerp(75, 15, t),
                  "bn": _lerp(-60, -5, t), "fn": _lerp(65, 10, t)}
    s = math.sin(pose.tail) * 6
    a, _ = _stub(-20, hip, 16, LEG_W, angles["bf"])
    b, _ = _stub(16, hip, 16, LEG_W, angles["ff"])
    _shape(p, a.united(b).simplified(), far, pal)
    tail = [(-30, hip - 10), (-50, hip - 16), (-66, hip - 22 + s)] if not scared else \
        [(-30, hip - 12), (-46, hip - 24), (-52, hip - 42 + s), (-46, hip - 56)]
    _limb(p, tail, 9.5, pal.fur, pal)
    body = _ellipse(-2, hip - 12, 36 if not scared else 30, 17 if not scared else 20)
    c, _ = _stub(-13, hip, 16, LEG_W, angles["bn"])
    d, _ = _stub(23, hip, 16, LEG_W, angles["fn"])
    sil = body.united(c).united(d).simplified()
    _fill(p, sil, pal.fur)
    _belly(p, body, _ellipse(4, hip, 26, 8), pal)
    _stripes(p, body, [[(-24, hip - 30), (-21, hip - 18)], [(-12, hip - 31), (-10, hip - 17)]], pal)
    _outline(p, sil, pal)
    hp = Pose(**{**pose.__dict__})
    if scared:
        hp.wide_eyes, hp.mouth, hp.ears_back = True, "open", 1.0
    draw_head(p, 30 if not scared else 20, hip - 30 if not scared else hip - 34, hp, pal)
    p.restore()


def _draw_dangle(p: QPainter, pose: Pose, pal: Palette):
    """Висит за шкирку: тельце вниз, лапки болтаются."""
    far = _dark(pal.fur, 112)
    p.save()
    p.translate(0, -98)
    p.rotate(pose.swing)
    p.translate(0, 98)
    sw = math.sin(pose.phase * 2 * math.pi) * 10
    s = math.sin(pose.tail) * 5
    a, _ = _stub(-7, -30, 14, 12, -sw)
    b, _ = _stub(-9, -56, 14, 11, sw * 0.6)
    _shape(p, a.united(b).simplified(), far, pal)
    _limb(p, [(0, -24), (3, -10), (1 + s * 0.5, 2), (-5 + s, 8)], 8.5, pal.fur, pal)
    body = _ellipse(0, -44, 17, 24)
    c, _ = _stub(7, -30, 14, 12, sw)
    d, _ = _stub(9, -56, 14, 11, -sw * 0.6)
    sil = body.united(c).united(d).simplified()
    _fill(p, sil, pal.fur)
    _belly(p, body, _ellipse(0, -40, 9, 16), pal)
    _patch(p, pal, 0, -54)
    _outline(p, sil, pal)
    draw_head(p, 0, -80, pose, pal)
    p.restore()


def draw_cat(p: QPainter, pose: Pose, pal: Palette):
    """Нарисовать кота в текущей системе координат painter'а (см. docstring модуля)."""
    p.save()
    if pose.squash > 0:
        sq = max(0.0, min(1.0, pose.squash))
        p.scale(1 + 0.16 * sq, 1 - 0.24 * sq)
    kind = pose.kind
    if kind in ("sit", "type", "groom"):
        _draw_sit(p, pose, pal)
    elif kind == "sleep":
        _draw_sleep(p, pose, pal)
    elif kind == "loaf":
        _draw_loaf(p, pose, pal)
    elif kind == "stretch":
        _draw_stretch(p, pose, pal)
    elif kind == "air":
        _draw_air(p, pose, pal, scared=False)
    elif kind == "fall":
        _draw_air(p, pose, pal, scared=True)
    elif kind == "dangle":
        _draw_dangle(p, pose, pal)
    else:
        _draw_stand(p, pose, pal)
    p.restore()


# ---------------------------------------------------------------- effects

def heart_path(size: float) -> QPainterPath:
    s = size
    path = QPainterPath(QPointF(0, s * 0.35))
    path.cubicTo(QPointF(-s * 0.9, -s * 0.25), QPointF(-s * 0.45, -s * 0.95), QPointF(0, -s * 0.45))
    path.cubicTo(QPointF(s * 0.45, -s * 0.95), QPointF(s * 0.9, -s * 0.25), QPointF(0, s * 0.35))
    return path


def draw_bubble(p: QPainter, x: float, y: float, text: str, scale: float, pal: Palette):
    """Облачко с репликой; (x, y) — кончик хвостика облачка."""
    font = QFont()
    font.setPixelSize(max(9, int(14 * scale)))
    font.setBold(True)
    p.setFont(font)
    fm = p.fontMetrics()
    w = fm.horizontalAdvance(text) + 16 * scale
    h = fm.height() + 8 * scale
    rect = QRectF(x - w / 2, y - h - 8 * scale, w, h)
    path = QPainterPath()
    path.addRoundedRect(rect, h / 2, h / 2)
    tail = QPainterPath(QPointF(x - 5 * scale, rect.bottom() - 1))
    tail.lineTo(QPointF(x, y))
    tail.lineTo(QPointF(x + 5 * scale, rect.bottom() - 1))
    tail.closeSubpath()
    path = path.united(tail)
    p.setPen(_pen(pal.outline, 2.0))
    p.setBrush(QColor("#FFFFFF"))
    p.drawPath(path)
    p.setPen(QColor(pal.outline))
    p.drawText(rect, Qt.AlignCenter, text)
