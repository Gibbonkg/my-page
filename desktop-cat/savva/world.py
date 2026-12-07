"""Мир котика: по каким поверхностям можно ходить.

Поверхность — отрезок (Segment) с нормалью, смотрящей «из поверхности к коту»:
  пол / верх окна  — нормаль (0, -1)
  левая стена экрана / правый бок окна  — нормаль (1, 0)
  правая стена экрана / левый бок окна  — нормаль (-1, 0)
  потолок экрана   — нормаль (0, 1)

Касательная t = (-ny, nx); точки a→b упорядочены вдоль неё. Двигаясь по
отрезку с dir=+1, кот идёт от a к b. Координаты — физические пиксели экрана.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

Rect = tuple[int, int, int, int]  # left, top, right(искл.), bottom(искл.)


@dataclass(eq=False)
class Segment:
    ax: float
    ay: float
    bx: float
    by: float
    nx: float
    ny: float
    owner: int | None = None   # HWND окна или None для краёв экрана
    side: str = "floor"        # floor | wall | ceil | top | left | right

    @property
    def tx(self) -> float:
        return -self.ny

    @property
    def ty(self) -> float:
        return self.nx

    @property
    def length(self) -> float:
        return math.hypot(self.bx - self.ax, self.by - self.ay)

    @property
    def angle(self) -> float:
        """Угол поворота кота (градусы, по часовой) для этой поверхности."""
        return math.degrees(math.atan2(self.nx, -self.ny))

    @property
    def is_floor(self) -> bool:
        return self.ny < -0.5

    @property
    def is_ceiling(self) -> bool:
        return self.ny > 0.5

    @property
    def is_wall(self) -> bool:
        return abs(self.nx) > 0.5

    def point(self, s: float) -> tuple[float, float]:
        return self.ax + self.tx * s, self.ay + self.ty * s

    def project(self, x: float, y: float) -> float:
        return (x - self.ax) * self.tx + (y - self.ay) * self.ty

    def distance(self, x: float, y: float) -> float:
        """Расстояние от точки до прямой отрезка (вдоль нормали)."""
        return abs((x - self.ax) * self.nx + (y - self.ay) * self.ny)

    def holds(self, x: float, y: float, tol: float = 3.0) -> bool:
        s = self.project(x, y)
        return self.distance(x, y) <= tol and -tol <= s <= self.length + tol

    def shift(self, dx: float, dy: float):
        self.ax += dx
        self.bx += dx
        self.ay += dy
        self.by += dy

    def __repr__(self):
        return (f"Segment({self.side}, ({self.ax:.0f},{self.ay:.0f})->({self.bx:.0f},{self.by:.0f}),"
                f" owner={self.owner})")


def make_segment(x1, y1, x2, y2, nx, ny, owner=None, side="floor") -> Segment:
    seg = Segment(x1, y1, x2, y2, nx, ny, owner, side)
    if (x2 - x1) * seg.tx + (y2 - y1) * seg.ty < 0:
        seg.ax, seg.ay, seg.bx, seg.by = x2, y2, x1, y1
    return seg


def same_segment(a: Segment | None, b: Segment | None) -> bool:
    """Один и тот же отрезок? (у кота своя копия, поэтому сравниваем геометрию)"""
    if a is None or b is None:
        return False
    if a is b:
        return True
    if a.owner != b.owner or a.side != b.side or (a.nx, a.ny) != (b.nx, b.ny):
        return False
    if a.distance(b.ax, b.ay) > 1.5:
        return False
    a0, a1 = sorted((a.project(a.ax, a.ay), a.project(a.bx, a.by)))
    b0, b1 = sorted((a.project(b.ax, b.ay), a.project(b.bx, b.by)))
    return min(a1, b1) - max(a0, b0) > 5


def subtract(intervals: list[tuple[float, float]], lo: float, hi: float) -> list[tuple[float, float]]:
    """Вычесть [lo, hi] из списка непересекающихся интервалов."""
    out = []
    for a, b in intervals:
        if hi <= a or lo >= b:
            out.append((a, b))
            continue
        if lo > a:
            out.append((a, lo))
        if hi < b:
            out.append((hi, b))
    return out


def _covers_y(r: Rect, y: float) -> bool:
    return r[1] <= y < r[3]


def _covers_x(r: Rect, x: float) -> bool:
    return r[0] <= x < r[2]


class World:
    MIN_SEG = 30  # короче — не ходим

    def __init__(self):
        self.segments: list[Segment] = []
        self.work_areas: list[Rect] = []
        self.bounds: Rect = (0, 0, 1920, 1080)
        self.toys: list = []  # клубки, мухи, миски (см. toys.py)

    # ------------------------------------------------------------ build
    def rebuild(self, work_areas: list[Rect], windows: list[tuple[int, Rect]], cat_room: float):
        """work_areas — рабочие области мониторов (без панели задач);
        windows — окна сверху вниз по z-порядку: (hwnd, rect);
        cat_room — сколько места (px) нужно коту над/рядом с поверхностью."""
        self.work_areas = list(work_areas) or [(0, 0, 1920, 1080)]
        self.bounds = (min(r[0] for r in self.work_areas), min(r[1] for r in self.work_areas),
                       max(r[2] for r in self.work_areas), max(r[3] for r in self.work_areas))
        segs: list[Segment] = []
        segs += self._screen_segments()
        segs += self._window_segments(windows, cat_room)
        self.segments = segs

    def _screen_segments(self) -> list[Segment]:
        segs = []
        areas = self.work_areas
        for i, (l, t, r, b) in enumerate(areas):
            others = [a for j, a in enumerate(areas) if j != i]
            # пол и потолок: вычитаем места, где за краем продолжается другой монитор
            for side, y, probe, n in (("floor", b, b, (0, -1)), ("ceil", t, t - 1, (0, 1))):
                iv = [(l, r)]
                for o in others:
                    if _covers_y(o, probe):
                        iv = subtract(iv, o[0], o[2])
                for lo, hi in iv:
                    if hi - lo >= self.MIN_SEG:
                        segs.append(make_segment(lo, y, hi, y, *n, side=side))
            for x, probe, n in ((l, l - 1, (1, 0)), (r, r, (-1, 0))):
                iv = [(t, b)]
                for o in others:
                    if _covers_x(o, probe):
                        iv = subtract(iv, o[1], o[3])
                for lo, hi in iv:
                    if hi - lo >= self.MIN_SEG:
                        segs.append(make_segment(x, lo, x, hi, *n, side="wall"))
        return segs

    def _window_segments(self, windows, room: float) -> list[Segment]:
        segs = []
        areas = self.work_areas
        for idx, (hwnd, (l, t, r, b)) in enumerate(windows):
            if r - l < 80 or b - t < 60:
                continue
            higher = [w[1] for w in windows[:idx]]

            # верхняя кромка окна — по ней можно ходить
            iv = []
            for (wl, wt, wr, wb) in areas:
                if wt + room * 0.7 <= t < wb - 4:
                    lo, hi = max(l, wl), min(r, wr)
                    if hi > lo:
                        iv.append((lo, hi))
            for h in higher:
                if _covers_y(h, t - 2) or _covers_y(h, t + 2):
                    iv = subtract(iv, h[0], h[2])
            for lo, hi in iv:
                if hi - lo >= self.MIN_SEG:
                    segs.append(make_segment(lo, t, hi, t, 0, -1, owner=hwnd, side="top"))

            # боковины окна — по ним можно карабкаться
            for side, x, probe_out, probe_in, n in (("left", l, l - 2, l + 2, (-1, 0)),
                                                    ("right", r, r + 1, r - 3, (1, 0))):
                iv = []
                for (wl, wt, wr, wb) in areas:
                    ok = (wl + room * 0.7 <= x) if side == "left" else (x + room * 0.7 <= wr)
                    if ok and wl <= x <= wr:
                        lo, hi = max(t, wt), min(b, wb)
                        if hi > lo:
                            iv.append((lo, hi))
                for h in higher:
                    if _covers_x(h, probe_out) or _covers_x(h, probe_in):
                        iv = subtract(iv, h[1], h[3])
                for lo, hi in iv:
                    if hi - lo >= self.MIN_SEG:
                        segs.append(make_segment(x, lo, x, hi, *n, owner=hwnd, side=side))
        return segs

    # ------------------------------------------------------------ queries
    def connected(self, seg: Segment, x: float, y: float, tol: float = 3.0) -> list[tuple[Segment, float]]:
        """Отрезки, проходящие через точку (x, y) — продолжения и углы."""
        out = []
        for o in self.segments:
            if same_segment(o, seg):
                continue
            if o.holds(x, y, tol):
                out.append((o, max(0.0, min(o.length, o.project(x, y)))))
        return out

    def relocate(self, seg: Segment, x: float, y: float) -> tuple[Segment, float] | None:
        """После перестройки мира найти «тот же» отрезок под котом."""
        best = None
        for o in self.segments:
            if o.owner != seg.owner or o.side != seg.side or (o.nx, o.ny) != (seg.nx, seg.ny):
                continue
            if o.holds(x, y, 4.0):
                d = o.distance(x, y)
                if best is None or d < best[0]:
                    best = (d, o)
        if best is None:
            return None
        o = best[1]
        return o, max(0.0, min(o.length, o.project(x, y)))

    def cross_floor(self, x0, y0, x1, y1, ignore: Segment | None = None):
        """Пересёк ли кот при падении какой-нибудь пол/верх окна (сверху вниз)."""
        if y1 <= y0:
            return None
        best = None
        for s in self.segments:
            if not s.is_floor or same_segment(s, ignore):
                continue
            sy = s.ay
            if y0 <= sy + 0.5 and y1 >= sy:
                f = 0.0 if y1 == y0 else (sy - y0) / (y1 - y0)
                xi = x0 + (x1 - x0) * max(0.0, min(1.0, f))
                lo, hi = min(s.ax, s.bx), max(s.ax, s.bx)
                if lo <= xi <= hi and (best is None or sy < best[0]):
                    best = (sy, s, xi)
        if best is None:
            return None
        _, s, xi = best
        return s, s.project(xi, s.ay)

    def cross_wall(self, x0, y0, x1, y1):
        """Пересечение стены/боковины (для цепляния в полёте)."""
        for s in self.segments:
            if not s.is_wall:
                continue
            sx = s.ax
            moving_into = (x1 - x0) * s.nx < 0
            if not moving_into:
                continue
            if min(x0, x1) <= sx <= max(x0, x1) and x0 != x1:
                f = (sx - x0) / (x1 - x0)
                yi = y0 + (y1 - y0) * f
                lo, hi = min(s.ay, s.by), max(s.ay, s.by)
                if lo + 10 <= yi <= hi - 10:
                    return s, s.project(sx, yi)
        return None

    def cross_ceiling(self, x0, y0, x1, y1):
        for s in self.segments:
            if not s.is_ceiling or y1 >= y0:
                continue
            sy = s.ay
            if y1 <= sy <= y0:
                f = (sy - y0) / (y1 - y0)
                xi = x0 + (x1 - x0) * f
                lo, hi = min(s.ax, s.bx), max(s.ax, s.bx)
                if lo + 10 <= xi <= hi - 10:
                    return s, s.project(xi, sy)
        return None

    def screen_floor(self, x: float) -> tuple[Segment, float] | None:
        """Нижний пол экрана под координатой x (страховка от падения в бездну)."""
        best = None
        for s in self.segments:
            if s.side != "floor":
                continue
            lo, hi = min(s.ax, s.bx), max(s.ax, s.bx)
            if lo <= x <= hi and (best is None or s.ay > best.ay):
                best = s
        if best is None:
            return None
        return best, best.project(x, best.ay)

    def nearest_floor(self, x: float, y: float) -> tuple[Segment, float]:
        best, bd = None, float("inf")
        for s in self.segments:
            if s.side != "floor":
                continue
            sx = max(min(s.ax, s.bx), min(max(s.ax, s.bx), x))
            d = math.hypot(sx - x, s.ay - y)
            if d < bd:
                best, bd = s, d
        if best is None:  # мир пуст — сделаем пол по умолчанию
            l, t, r, b = self.bounds
            best = make_segment(l, b, r, b, 0, -1, side="floor")
            self.segments.append(best)
        sx = max(min(best.ax, best.bx), min(max(best.ax, best.bx), x))
        return best, best.project(sx, best.ay)

    def jump_targets(self, x: float, y: float, current: Segment | None, k: float):
        """Точки, куда можно запрыгнуть из (x, y)."""
        out = []
        for s in self.segments:
            if not s.is_floor or same_segment(s, current):
                continue
            n = max(1, int(s.length // (50 * k)))
            for i in range(n):
                sv = (i + 0.5) * s.length / n
                px, py = s.point(sv)
                dx, dy = px - x, py - y
                if 60 * k <= abs(dx) <= 700 * k and -430 * k <= dy <= 650 * k:
                    weight = 3.0 if dy < -40 * k else 1.0  # наверх интереснее
                    out.append((weight, s, sv, px, py))
        return out

    def pick_jump(self, x, y, current, k):
        cands = self.jump_targets(x, y, current, k)
        if not cands:
            return None
        total = sum(c[0] for c in cands)
        r = random.uniform(0, total)
        for c in cands:
            r -= c[0]
            if r <= 0:
                return c[1:]
        return cands[-1][1:]
