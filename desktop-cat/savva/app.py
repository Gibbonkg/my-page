"""Запуск: котики, трей-иконка, главный цикл."""
from __future__ import annotations

import os
import random
import sys
import time

# Qt должен работать в физических пикселях, как WinAPI. Ставим ДО создания QApplication.
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")

from PySide6.QtCore import QDir, QLockFile, QSettings, QTimer, Qt  # noqa: E402
from PySide6.QtGui import QAction, QActionGroup, QCursor, QIcon, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402

from . import win32  # noqa: E402
from .activity import Activity  # noqa: E402
from .art import PALETTES, Pose, draw_head  # noqa: E402
from .brain import CatBrain  # noqa: E402
from .toys import Ball, Bowl, Fly  # noqa: E402
from .window import CatWindow, ToyWindow  # noqa: E402
from .world import World  # noqa: E402

TICK_MS = 25
WORLD_REFRESH = 0.25
SIZES = {"small": ("Маленький", 0.6), "medium": ("Средний", 0.85), "large": ("Большой", 1.15)}
MAX_CATS = 8


def make_icon(palette: str = "savva") -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(32, 38)
    p.scale(0.85, 0.85)
    draw_head(p, 0, 0, Pose(look=(0, 0.2)), PALETTES[palette])
    p.end()
    return QIcon(pm)


class DesktopCats:
    def __init__(self, qapp: QApplication):
        self.qapp = qapp
        self.settings = QSettings("Savva", "DesktopCat")
        self.size_name = str(self.settings.value("size", "medium"))
        if self.size_name not in SIZES:
            self.size_name = "medium"
        self.world = World()
        self.activity = Activity()
        self.cats: list[CatWindow] = []
        self.toy_windows: list[ToyWindow] = []
        self.hidden_for_fullscreen = False
        self._last = time.perf_counter()
        self._acc_world = 0.0
        self._acc_slow = 0.0
        self._acc_top = 0.0

        self.refresh_world()
        saved = str(self.settings.value("cats", "savva"))
        for name in [n for n in saved.split(",") if n in PALETTES][:MAX_CATS] or ["savva"]:
            self.add_cat(name, save=False)

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(make_icon(), qapp)
            self.tray.setToolTip("Савва — котик на рабочем столе")
            self.tray_menu = QMenu()
            self.tray_menu.aboutToShow.connect(lambda: self._fill_menu(self.tray_menu, None))
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(self._tray_clicked)
            self.tray.show()

        self.timer = QTimer()
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(TICK_MS)

    # ------------------------------------------------------------ мир и цикл
    @property
    def k(self) -> float:
        screen = self.qapp.primaryScreen()
        dpi = screen.logicalDotsPerInch() if screen else 96.0
        return SIZES[self.size_name][1] * max(1.0, dpi / 96.0)

    def refresh_world(self):
        areas = []
        for s in self.qapp.screens():
            g = s.availableGeometry()
            areas.append((g.x(), g.y(), g.x() + g.width(), g.y() + g.height()))
        try:
            windows = win32.list_windows()
        except Exception:
            windows = []
        self.world.rebuild(areas, windows, cat_room=110 * self.k)
        for c in self.cats:
            c.brain.after_world_rebuild()

    def tick(self):
        now = time.perf_counter()
        dt = now - self._last
        self._last = now
        pos = QCursor.pos()
        cursor = (pos.x(), pos.y())
        self.activity.note_mouse(*cursor)

        self._acc_world += dt
        if self._acc_world >= WORLD_REFRESH:
            self._acc_world = 0.0
            self.refresh_world()
        self._acc_slow += dt
        if self._acc_slow >= 1.0:
            self._acc_slow = 0.0
            self._check_fullscreen()
        self._acc_top += dt
        if self._acc_top >= 3.0:
            self._acc_top = 0.0
            for c in self.cats:
                c.keep_on_top()
            for tw in self.toy_windows:
                tw.keep_on_top()

        for tw in list(self.toy_windows):
            tw.toy.step(min(dt, 0.05))
            if not tw.toy.alive:
                self.toy_windows.remove(tw)
                if tw.toy in self.world.toys:
                    self.world.toys.remove(tw.toy)
                tw.close()
            elif not self.hidden_for_fullscreen:
                tw.sync()

        for c in list(self.cats):
            try:
                c.brain.tick(dt, cursor)
            except Exception as exc:  # кот не должен ронять всё приложение
                print("cat error:", exc, file=sys.stderr)
                c.brain.spawn_drop(cursor[0], self.world.bounds[1] + 20)
            if not self.hidden_for_fullscreen:
                c.sync()

    def _check_fullscreen(self):
        try:
            full = win32.foreground_is_fullscreen()
        except Exception:
            full = False
        if full != self.hidden_for_fullscreen:
            self.hidden_for_fullscreen = full
            for w in self.cats + self.toy_windows:
                w.setVisible(not full)

    # ------------------------------------------------------------ котики
    def add_cat(self, palette: str | None = None, save: bool = True, at_cursor: bool = False):
        if len(self.cats) >= MAX_CATS:
            return
        if palette is None:
            used = {c.palette_name for c in self.cats}
            free = [n for n in PALETTES if n not in used] or list(PALETTES)
            palette = random.choice(free)
        brain = CatBrain(self.world, self.activity, self.k)
        l, t, r, b = self.world.bounds
        if at_cursor:
            x = QCursor.pos().x()
        else:
            screen = self.qapp.primaryScreen().availableGeometry()
            x = random.uniform(screen.x() + 100, screen.x() + screen.width() - 100)
        brain.spawn_drop(x, t + 30)
        win = CatWindow(brain, palette, self._cat_menu)
        self.cats.append(win)
        win.sync()
        win.show()
        win.keep_on_top()
        if save:
            self._save()

    def remove_cat(self, win: CatWindow | None = None):
        if len(self.cats) <= 1:
            return
        win = win or self.cats[-1]
        self.cats.remove(win)
        win.close()
        self._save()

    def summon(self):
        x = QCursor.pos().x()
        t = self.world.bounds[1]
        for i, c in enumerate(self.cats):
            c.brain.spawn_drop(x + (i - len(self.cats) / 2) * 60 * self.k, t + 30)

    # ------------------------------------------------------------ игрушки и еда
    def _add_toy(self, toy):
        if sum(1 for t in self.world.toys if t.kind == toy.kind) >= 3:
            return
        self.world.toys.append(toy)
        tw = ToyWindow(toy)
        self.toy_windows.append(tw)
        tw.sync()
        tw.show()
        tw.keep_on_top()
        for c in self.cats:
            c.brain.notice_toy(toy)

    def give_ball(self):
        pos = QCursor.pos()
        ball = Ball(self.world, pos.x(), pos.y(), self.k)
        ball.vx = random.choice((-1, 1)) * 250 * self.k
        self._add_toy(ball)

    def release_fly(self):
        pos = QCursor.pos()
        self._add_toy(Fly(self.world, pos.x(), pos.y() - 40 * self.k, self.k))

    def put_bowl(self):
        """Поставить миску на пол рядом с первым котом (или под курсором)."""
        x = QCursor.pos().x()
        y = self.world.bounds[1] + 40
        cat = next((c.brain for c in self.cats if c.brain.mode == "surface" and c.brain.seg
                    and c.brain.seg.is_floor), None)
        if cat is not None:
            l, t, r, b = self.world.bounds
            x = max(l + 60 * self.k, min(r - 60 * self.k, cat.x + cat.facing * 110 * self.k))
            y = cat.y - 60 * self.k
        self._add_toy(Bowl(self.world, x, y, self.k))

    def set_size(self, name: str):
        self.size_name = name
        self.settings.setValue("size", name)
        for c in self.cats:
            c.brain.k = self.k
            c.apply_scale()
        self.refresh_world()

    def _save(self):
        self.settings.setValue("cats", ",".join(c.palette_name for c in self.cats))

    # ------------------------------------------------------------ меню
    def _tray_clicked(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.summon()

    def _cat_menu(self, win: CatWindow, global_pos):
        menu = QMenu()
        self._fill_menu(menu, win)
        menu.exec(global_pos)

    def _fill_menu(self, menu: QMenu, win: CatWindow | None):
        menu.clear()
        targets = [win] if win else self.cats

        for c in targets[:4]:
            info = menu.addAction(f"{c.pal.title}: {c.brain.status()}")
            info.setEnabled(False)
        menu.addSeparator()
        menu.addAction("Позвать котиков к курсору", self.summon)
        menu.addAction("Насыпать корм в миску", self.put_bowl)
        menu.addAction("Дать клубок", self.give_ball)
        menu.addAction("Запустить муху", self.release_fly)
        menu.addAction("Уложить спать", lambda: [c.brain.go_sleep() for c in targets])
        menu.addSeparator()

        add = menu.addMenu("Добавить котика")
        for name, pal in PALETTES.items():
            add.addAction(pal.title, lambda n=name: self.add_cat(n, at_cursor=True))
        rm = menu.addAction("Убрать этого котика" if win else "Убрать котика",
                            lambda: self.remove_cat(win))
        rm.setEnabled(len(self.cats) > 1)

        size_menu = menu.addMenu("Размер")
        group = QActionGroup(size_menu)
        for key, (title, _k) in SIZES.items():
            act = QAction(title, size_menu, checkable=True, checked=(key == self.size_name))
            act.triggered.connect(lambda _=False, kk=key: self.set_size(kk))
            group.addAction(act)
            size_menu.addAction(act)

        if win32.IS_WINDOWS:
            auto = QAction("Запускать вместе с Windows", menu, checkable=True,
                           checked=win32.autostart_enabled())
            auto.toggled.connect(win32.set_autostart)
            menu.addAction(auto)

        menu.addSeparator()
        menu.addAction("Выход", self.quit)

    def quit(self):
        self.timer.stop()
        self.activity.stop()
        if self.tray:
            self.tray.hide()
        for w in self.cats + self.toy_windows:
            w.close()
        self.qapp.quit()


def main():
    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setApplicationName("Savva")

    lock = QLockFile(os.path.join(QDir.tempPath(), "savva-desktop-cat.lock"))
    if not lock.tryLock(100):
        print("Савва уже запущен (иконка в трее).")
        return 0

    app = DesktopCats(qapp)  # noqa: F841 — держим ссылку
    return qapp.exec()


if __name__ == "__main__":
    sys.exit(main())
