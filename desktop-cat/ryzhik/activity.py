"""Активность пользователя: как часто стучат по клавишам, когда двигали мышь.

Важно: какие именно клавиши нажаты — НЕ запоминается и никуда не уходит.
Хранятся только моменты нажатий (чтобы кот «печатал» в такт) и всё в памяти.
"""
from __future__ import annotations

import threading
import time
from collections import deque


class Activity:
    def __init__(self):
        self._lock = threading.Lock()
        self._presses: deque[float] = deque(maxlen=256)
        self.total_presses = 0
        self.last_input = time.monotonic()
        self._last_mouse = None
        self._listener = None
        self.keyboard_available = False
        self._start_keyboard()

    def _start_keyboard(self):
        try:
            from pynput import keyboard
        except Exception:
            return
        try:
            self._listener = keyboard.Listener(on_press=self._on_press)
            self._listener.daemon = True
            self._listener.start()
            self.keyboard_available = True
        except Exception:
            self._listener = None

    def _on_press(self, _key):  # сама клавиша игнорируется
        now = time.monotonic()
        with self._lock:
            self._presses.append(now)
            self.total_presses += 1
            self.last_input = now

    def note_mouse(self, x: int, y: int):
        if self._last_mouse is not None and self._last_mouse != (x, y):
            self.last_input = time.monotonic()
        self._last_mouse = (x, y)

    def typing_rate(self, window: float = 2.0) -> float:
        """Нажатий в секунду за последние window секунд."""
        now = time.monotonic()
        with self._lock:
            n = sum(1 for t in self._presses if now - t <= window)
        return n / window

    def idle_seconds(self) -> float:
        return time.monotonic() - self.last_input

    def stop(self):
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
