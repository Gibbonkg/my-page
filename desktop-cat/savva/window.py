"""Прозрачное окно-котик поверх всех окон."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from . import win32
from .art import PALETTES, draw_bubble, draw_cat, heart_path
from .brain import CatBrain

SIDE_UNITS = 250   # сторона квадратного окна в условных единицах
CENTER_UP = 52     # центр кота над точкой опоры, единиц


class CatWindow(QWidget):
    def __init__(self, brain: CatBrain, palette: str, on_menu):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                 | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.brain = brain
        self.palette_name = palette if palette in PALETTES else "savva"
        self.pal = PALETTES[self.palette_name]
        self.on_menu = on_menu
        self._press = None
        self._dragging = False
        self._tl = (0.0, 0.0)
        self.apply_scale()

    # ------------------------------------------------------------ геометрия
    def apply_scale(self):
        side = int(SIDE_UNITS * self.brain.k)
        self.setFixedSize(side, side)

    def _contact_in_widget(self) -> tuple[float, float]:
        k = self.brain.k
        a = math.radians(self.brain.angle)
        nx, ny = math.sin(a), -math.cos(a)
        half = self.width() / 2
        return half - nx * CENTER_UP * k, half - ny * CENTER_UP * k

    def sync(self):
        px, py = self._contact_in_widget()
        tlx, tly = self.brain.x - px, self.brain.y - py
        self._tl = (tlx, tly)
        self.move(int(round(tlx)), int(round(tly)))
        self.update()

    def keep_on_top(self):
        if self.isVisible():
            win32.set_topmost(int(self.winId()))

    # ------------------------------------------------------------ рисование
    def paintEvent(self, _event):
        b = self.brain
        k = b.k
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        px, py = self._contact_in_widget()
        p.save()
        p.translate(px, py)
        p.rotate(b.angle)
        p.scale(b.facing * k, k)
        draw_cat(p, b.pose(), self.pal)
        p.restore()

        ox, oy = self.x(), self.y()
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(8, int(16 * k)))
        p.setFont(font)
        for kind, wx, wy, _vx, _vy, age, life in b.particles:
            x, y = wx - ox, wy - oy
            fade = max(0.0, 1.0 - age / life)
            p.save()
            p.setOpacity(fade)
            p.translate(x, y)
            if kind == "heart":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#FF5C86"))
                p.drawPath(heart_path(9 * k))
            elif kind == "z":
                p.setPen(QColor(self.pal.outline))
                s = 0.7 + 0.5 * min(1.0, age / life * 1.5)
                p.scale(s, s)
                p.drawText(QPointF(0, 0), "z")
            elif kind == "!":
                p.setPen(QColor("#E0342B"))
                p.scale(1.4, 1.4)
                p.drawText(QPointF(-3 * k, 0), "!")
            elif kind == "?":
                p.setPen(QColor("#3E7BD6"))
                p.scale(1.3, 1.3)
                p.drawText(QPointF(-4 * k, 0), "?")
            elif kind == "note":
                p.setPen(QColor("#B5539B"))
                p.drawText(QPointF(0, 0), "♪")
            elif kind == "anger":  # «💢» — красная злая отметка
                pen = QPen(QColor("#E0342B"))
                pen.setWidthF(2.6 * k)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                r = 6 * k
                for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    p.drawLine(QPointF(sx * r * 0.35, sy * r), QPointF(sx * r * 0.35, sy * r * 0.35))
                    p.drawLine(QPointF(sx * r, sy * r * 0.35), QPointF(sx * r * 0.35, sy * r * 0.35))
            p.restore()

        if b.bubble:
            hx, hy = b.head_world()
            bx = min(max(hx - ox, 50 * k), self.width() - 50 * k)
            by = max(hy - oy - 26 * k, 40 * k)
            draw_bubble(p, bx, by, b.bubble, k, self.pal)
        p.end()

    # ------------------------------------------------------------ мышь
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = (e.globalPosition(), time.monotonic())
            self._dragging = False
        elif e.button() == Qt.RightButton:
            self.on_menu(self, e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._press is None or self._dragging:
            return
        d = e.globalPosition() - self._press[0]
        if math.hypot(d.x(), d.y()) > 6:
            self._dragging = True
            self.brain.start_drag()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self._dragging:
            self.brain.release()
        elif self._press is not None:
            self.brain.pet()
        self._press = None
        self._dragging = False


class ToyWindow(QWidget):
    """Окошко для клубка, мухи или миски."""
    UNITS = 70

    def __init__(self, toy):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                 | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.toy = toy
        side = int(self.UNITS * toy.k)
        self.setFixedSize(side, side)

    def _anchor(self):
        return self.width() / 2, self.height() * 0.7

    def sync(self):
        ax, ay = self._anchor()
        self.move(int(round(self.toy.x - ax)), int(round(self.toy.y - ay)))
        self.update()

    def keep_on_top(self):
        if self.isVisible():
            win32.set_topmost(int(self.winId()))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ax, ay = self._anchor()
        p.translate(ax, ay)
        p.scale(self.toy.k, self.toy.k)
        self.toy.draw(p)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.toy.poke()
