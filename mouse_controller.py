"""
mouse_controller.py
-------------------
Windows-only smooth mouse movement and click via SendInput / ctypes.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time
from dataclasses import dataclass
from typing import Optional, Tuple

MOUSEEVENTF_MOVE        = 0x0001
MOUSEEVENTF_LEFTDOWN    = 0x0002
MOUSEEVENTF_LEFTUP      = 0x0004
MOUSEEVENTF_ABSOLUTE    = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
INPUT_MOUSE             = 0
NORM_MAX                = 65535


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx",          wt.LONG),
        ("dy",          wt.LONG),
        ("mouseData",   wt.DWORD),
        ("dwFlags",     wt.DWORD),
        ("time",        wt.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wt.ULONG)),
    ]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type",   wt.DWORD),
        ("_input", _INPUTunion),
    ]


@dataclass
class MouseConfig:
    click_delay_ms: int  = 50
    trigger_only:   bool = False
    default_steps:  int  = 20


class MouseController:
    def __init__(self, config: Optional[MouseConfig] = None) -> None:
        self._cfg        = config or MouseConfig()
        self._send_input = ctypes.windll.user32.SendInput
        self._screen_w, self._screen_h = self._get_virtual_desktop_size()

    def update_config(self, config: MouseConfig) -> None:
        self._cfg = config

    def move_to(self, x: int, y: int) -> None:
        x, y   = self._clamp(x, y)
        nx, ny = self._to_norm(x, y)
        self._send_mouse(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)

    def smooth_move_to(self, x: int, y: int, smoothing: int = 5) -> None:
        steps        = max(1, min(smoothing, 500))
        x, y         = self._clamp(x, y)
        cur_x, cur_y = self._get_cursor_pos()
        dx = (x - cur_x) / steps
        dy = (y - cur_y) / steps
        for i in range(1, steps + 1):
            nx, ny = self._to_norm(*self._clamp(int(cur_x + dx * i), int(cur_y + dy * i)))
            self._send_mouse(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)
            time.sleep(0.001)

    def click(self) -> None:
        if self._cfg.trigger_only:
            return
        self._send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
        if self._cfg.click_delay_ms > 0:
            time.sleep(self._cfg.click_delay_ms / 1000.0)
        self._send_mouse(0, 0, MOUSEEVENTF_LEFTUP)

    def shoot(self, x: int, y: int) -> None:
        self.smooth_move_to(x, y, smoothing=self._cfg.default_steps)
        self.click()

    def _send_mouse(self, dx: int, dy: int, flags: int) -> None:
        mi  = MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=None)
        inp = INPUT(type=INPUT_MOUSE, _input=_INPUTunion(mi=mi))
        self._send_input(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _to_norm(self, x: int, y: int) -> Tuple[int, int]:
        return (
            int(x * NORM_MAX / max(self._screen_w - 1, 1)),
            int(y * NORM_MAX / max(self._screen_h - 1, 1)),
        )

    def _clamp(self, x: int, y: int) -> Tuple[int, int]:
        return (
            max(0, min(x, self._screen_w - 1)),
            max(0, min(y, self._screen_h - 1)),
        )

    @staticmethod
    def _get_cursor_pos() -> Tuple[int, int]:
        pt = wt.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    @staticmethod
    def _get_virtual_desktop_size() -> Tuple[int, int]:
        w = ctypes.windll.user32.GetSystemMetrics(78)
        h = ctypes.windll.user32.GetSystemMetrics(79)
        if w == 0 or h == 0:
            w = ctypes.windll.user32.GetSystemMetrics(0)
            h = ctypes.windll.user32.GetSystemMetrics(1)
        return w, h
