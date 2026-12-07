"""Игрушки и еда: клубок, муха, миска. Живут в том же мире, что и коты."""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from .world import World

G = 2300.0


class Toy:
    kind = "toy"
    radius_units = 10.0

    def __init__(self, world: World, x: float, y: float, k: float, rng: random.Random | None = None):
        self.world = world
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.k = k
        self.rng = rng or random.Random()
        self.alive = True
        self.age = 0.0
        self.on_floor = False

    @property
    def radius(self) -> float:
        return self.radius_units * self.k

    def step(self, dt: float):
        self.age += dt

    def poke(self):
        """Клик по игрушке."""

    # общая «гравитация с полом»: (x, y) — нижняя точка предмета
    def _fall(self, dt: float, bounce: float = 0.0):
        k = self.k
        if self.on_floor:
            hit = self.world.cross_floor(self.x, self.y - 3, self.x, self.y + 3)
            if hit is None:
                self.on_floor = False
            else:
                self.y = hit[0].ay
                return
        self.vy = min(self.vy + G * k * dt, 2600 * k)
        x1, y1 = self.x + self.vx * dt, self.y + self.vy * dt
        hit = self.world.cross_floor(self.x, self.y, x1, y1)
        if hit is None:
            f = self.world.screen_floor(x1)
            if f is not None and y1 >= f[0].ay:
                hit = f
        if hit is not None and self.vy > 0:
            seg = hit[0]
            self.y = seg.ay
            self.x = x1
            if bounce and self.vy > 350 * k:
                self.vy = -self.vy * bounce
            else:
                self.vy = 0.0
                self.on_floor = True
            return
        l, t, r, b = self.world.bounds
        if x1 < l + self.radius:
            x1, self.vx = l + self.radius, abs(self.vx) * 0.6
        elif x1 > r - self.radius:
            x1, self.vx = r - self.radius, -abs(self.vx) * 0.6
        if y1 > b + 200 * k:  # улетел — вернуть на пол
            seg, s = self.world.nearest_floor(x1, y1)
            x1, y1 = seg.point(s)
            self.vy = 0.0
        self.x, self.y = x1, y1

    def draw(self, p: QPainter):
        """Рисует игрушку; (0, 0) — точка (x, y), масштаб уже k."""


class Ball(Toy):
    """Клубок: катится, прыгает, отскакивает от краёв."""
    kind = "ball"
    radius_units = 11.0

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.spin = 0.0
        self.color = self.rng.choice(["#E5484D", "#3E8EDE", "#46A758", "#F2A93B", "#AB5FE3"])

    def step(self, dt):
        super().step(dt)
        k = self.k
        if self.on_floor:
            self.x += self.vx * dt
            self.vx *= max(0.0, 1.0 - 1.4 * dt)
            if abs(self.vx) < 6 * k:
                self.vx = 0.0
            l, t, r, b = self.world.bounds
            if self.x < l + self.radius or self.x > r - self.radius:
                self.vx = -self.vx * 0.6
                self.x = max(l + self.radius, min(r - self.radius, self.x))
        self._fall(dt, bounce=0.45)
        self.spin += self.vx * dt / max(1.0, self.radius)

    def hit(self, direction: int, power: float = 1.0):
        k = self.k
        self.vx = direction * self.rng.uniform(380, 820) * power * k
        self.vy = -self.rng.uniform(150, 450) * power * k
        self.on_floor = False

    def poke(self):
        self.hit(self.rng.choice((-1, 1)), 0.8)

    def draw(self, p: QPainter):
        r = self.radius_units
        p.translate(0, -r)
        p.rotate(math.degrees(self.spin))
        p.setPen(QPen(QColor("#3A2418"), 2.2))
        p.setBrush(QColor(self.color))
        p.drawEllipse(QPointF(0, 0), r, r)
        pen = QPen(QColor(self.color).darker(135), 1.6)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for i in range(4):
            a = i * 45
            p.save()
            p.rotate(a)
            path = QPainterPath(QPointF(-r * 0.9, -r * 0.2))
            path.quadTo(QPointF(0, -r * 0.9), QPointF(r * 0.9, -r * 0.2))
            p.drawPath(path)
            p.restore()
        # хвостик нитки
        p.setPen(QPen(QColor(self.color).darker(120), 1.8))
        tail = QPainterPath(QPointF(r * 0.7, r * 0.7))
        tail.quadTo(QPointF(r * 1.4, r * 1.1), QPointF(r * 1.8, r * 0.8))
        p.drawPath(tail)


class Fly(Toy):
    """Муха: летает зигзагами, уворачивается, через минуту улетает."""
    kind = "fly"
    radius_units = 6.0
    LIFE = 60.0

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.tx, self.ty = self.x, self.y
        self.retarget = 0.0
        self.wing = 0.0
        self.leaving = False

    def step(self, dt):
        super().step(dt)
        k = self.k
        self.wing += dt * 60
        l, t, r, b = self.world.bounds
        if self.age > self.LIFE and not self.leaving:
            self.leaving = True
            self.tx, self.ty = (l - 200 * k if self.x < (l + r) / 2 else r + 200 * k), t - 100 * k
        self.retarget -= dt
        if self.retarget <= 0 and not self.leaving:
            self.retarget = self.rng.uniform(0.4, 1.4)
            self.tx = max(l + 40, min(r - 40, self.x + self.rng.uniform(-260, 260) * k))
            self.ty = max(t + 60, min(b - 30 * k, self.y + self.rng.uniform(-160, 160) * k))
        dx, dy = self.tx - self.x, self.ty - self.y
        d = math.hypot(dx, dy) or 1.0
        speed = (420 if self.leaving else 260) * k
        self.vx += (dx / d * speed - self.vx) * min(1.0, dt * 3.0)
        self.vy += (dy / d * speed - self.vy) * min(1.0, dt * 3.0)
        self.x += self.vx * dt + math.sin(self.age * 23) * 0.8 * k
        self.y += self.vy * dt + math.cos(self.age * 19) * 0.8 * k
        if self.leaving and (self.x < l - 150 * k or self.x > r + 150 * k or self.y < t - 80 * k):
            self.alive = False

    def dodge(self, from_x: float, from_y: float):
        k = self.k
        ang = math.atan2(self.y - from_y, self.x - from_x) + self.rng.uniform(-0.8, 0.8)
        self.tx = self.x + math.cos(ang) * 240 * k
        self.ty = self.y + math.sin(ang) * 180 * k - 80 * k
        self.retarget = 0.8

    def poke(self):
        self.dodge(self.x, self.y + 10)

    def draw(self, p: QPainter):
        p.scale(1.8, 1.8)
        flap = abs(math.sin(self.wing))
        p.setPen(QPen(QColor(90, 110, 130, 160), 0.8))
        p.setBrush(QColor(200, 225, 245, 170))
        for side in (-1, 1):
            p.drawEllipse(QRectF(side * 1.5 - 3.5 + side * 2, -9 - 2 * flap, 7, 9 * (0.5 + 0.5 * flap)))
        p.setPen(QPen(QColor("#111"), 1.2))
        p.setBrush(QColor("#2A2A30"))
        p.drawEllipse(QRectF(-4.5, -5, 9, 7))
        p.setBrush(QColor("#B22B2B"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(2.2, -4.5, 3, 3))


class Bowl(Toy):
    """Миска с кормом: стоит на полу, пустеет, пока кот ест."""
    kind = "bowl"
    radius_units = 26.0

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.food = 1.0
        self.empty_for = 0.0

    def step(self, dt):
        super().step(dt)
        self._fall(dt)
        if self.food <= 0:
            self.empty_for += dt
            if self.empty_for > 4.0:
                self.alive = False
        if self.age > 300:  # никто не пришёл — убираем
            self.alive = False

    def eat(self, amount: float) -> float:
        got = min(self.food, amount)
        self.food -= got
        return got

    def draw(self, p: QPainter):
        w, h = 54.0, 16.0
        if self.food > 0:
            p.setPen(QPen(QColor("#5B3A1E"), 1.5))
            p.setBrush(QColor("#A8632F"))
            mound = QPainterPath(QPointF(-w * 0.42, -h))
            mound.quadTo(QPointF(0, -h - 9 * self.food), QPointF(w * 0.42, -h))
            mound.closeSubpath()
            p.drawPath(mound)
            p.setBrush(QColor("#8A4E22"))
            for i in range(7):
                p.drawEllipse(QPointF(-15 + i * 5, -h - 2 - 4 * self.food * math.sin(i * 1.3) ** 2), 2.6, 2.1)
        bowl = QPainterPath(QPointF(-w / 2, -h))
        bowl.lineTo(QPointF(w / 2, -h))
        bowl.quadTo(QPointF(w * 0.42, 0), QPointF(w * 0.3, 0))
        bowl.lineTo(QPointF(-w * 0.3, 0))
        bowl.quadTo(QPointF(-w * 0.42, 0), QPointF(-w / 2, -h))
        p.setPen(QPen(QColor("#1F3B57"), 2.2))
        p.setBrush(QColor("#4C9BE8"))
        p.drawPath(bowl)
        p.setPen(QPen(QColor("#FFFFFF"), 1.6))
        p.drawLine(QPointF(-w * 0.3, -h * 0.5), QPointF(-w * 0.12, -h * 0.5))
