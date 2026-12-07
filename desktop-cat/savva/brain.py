"""Мозги и физика котика. Без Qt-виджетов — можно гонять в тестах.

Позиция (x, y) — точка опоры (лапы) в пикселях экрана.
Режимы: surface — идёт/сидит на поверхности (пол, верх окна, стена, потолок),
        air — летит (прыжок, падение, бросок), drag — висит в руке за шкирку.
"""
from __future__ import annotations

import copy
import math
import random

from . import win32
from .art import Pose
from .world import Segment, World, same_segment as _same

G = 2300.0             # ускорение свободного падения, px/с² при k=1
SPEED = {              # условных единиц в секунду (× k = px/с)
    "walk": 55, "run": 175, "chase": 200, "explore": 130, "climb": 55,
}
MOVING = set(SPEED)
STRIDE = 46.0          # длина шага в условных единицах (для анимации лап)
HEAD = {               # где голова в локальных координатах позы
    "stand": (38, -64), "sit": (12, -70), "type": (12, -70), "sleep": (24, -24), "loaf": (26, -40),
    "air": (38, -62), "fall": (26, -66), "dangle": (0, -80),
}
SCRUFF = 98            # шкирка над лапами, единиц (за неё держим кота)


class CatBrain:
    def __init__(self, world: World, activity, k: float = 0.9, rng: random.Random | None = None):
        self.world = world
        self.activity = activity
        self.k = k
        self.rng = rng or random.Random()
        self.t = 0.0

        self.x = self.y = 0.0
        self.mode = "air"
        self.seg: Segment | None = None
        self.s = 0.0
        self.dir = 1
        self.facing = 1
        self.angle = 0.0
        self.owner_rect = None
        self.surface_time = 0.0

        self.vx = self.vy = 0.0
        self.air_kind = "fall"
        self.can_grab = False
        self.ignore_seg: Segment | None = None
        self.ignore_until = 0.0
        self.pounce = False

        self.behavior = "sit"
        self.btime = 2.0
        self.jump_plan = None
        self.chase_cooldown = 0.0
        self.startle_cooldown = 0.0

        # анимация и эмоции
        self.phase = 0.0
        self.tail = 0.0
        self.breath = 0.0
        self.blink = 0.0
        self._blink_t = 0.0
        self._next_blink = 2.0
        self.paw = 0
        self._last_paw = 1
        self._paw_t = 0.0
        self.squash = 0.0
        self.happy_until = 0.0
        self.startle_until = 0.0
        self.meow_until = 0.0
        self.swing = 0.0
        self.particles: list[list] = []
        self.bubble: str | None = None
        self.bubble_until = 0.0
        self._z_timer = 0.0

        self.cursor = (0.0, 0.0)
        self._last_cursor = None
        self.cursor_speed = 0.0
        self.drag_vx = self.drag_vy = 0.0
        self._seen_presses = getattr(activity, "total_presses", 0)
        self._sleep_keys = 0

    # ================================================================ публичное
    def spawn_drop(self, x: float, y: float):
        """Появиться: упасть сверху в точке (x, y)."""
        self.x, self.y = x, y
        self.facing = self.rng.choice((-1, 1))
        self._start_air(self.rng.uniform(-80, 80) * self.k, 0.0, "fall", grab=False)

    def tick(self, dt: float, cursor: tuple[float, float]):
        dt = max(0.0, min(dt, 0.05))
        self.t += dt
        self._track_cursor(dt, cursor)
        self._animate(dt)
        if self.mode == "surface":
            self._surface(dt)
        elif self.mode == "air":
            self._air(dt)
        else:
            self._drag(dt)
        self._update_particles(dt)
        target = self.seg.angle if self.mode == "surface" and self.seg else 0.0
        d = (target - self.angle + 540.0) % 360.0 - 180.0
        self.angle += d * min(1.0, dt * 14.0)
        if abs(d) < 0.3:
            self.angle = target
        self.angle = (self.angle + 180.0) % 360.0 - 180.0

    def after_world_rebuild(self):
        """Мир перестроен: найти свою поверхность заново (окна могли сдвинуться)."""
        if self.mode != "surface" or self.seg is None:
            return
        found = self.world.relocate(self.seg, self.x, self.y)
        if found is None:
            self._let_go(scared=self.seg.owner is not None)
            return
        seg, s = found
        self._attach(seg, s, keep_rect=True)

    def start_drag(self):
        self.mode = "drag"
        self.seg = None
        self.behavior = "dangle"
        self.swing = 0.0
        self.drag_vx = self.drag_vy = 0.0
        self.say(self.rng.choice(["Мяу!", "Ой!", "Мр?"]), 1.0)

    def release(self):
        vx = max(-2600.0, min(2600.0, self.drag_vx))
        vy = max(-2600.0, min(2600.0, self.drag_vy))
        thrown = math.hypot(vx, vy) > 600
        self._start_air(vx, vy, "fall" if thrown else "jump", grab=True)

    def pet(self):
        """Погладили (клик без перетаскивания)."""
        if self.behavior == "sleep":
            self._set("sit", 3.0)
            self.say("Мяу?", 1.4)
            return
        self.happy_until = self.t + 2.6
        for i in range(3):
            self._spawn("heart", dx=self.rng.uniform(-18, 18), dy=-30 - i * 8, life=1.2 + i * 0.2)
        self.say(self.rng.choice(["Мррр~", "Муррр", "♥"]), 1.6)
        if self.mode == "surface" and self.seg and self.seg.is_floor and self.behavior not in ("type",):
            self._set("pet", 2.6)

    def feed(self):
        self.happy_until = self.t + 3.0
        self.say("Ням!", 1.5)
        for i in range(2):
            self._spawn("heart", dx=self.rng.uniform(-14, 14), dy=-28 - i * 10, life=1.4)

    def go_sleep(self):
        if self.mode == "surface" and self.seg and self.seg.is_floor:
            self._set("sleep", self.rng.uniform(60, 180))
        elif self.mode == "surface":
            self._let_go()

    def say(self, text: str, duration: float = 1.5):
        self.bubble = text
        self.bubble_until = self.t + duration
        self.meow_until = self.t + min(0.5, duration)

    # ================================================================ геометрия позы
    def local_to_world(self, lx: float, ly: float) -> tuple[float, float]:
        a = math.radians(self.angle)
        ux, uy = lx * self.k * self.facing, ly * self.k
        return (self.x + ux * math.cos(a) - uy * math.sin(a),
                self.y + ux * math.sin(a) + uy * math.cos(a))

    def head_world(self) -> tuple[float, float]:
        return self.local_to_world(*HEAD.get(self.pose_kind(), HEAD["stand"]))

    def pose_kind(self) -> str:
        if self.mode == "drag":
            return "dangle"
        if self.mode == "air":
            return "fall" if self.air_kind == "fall" else "air"
        if self.seg is not None and self.seg.is_floor:
            b = self.behavior
            if b == "type":
                return "type"
            if b == "sleep":
                return "sleep"
            if b == "loaf":
                return "loaf"
            if b in ("sit", "pet", "stare"):
                return "sit"
        return "stand"

    def pose(self) -> Pose:
        kind = self.pose_kind()
        p = Pose(kind=kind, phase=self.phase % 1.0, tail=self.tail, blink=self.blink, breath=self.breath)
        if kind == "stand":
            moving = self.mode == "surface" and self.behavior in MOVING
            p.stride = 1.0 if moving else 0.0
            if self.behavior == "crouch":
                p.squash = 0.55
                p.ears_back = 0.3
        if kind == "type":
            p.paw = self.paw
        if kind == "air":
            p.vy = self.vy / (900.0 * self.k)
        if kind == "dangle":
            p.swing = self.swing
        if self.squash > p.squash:
            p.squash = self.squash
        if self.t < self.happy_until:
            p.happy = True
        if self.t < self.meow_until:
            p.mouth = "open"
        if self.t < self.startle_until:
            p.wide_eyes, p.ears_back, p.mouth, p.happy = True, 1.0, "open", False
        if self.behavior == "chase" or self.pounce:
            p.wide_eyes = True
        p.look = self._look()
        return p

    def _look(self) -> tuple[float, float]:
        hx, hy = self.head_world()
        dx, dy = self.cursor[0] - hx, self.cursor[1] - hy
        a = math.radians(self.angle)
        lx = dx * math.cos(a) + dy * math.sin(a)
        ly = -dx * math.sin(a) + dy * math.cos(a)
        lx *= self.facing
        m = math.hypot(lx, ly)
        if m < 1e-6:
            return 0.0, 0.0
        f = min(1.0, m / (120.0 * self.k)) / m
        return lx * f, ly * f

    # ================================================================ внутреннее
    def _set(self, behavior: str, duration: float):
        self.behavior = behavior
        self.btime = duration

    def _attach(self, seg: Segment, s: float, keep_rect: bool = False):
        old_owner = self.seg.owner if self.seg is not None else None
        self.mode = "surface"
        self.seg = copy.copy(seg)
        self.s = max(0.0, min(seg.length, s))
        self.x, self.y = self.seg.point(self.s)
        if seg.owner is None:
            self.owner_rect = None
        elif not keep_rect or old_owner != seg.owner or self.owner_rect is None:
            self.owner_rect = win32.window_rect(seg.owner)

    def _speed(self) -> float:
        return SPEED.get(self.behavior, 0.0) * self.k

    def _track_cursor(self, dt, cursor):
        cx, cy = float(cursor[0]), float(cursor[1])
        if self._last_cursor is not None and dt > 0:
            ivx = (cx - self._last_cursor[0]) / dt
            ivy = (cy - self._last_cursor[1]) / dt
            a = min(1.0, dt * 12.0)
            self.drag_vx += (ivx - self.drag_vx) * a
            self.drag_vy += (ivy - self.drag_vy) * a
            self.cursor_speed = math.hypot(self.drag_vx, self.drag_vy)
        self._last_cursor = (cx, cy)
        self.cursor = (cx, cy)

    def _animate(self, dt):
        excited = self.behavior in ("chase", "run", "explore") or self.mode != "surface"
        self.tail += dt * (5.0 if excited else 2.0)
        self.breath += dt * 2.2
        self.squash = max(0.0, self.squash - dt * 3.5)
        # моргание
        if self._blink_t > 0:
            self._blink_t -= dt
            self.blink = math.sin(math.pi * max(0.0, 1 - self._blink_t / 0.16))
            if self._blink_t <= 0:
                self.blink = 0.0
        else:
            self._next_blink -= dt
            if self._next_blink <= 0:
                self._blink_t = 0.16
                self._next_blink = self.rng.uniform(1.8, 6.0)
        # лапки при печати
        if self._paw_t > 0:
            self._paw_t -= dt
            if self._paw_t <= 0:
                self.paw = 0
        if self.bubble and self.t > self.bubble_until:
            self.bubble = None

    # ---------------------------------------------------------------- поверхность
    def _surface(self, dt):
        seg = self.seg
        if seg is None:
            self._start_air(0, 0, "fall")
            return
        # едем вместе с окном, если его тащат
        if seg.owner is not None:
            r = win32.window_rect(seg.owner)
            if r is None:
                self._let_go(scared=True)
                return
            if self.owner_rect is not None and r != self.owner_rect:
                o = self.owner_rect
                dx = (r[2] - o[2]) if seg.side == "right" else (r[0] - o[0])
                dy = r[1] - o[1]
                seg.shift(dx, dy)
            self.owner_rect = r

        if not seg.is_floor:
            self.surface_time += dt
        else:
            self.surface_time = 0.0

        self._react_to_keyboard(dt)
        self._react_to_cursor(dt)

        if self.behavior == "chase":
            self._chase_step()
        if self.mode != "surface":
            return

        spd = self._speed()
        if spd > 0:
            self.s += self.dir * spd * dt
            self.phase += spd / self.k / STRIDE * dt
            if self.s < 0 or self.s > self.seg.length:
                self._segment_end()
                if self.mode != "surface":
                    return
        self.s = max(0.0, min(self.seg.length, self.s))
        self.x, self.y = self.seg.point(self.s)
        self.facing = self.dir

        if self.behavior == "sleep":
            self._z_timer -= dt
            if self._z_timer <= 0:
                self._z_timer = 1.3
                self._spawn("z", dx=14, dy=-12, life=2.4)

        self.btime -= dt
        if self.btime <= 0:
            self._next_behavior()

    def _segment_end(self):
        seg = self.seg
        at_end = self.s > seg.length
        ex, ey = seg.point(seg.length if at_end else 0.0)
        opts = [(o, so) for o, so in self.world.connected(seg, ex, ey) if not _same(o, seg)]
        cont = [(o, so) for o, so in opts if (o.nx, o.ny) == (seg.nx, seg.ny)]
        corners = [(o, so) for o, so in opts if (o.nx, o.ny) != (seg.nx, seg.ny)]
        climb_pref = 1.0 if self.behavior in ("explore", "climb") else 0.35
        if self.behavior == "chase":
            climb_pref = 0.0

        if cont:
            o, so = cont[0]
            self._attach(o, so)
            return
        if corners and (not seg.is_floor or self.rng.random() < climb_pref):
            o, so = self.rng.choice(corners)
            self._attach(o, so)
            self.dir = 1 if so < o.length / 2 else -1
            if o.is_floor:
                if self.behavior == "climb":
                    self._set("walk", self.rng.uniform(2, 5))
            elif self.behavior not in ("climb", "explore"):
                self._set("climb", self.rng.uniform(4, 10))
            return
        if seg.is_floor:
            if (seg.side != "floor" and self.behavior in ("walk", "run", "explore")
                    and self.rng.random() < 0.4):
                # шагнуть с края окна вниз
                spd = self._speed()
                self._start_air(self.dir * spd * seg.tx, -60 * self.k, "jump", ignore=seg)
                return
            self.dir *= -1
            if self.behavior == "chase":
                self._set("sit", 1.5)
            return
        # край стены/потолка, дальше ничего
        if self.rng.random() < 0.5:
            self._let_go()
        else:
            self.dir *= -1

    def _next_behavior(self):
        seg = self.seg
        rng = self.rng
        if self.behavior == "crouch" and self.jump_plan is not None:
            tx, ty = self.jump_plan
            self.jump_plan = None
            self._jump_to(tx, ty)
            return
        if not seg.is_floor:
            tired = self.surface_time > 25
            r = rng.random()
            if r < (0.45 if tired else 0.18):
                self._let_go()
            elif r < 0.75:
                if rng.random() < 0.3:
                    self.dir *= -1
                self._set("climb", rng.uniform(3, 9))
            else:
                self._set("cling", rng.uniform(1, 3))
            return

        if self.behavior == "sleep":
            self._set("sit", rng.uniform(2, 4))
            self.say("*зевает*", 1.2)
            return
        idle = self.activity.idle_seconds() if self.activity else 0.0
        if idle > 120 and rng.random() < 0.6:
            self._set("sleep", rng.uniform(60, 240))
            return

        # как настоящий Савва: наверху любит лежать буханкой и смотреть вниз
        loaf_w = 3.5 if seg.side == "top" else 1.0
        options = [("loaf", loaf_w), ("sit", 3.0), ("walk", 4.0), ("run", 1.0), ("explore", 1.2), ("sleep", 0.35),
                   ("jump", 2.5), ("stare", 0.8)]
        hx, hy = self.head_world()
        if math.hypot(self.cursor[0] - hx, self.cursor[1] - hy) < 600 * self.k and self.t > self.chase_cooldown:
            options.append(("chase", 1.2))
        total = sum(w for _, w in options)
        r = rng.uniform(0, total)
        choice = options[-1][0]
        for name, w in options:
            r -= w
            if r <= 0:
                choice = name
                break

        if choice == "jump":
            if not self._plan_jump():
                self._set("walk", rng.uniform(2, 5))
        elif choice in ("walk", "run", "explore"):
            if rng.random() < 0.5:
                self.dir *= -1
            dur = {"walk": (2, 7), "run": (1, 3), "explore": (4, 12)}[choice]
            self._set(choice, rng.uniform(*dur))
        elif choice == "sleep":
            self._set("sleep", rng.uniform(20, 70))
        elif choice == "loaf":
            self._set("loaf", rng.uniform(6, 25))
        elif choice == "chase":
            self._set("chase", rng.uniform(3, 6))
        elif choice == "stare":
            self.dir = 1 if self.cursor[0] >= self.x else -1
            self._set("stare", rng.uniform(1.5, 3))
        else:
            self._set("sit", rng.uniform(2, 6))

    def _react_to_keyboard(self, dt):
        act = self.activity
        if act is None:
            return
        presses = act.total_presses
        new = presses - self._seen_presses
        self._seen_presses = presses
        on_floor = self.seg is not None and self.seg.is_floor
        if new > 0:
            if self.behavior == "sleep":
                self._sleep_keys += new
                if self._sleep_keys > 40:
                    self._sleep_keys = 0
                    self._set("sit", 2.0)
                    self.say("Мяу?", 1.2)
            elif self.behavior == "type":
                self._last_paw = 2 if self._last_paw == 1 else 1
                self.paw = self._last_paw
                self._paw_t = 0.11
        if not on_floor:
            return
        rate = act.typing_rate()
        if rate >= 1.5 and self.behavior in ("sit", "walk", "pet", "stare", "land", "loaf"):
            self._set("type", 1.5)
        elif self.behavior == "type" and rate >= 0.5:
            self.btime = max(self.btime, 1.0)

    def _react_to_cursor(self, dt):
        if self.behavior == "sleep" or self.t < self.startle_cooldown:
            return
        hx, hy = self.head_world()
        dist = math.hypot(self.cursor[0] - hx, self.cursor[1] - hy)
        if dist < 140 * self.k and self.cursor_speed > 2600:
            self.startle_cooldown = self.t + 4.0
            self.startle_until = self.t + 0.7
            self._spawn("!", dx=0, dy=-34, life=0.7, still=True)
            if self.seg is not None and self.seg.is_floor:
                if self.rng.random() < 0.5:
                    self._start_air(0.0, -520 * self.k, "fall", ignore=None)
                elif self.t > self.chase_cooldown:
                    self._set("chase", self.rng.uniform(2.5, 5))

    def _chase_step(self):
        seg = self.seg
        if seg is None or not seg.is_floor:
            self._set("climb", 2)
            return
        cx, cy = self.cursor
        st = seg.project(cx, cy)
        gap = st - self.s
        if abs(gap) > 30 * self.k:
            self.dir = 1 if gap > 0 else -1
            return
        above = self.y - cy
        self.chase_cooldown = self.t + 7.0
        if 30 * self.k < above < 380 * self.k:
            self.pounce = True
            self._jump_to(cx, cy + SCRUFF * 0.4 * self.k, extra=10)
        else:
            self._set("stare", 2.0)

    def _plan_jump(self) -> bool:
        tgt = self.world.pick_jump(self.x, self.y, self.seg, self.k)
        if tgt is None:
            return False
        seg, s, px, py = tgt
        self.dir = 1 if px >= self.x else -1
        self.facing = self.dir
        self.jump_plan = (px, py)
        self._set("crouch", 0.35)
        return True

    def _jump_to(self, tx: float, ty: float, extra: float = 60.0):
        g = G * self.k
        apex = min(self.y, ty) - extra * self.k - abs(tx - self.x) * 0.12
        vy0 = -math.sqrt(max(1.0, 2 * g * (self.y - apex)))
        t1 = -vy0 / g
        t2 = math.sqrt(max(0.0, 2 * (ty - apex) / g))
        vx = (tx - self.x) / max(0.15, t1 + t2)
        self.facing = 1 if vx >= 0 else -1
        self._start_air(vx, vy0, "jump", ignore=self.seg)

    def _let_go(self, scared: bool = False):
        seg = self.seg
        if seg is not None and seg.is_wall:
            self._start_air(seg.nx * 140 * self.k, -80 * self.k, "fall" if scared else "jump")
        else:
            self._start_air(0.0, 0.0, "fall" if (scared or (seg and seg.is_ceiling)) else "jump",
                            ignore=seg if seg is not None and seg.is_floor else None)

    def _start_air(self, vx, vy, kind, ignore: Segment | None = None, grab: bool = False):
        self.mode = "air"
        self.vx, self.vy = vx, vy
        self.air_kind = kind
        self.can_grab = grab
        self.ignore_seg = ignore
        self.ignore_until = self.t + 0.35
        self.seg = None
        self.owner_rect = None
        self.behavior = "air"
        if abs(vx) > 20:
            self.facing = 1 if vx > 0 else -1

    # ---------------------------------------------------------------- полёт
    def _air(self, dt):
        k = self.k
        self.vy = min(self.vy + G * k * dt, 2600 * k)
        if self.air_kind == "fall":
            self.vx *= max(0.0, 1.0 - 0.5 * dt)
            self.phase += dt * 3.0
        x0, y0 = self.x, self.y
        x1, y1 = x0 + self.vx * dt, y0 + self.vy * dt
        world = self.world

        ignore = self.ignore_seg if self.t < self.ignore_until else None
        hit = world.cross_floor(x0, y0, x1, y1, ignore=ignore)
        if hit is not None:
            self._land(*hit)
            return
        if self.can_grab:
            w = world.cross_wall(x0, y0, x1, y1)
            if w is not None:
                seg, s = w
                self._attach(seg, s)
                self.dir = 1 if seg.ty < 0 else -1
                self._set("climb", self.rng.uniform(2, 6))
                self.say("Цап!", 0.8)
                return
            c = world.cross_ceiling(x0, y0, x1, y1)
            if c is not None:
                seg, s = c
                self._attach(seg, s)
                self.dir = -1 if self.vx > 0 else 1
                self._set("climb", self.rng.uniform(2, 5))
                return

        l, t, r, b = world.bounds
        if x1 < l:
            x1, self.vx = l, abs(self.vx) * 0.4
        elif x1 > r:
            x1, self.vx = r, -abs(self.vx) * 0.4
        if y1 < t + 20 * k:
            y1, self.vy = t + 20 * k, abs(self.vy) * 0.2

        f = world.screen_floor(x1)
        if f is not None:
            seg, _ = f
            if y1 >= seg.ay:
                self._land(seg, seg.project(x1, seg.ay))
                return
        elif y1 > b + 40 * k:
            seg, s = world.nearest_floor(x1, y1)
            self._land(seg, s)
            return

        self.x, self.y = x1, y1
        if abs(self.vx) > 20:
            self.facing = 1 if self.vx > 0 else -1

    def _land(self, seg: Segment, s: float):
        impact = max(0.0, self.vy)
        self._attach(seg, s)
        self.dir = self.facing if seg.tx > 0 else -self.facing
        self.facing = self.dir
        self.squash = min(1.0, impact / (1500.0 * self.k))
        self.vx = self.vy = 0.0
        was_pounce = self.pounce
        self.pounce = False
        if was_pounce:
            self._set("sit", 1.5)
            self.happy_until = self.t + 1.2
        elif self.air_kind == "fall" and impact > 900 * self.k:
            self._set("sit", 1.2)
            self.say(self.rng.choice(["Мяу!", "Фух", "Ещё!"]), 1.0)
        else:
            self._set("land", 0.25)

    # ---------------------------------------------------------------- в руке
    def _drag(self, dt):
        cx, cy = self.cursor
        self.x, self.y = cx, cy + SCRUFF * self.k
        target = max(-40.0, min(40.0, self.drag_vx * 0.03 / max(0.3, self.k)))
        self.swing += (target - self.swing) * min(1.0, dt * 7.0)
        self.phase += dt * (1.2 + min(3.0, abs(self.drag_vx) / 600.0))
        self.facing = 1

    # ---------------------------------------------------------------- частицы
    def _spawn(self, kind: str, dx: float = 0, dy: float = 0, life: float = 1.5, still: bool = False):
        hx, hy = self.head_world()
        k = self.k
        if kind == "z":
            vx, vy = 14 * k * self.facing, -26 * k
        elif kind == "heart":
            vx, vy = self.rng.uniform(-12, 12) * k, -45 * k
        else:
            vx = vy = 0.0
        if still:
            vx = vy = 0.0
        self.particles.append([kind, hx + dx * k * self.facing, hy + dy * k, vx, vy, 0.0, life])

    def _update_particles(self, dt):
        alive = []
        for p in self.particles:
            p[1] += p[3] * dt
            p[2] += p[4] * dt
            p[5] += dt
            if p[5] < p[6]:
                alive.append(p)
        self.particles = alive
