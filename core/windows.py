"""Janelas abertas no Windows."""
from __future__ import annotations

import ctypes


def list_visible_windows(exclude_titles: tuple[str, ...] = ("AutoClick Pro",)
                          ) -> list[tuple[int, str]]:
    """Enumera todas as janelas visíveis com título. Retorna [(hwnd, title), ...]."""
    windows: list[tuple[int, str]] = []
    user32 = ctypes.windll.user32

    def _cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title and title not in exclude_titles:
            windows.append((hwnd, title))
        return True

    cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user32.EnumWindows(cb_type(_cb), 0)
    windows.sort(key=lambda w: w[1].lower())
    return windows


def bring_to_front(hwnd: int) -> None:
    user32 = ctypes.windll.user32
    user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
