"""Доступ к окнам Windows через ctypes (без pywin32).

На других ОС все функции — безопасные заглушки: кот просто живёт на краях экрана.
Координаты физические: процесс per-monitor DPI aware (это делает Qt 6),
а масштабирование Qt мы отключаем — поэтому Qt и WinAPI говорят в одних пикселях.
"""
from __future__ import annotations

import os
import sys

IS_WINDOWS = sys.platform == "win32"

Rect = tuple[int, int, int, int]

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_TRANSPARENT = 0x00000020
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    DWMWA_CLOAKED = 14
    MONITOR_DEFAULTTONEAREST = 2
    HWND_TOPMOST = wintypes.HWND(-1)
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010

    SKIP_CLASSES = {
        "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland",
        "XamlExplorerHostIslandWindow", "Xaml_WindowedPopupClass",
    }
    DESKTOP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

    _OWN_PID = os.getpid()

    def _class_name(hwnd) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def _is_cloaked(hwnd) -> bool:
        val = wintypes.DWORD(0)
        hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
        return hr == 0 and val.value != 0

    def _rect(hwnd) -> Rect | None:
        r = wintypes.RECT()
        hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r))
        if hr != 0 and not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top, r.right, r.bottom

    def _pid(hwnd) -> int:
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _usable(hwnd) -> bool:
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return False
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex & (WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT):
            return False
        if user32.GetWindowTextLengthW(hwnd) == 0:
            return False
        if _class_name(hwnd) in SKIP_CLASSES:
            return False
        if _is_cloaked(hwnd):
            return False
        return _pid(hwnd) != _OWN_PID

    def list_windows() -> list[tuple[int, Rect]]:
        """Обычные видимые окна сверху вниз по z-порядку."""
        out: list[tuple[int, Rect]] = []

        @EnumWindowsProc
        def cb(hwnd, _lparam):
            try:
                if _usable(hwnd):
                    r = _rect(hwnd)
                    if r and r[2] - r[0] > 0 and r[3] - r[1] > 0:
                        out.append((int(hwnd), r))
            except Exception:
                pass
            return True

        user32.EnumWindows(cb, 0)
        return out

    def window_rect(hwnd: int) -> Rect | None:
        """Текущий прямоугольник окна, либо None если оно исчезло/свернулось."""
        h = wintypes.HWND(hwnd)
        if not user32.IsWindow(h) or not user32.IsWindowVisible(h) or user32.IsIconic(h) or _is_cloaked(h):
            return None
        return _rect(h)

    def foreground_is_fullscreen() -> bool:
        """Сейчас на переднем плане полноэкранное приложение (игра, видео)?"""
        h = user32.GetForegroundWindow()
        if not h or _pid(h) == _OWN_PID or _class_name(h) in DESKTOP_CLASSES:
            return False
        r = _rect(h)
        if not r:
            return False
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(user32.MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST), ctypes.byref(mi)):
            return False
        m = mi.rcMonitor
        return r[0] <= m.left and r[1] <= m.top and r[2] >= m.right and r[3] >= m.bottom

    def set_topmost(hwnd: int):
        user32.SetWindowPos(wintypes.HWND(hwnd), HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

else:  # не Windows: заглушки
    def list_windows() -> list[tuple[int, Rect]]:
        return []

    def window_rect(hwnd: int) -> Rect | None:
        return None

    def foreground_is_fullscreen() -> bool:
        return False

    def set_topmost(hwnd: int):
        pass


# ---------------------------------------------------------------- автозапуск

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "Ryzhik"


def _launch_command() -> str:
    if getattr(sys, "frozen", False):  # собранный .exe
        return f'"{sys.executable}"'
    exe = sys.executable
    low = exe.lower()
    if low.endswith("python.exe"):
        exe = exe[: -len("python.exe")] + "pythonw.exe"
    script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "run_cat.pyw"))
    return f'"{exe}" "{script}"'


def autostart_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool):
    if not IS_WINDOWS:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except OSError:
                pass
