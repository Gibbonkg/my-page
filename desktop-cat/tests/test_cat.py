"""Тесты мира и мозгов котика (без окон Windows и без экрана).

    python -m pytest tests -q
"""
import os
import random
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest  # noqa: E402

from savva import brain as brain_mod  # noqa: E402
from savva.brain import CatBrain  # noqa: E402
from savva.world import World, subtract  # noqa: E402

SCREEN = (0, 0, 1920, 1040)


class FakeActivity:
    def __init__(self):
        self.total_presses = 0
        self.rate = 0.0
        self.idle = 0.0

    def typing_rate(self, window=2.0):
        return self.rate

    def idle_seconds(self):
        return self.idle


@pytest.fixture
def windows(monkeypatch):
    """Фальшивые окна: словарь hwnd -> rect, который тест может менять."""
    wins = {}
    monkeypatch.setattr(brain_mod.win32, "window_rect", lambda h: wins.get(h))
    return wins


def build(world, wins, room=94):
    world.rebuild([SCREEN], [(h, r) for h, r in wins.items()], room)


def run(b, world, wins, seconds, cursor=(-5000, -5000), rebuild=True):
    acc = 0.0
    for _ in range(int(seconds / 0.025)):
        b.tick(0.025, cursor)
        acc += 0.025
        if rebuild and acc >= 0.25:
            acc = 0.0
            build(world, wins)
            b.after_world_rebuild()


# ---------------------------------------------------------------- world

def test_subtract():
    assert subtract([(0, 100)], 20, 30) == [(0, 20), (30, 100)]
    assert subtract([(0, 100)], -5, 200) == []
    assert subtract([(0, 10), (20, 30)], 5, 25) == [(0, 5), (25, 30)]


def test_screen_has_closed_loop():
    w = World()
    w.rebuild([SCREEN], [], 94)
    sides = sorted(s.side for s in w.segments)
    assert sides == ["ceil", "floor", "wall", "wall"]
    floor = next(s for s in w.segments if s.side == "floor")
    # из правого конца пола можно попасть на стену, со стены — на потолок и т.д.
    seg, steps = floor, 0
    while steps < 4:
        ex, ey = seg.point(seg.length)
        nxt = [o for o, _ in w.connected(seg, ex, ey)]
        assert nxt, f"тупик после {seg}"
        seg = nxt[0]
        steps += 1
    assert seg.side == "floor"


def test_window_top_occlusion():
    w = World()
    # окно 1 сверху перекрывает середину верхней кромки окна 2
    wins = [(1, (700, 200, 900, 600)), (2, (400, 300, 1400, 800))]
    w.rebuild([SCREEN], wins, 94)
    tops = sorted((min(s.ax, s.bx), max(s.ax, s.bx)) for s in w.segments if s.side == "top" and s.owner == 2)
    assert tops == [(400, 700), (900, 1400)]


def test_two_monitors_share_no_wall():
    w = World()
    w.rebuild([(0, 0, 1920, 1040), (1920, 0, 3840, 1040)], [], 94)
    walls = [s for s in w.segments if s.side == "wall"]
    xs = sorted(s.ax for s in walls)
    assert xs == [0, 3840]


# ---------------------------------------------------------------- brain

def make_brain(seed=1):
    world = World()
    return world, CatBrain(world, FakeActivity(), k=0.85, rng=random.Random(seed))


def test_drops_and_lands_on_floor(windows):
    world, b = make_brain()
    build(world, windows)
    b.spawn_drop(500, 30)
    run(b, world, windows, 2.0)
    assert b.mode == "surface"
    assert b.seg.is_floor
    assert abs(b.y - 1040) < 1


def test_lands_on_window_top(windows):
    windows[7] = (300, 500, 900, 900)
    world, b = make_brain()
    build(world, windows)
    b.spawn_drop(600, 40)
    run(b, world, windows, 1.5)
    assert b.mode == "surface" and b.seg.owner == 7
    assert abs(b.y - 500) < 1


def test_rides_moving_window(windows):
    windows[7] = (300, 500, 900, 900)
    world, b = make_brain()
    build(world, windows)
    b.spawn_drop(600, 40)
    run(b, world, windows, 1.5)
    b.behavior, b.btime = "sit", 100
    x0 = b.x
    windows[7] = (400, 450, 1000, 850)  # окно перетащили
    run(b, world, windows, 0.5)
    assert b.seg is not None and b.seg.owner == 7
    assert abs(b.x - (x0 + 100)) < 1 and abs(b.y - 450) < 1


def test_falls_when_window_closed(windows):
    windows[7] = (300, 500, 900, 900)
    world, b = make_brain()
    build(world, windows)
    b.spawn_drop(600, 40)
    run(b, world, windows, 1.5)
    del windows[7]
    run(b, world, windows, 0.1, rebuild=False)
    assert b.mode == "air"
    run(b, world, windows, 2.0)
    assert b.mode == "surface" and b.seg.side == "floor"


def test_climbs_corner_onto_wall(windows):
    world, b = make_brain()
    build(world, windows)
    b.spawn_drop(1800, 900)
    run(b, world, windows, 1.0)
    b.behavior, b.btime, b.dir = "explore", 100, 1
    run(b, world, windows, 3.0)
    assert b.seg.is_wall or b.seg.is_ceiling, b.seg
    # кот повернулся «спиной к стене»
    assert abs(b.angle - b.seg.angle) < 1 or b.seg.is_ceiling


def test_drag_and_throw(windows):
    world, b = make_brain()
    build(world, windows)
    b.spawn_drop(500, 900)
    run(b, world, windows, 1.0)
    b.start_drag()
    for i in range(20):
        b.tick(0.025, (500 + i * 40, 500))
    assert b.mode == "drag" and b.swing > 5
    b.release()
    assert b.mode == "air" and b.vx > 500
    run(b, world, windows, 4.0, cursor=(0, 0))
    assert b.mode == "surface"


def test_typing_makes_paws_move(windows):
    world, b = make_brain()
    build(world, windows)
    b.spawn_drop(500, 900)
    run(b, world, windows, 1.0)
    b.behavior, b.btime = "sit", 5
    b.activity.rate = 4.0
    paws = set()
    for i in range(40):
        if i % 4 == 0:
            b.activity.total_presses += 1
        b.tick(0.025, (0, 0))
        paws.add(b.paw)
    assert b.behavior == "type"
    assert {1, 2} <= paws


def test_long_random_life_is_stable(windows):
    """10 минут случайной жизни с окнами, которые двигаются и закрываются."""
    rng = random.Random(5)
    windows.update({1: (200, 300, 900, 800), 2: (1000, 150, 1700, 700), 3: (600, 600, 1300, 1000)})
    world, b = make_brain(seed=3)
    build(world, windows)
    b.spawn_drop(900, 40)
    kinds, sides = set(), set()
    for step in range(int(600 / 0.025)):
        if step % 400 == 0:
            h = rng.choice([1, 2, 3])
            if rng.random() < 0.2:
                windows.pop(h, None)
            else:
                x, y = rng.randint(0, 1400), rng.randint(60, 700)
                windows[h] = (x, y, x + rng.randint(300, 800), y + rng.randint(200, 500))
        cur = (rng.randint(0, 1920), rng.randint(0, 1040)) if step % 200 < 100 else (-9999, -9999)
        b.tick(0.025, cur)
        if step % 10 == 0:
            build(world, windows)
            b.after_world_rebuild()
        kinds.add(b.pose_kind())
        if b.seg is not None:
            sides.add(b.seg.side)
        l, t, r, bot = world.bounds
        assert l - 1 <= b.x <= r + 1 and t - 1 <= b.y <= bot + 1, (b.x, b.y, b.mode)
    assert {"stand", "sit", "air"} <= kinds
    assert "top" in sides and "floor" in sides


# ---------------------------------------------------------------- эмоции и занятия

from savva.toys import Ball, Bowl, Fly  # noqa: E402


def settle(windows, seed=1):
    world, b = make_brain(seed)
    build(world, windows)
    b.spawn_drop(800, 900)
    run(b, world, windows, 1.0)
    return world, b


def step_all(b, world, windows, seconds, cursor=(-5000, -5000)):
    for i in range(int(seconds / 0.025)):
        for t in list(world.toys):
            t.step(0.025)
            if not t.alive:
                world.toys.remove(t)
        b.tick(0.025, cursor)
        if i % 10 == 0:
            build(world, windows)
            b.after_world_rebuild()


def test_eats_from_bowl(windows):
    world, b = settle(windows)
    b.hunger = 0.9
    bowl = Bowl(world, 1200, 900, b.k)
    world.toys.append(bowl)
    b.notice_toy(bowl)
    seen = set()
    for _ in range(40):
        step_all(b, world, windows, 0.5)
        seen.add(b.behavior)
    assert "eat" in seen
    assert b.hunger < 0.3 and bowl.food < 0.5  # наелся — остаток может оставить


def test_plays_with_ball(windows):
    world, b = settle(windows)
    ball = Ball(world, 1100, 900, b.k, rng=random.Random(2))
    world.toys.append(ball)
    b.notice_toy(ball)
    step_all(b, world, windows, 12)
    assert b.swats >= 1 or b.behavior != "play"
    assert ball.on_floor


def test_hunts_and_catches_fly(windows):
    caught = 0
    for seed in range(6):
        world, b = settle(windows, seed)
        b.energy = 1.0
        fly = Fly(world, b.x + 120, b.y - 150, b.k, rng=random.Random(seed))
        world.toys.append(fly)
        b.notice_toy(fly)
        pounced = False
        for _ in range(int(25 / 0.025)):
            fly.retarget = 1.0  # пусть висит почти на месте
            fly.tx, fly.ty = b.x + 100, b.y - 140
            step_all(b, world, windows, 0.025)
            pounced = pounced or b.pounce
            if not fly.alive:
                caught += 1
                break
        assert pounced
    assert caught >= 1


def test_too_much_petting_makes_angry(windows):
    world, b = settle(windows)
    for _ in range(6):
        b.pet()
        b.tick(0.025, (0, 0))
    assert b.pose().mood == "angry"
    assert b.bubble == "Хватит!"


def test_shaking_makes_him_hiss(windows):
    world, b = settle(windows)
    b.start_drag()
    x = 500
    for i in range(80):
        x += 60 if (i // 4) % 2 == 0 else -60
        b.tick(0.025, (x, 400))
    assert b.t < b.angry_until and b.bubble == "Ш-ш-ш!"


def test_wakes_up_with_stretch_and_yawn(windows):
    world, b = settle(windows)
    b._set("sleep", 0.1)
    seen = []
    for _ in range(200):
        b.tick(0.025, (-9999, -9999))
        if not seen or seen[-1] != b.behavior:
            seen.append(b.behavior)
    assert seen[:3] == ["sleep", "stretch", "yawn"], seen


def test_hungry_cat_begs(windows):
    world, b = settle(windows)
    b.hunger = 0.95
    b._beg_timer = 0
    b._set("sit", 0.01)
    b.tick(0.025, (100, 100))
    assert b.behavior == "beg" and b.pose().mood == "sad"


def test_long_life_with_toys_is_stable(windows):
    rng = random.Random(9)
    windows.update({1: (200, 300, 900, 800), 2: (1000, 150, 1700, 700)})
    world, b = make_brain(seed=4)
    build(world, windows)
    b.spawn_drop(900, 40)
    behaviors = set()
    for step in range(int(900 / 0.025)):
        if step % 1200 == 0:
            kind = rng.choice([Ball, Fly, Bowl])
            world.toys.append(kind(world, rng.randint(100, 1800), rng.randint(100, 900), b.k, rng=rng))
            b.notice_toy(world.toys[-1])
        if step % 3000 == 0:
            b.hunger = rng.random()
            b.energy = rng.random()
            b.affection = rng.random()
        step_all(b, world, windows, 0.025, cursor=(rng.randint(0, 1920), rng.randint(0, 1040)))
        behaviors.add(b.behavior)
        b.pose()
        l, t, r, bot = world.bounds
        assert l - 1 <= b.x <= r + 1 and t - 1 <= b.y <= bot + 1
    assert len(behaviors) >= 14, behaviors
