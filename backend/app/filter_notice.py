"""Read-only local filter watcher and passive, click-through Windows notice."""
from __future__ import annotations

import ctypes as c
import hashlib
import logging
import os
from pathlib import Path
import queue
import time

from app import loot

log = logging.getLogger("poe2.overlay")


class FilterWatcher:
    def __init__(self, path: Path):
        self.path = path
        self.stamp = self.digest = None
        self.changed()  # An existing filter on launch isn't a new update.

    def changed(self):
        try:
            if self.path.is_symlink():
                return False
            stat = self.path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
            if self.stamp == stamp or stat.st_size > 1_000_000:
                return False
            header, _, body = self.path.read_bytes().partition(b"\n")
        except OSError:
            return False
        self.stamp = stamp
        if not body or header != b"# POA-SHA256 " + hashlib.sha256(body).hexdigest().encode():
            return False
        if self.digest == header:
            return False
        self.digest = header
        return True


def preferences():
    """Saved settings may lag the running client. Never change its selected filter."""
    other, rebound = False, False
    try:
        path = loot.game_folder() / "poe2_production_Config.ini"
        with path.open(encoding="utf-8-sig", errors="replace") as stream:
            for line in stream:
                key, _, value = line.strip().partition("=")
                if key == "item_filter":
                    name = value.strip().strip('"').casefold().removesuffix(".filter")
                    other = name != Path(loot.FILTER_NAME).stem.casefold()
                elif key == "chat" and value.strip() != "13":
                    rebound = True
    except OSError:
        pass
    return other, rebound


def message(kind, ru, other=False):
    def tr(a, b):
        return a if ru else b

    if kind == "conflict":
        return tr("Alt+F занято", "Alt+F unavailable"), tr("В чате игры введите /reloaditemfilter", "Type /reloaditemfilter in game chat")
    if kind == "failed":
        return tr("Не удалось отправить команду", "Command not sent"), tr("В чате игры введите /reloaditemfilter", "Type /reloaditemfilter in game chat")
    if kind == "sent":
        return tr("Команда отправлена", "Command sent"), "/reloaditemfilter"
    if other:
        return tr("Фильтр обновлён  ·  Alt+F", "Filter updated  ·  Alt+F"), tr("В игре выберите Path of Assistant - Adaptive", "Select Path of Assistant - Adaptive in game")
    return tr("Фильтр обновлён", "Filter updated"), tr("Alt+F  ·  Перезагрузить в игре", "Alt+F  ·  Reload in game")


def banner(lines, scale):
    from PIL import Image, ImageDraw, ImageFont
    fonts = Path(os.environ["WINDIR"]) / "Fonts"
    px = lambda n: round(n * scale)
    image = Image.new("RGB", (px(366), px(60)), "#bf8b47")
    draw = ImageDraw.Draw(image)
    draw.rectangle((px(1), px(1), image.width-px(1)-1, image.height-px(1)-1), fill="#1c110e")
    for line, y, filename, size, color in zip(lines, (8, 32), ("segoeuib.ttf", "segoeui.ttf"),
                                               (15, 13), ("#ffd790", "#f0e2d2")):
        font = ImageFont.truetype(str(fonts / filename), px(size))
        draw.text((image.width//2, px(y)), line, font=font, fill=color, anchor="mt")
    return image


class NoticeWindow:
    """One native STATIC bitmap on its own message loop. Never show or activate the main HUD."""
    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        self.user = u = c.WinDLL("user32", use_last_error=True)
        self.gdi = g = c.WinDLL("gdi32", use_last_error=True)
        self.hwnd = self.bitmap = None

        def bind(fn, result, *args):
            fn.restype, fn.argtypes = result, args

        bind(u.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
             c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
        bind(u.GetForegroundWindow, w.HWND)
        bind(u.GetWindowRect, w.BOOL, w.HWND, c.POINTER(w.RECT))
        bind(u.GetDpiForWindow, w.UINT, w.HWND)
        bind(u.DestroyWindow, w.BOOL, w.HWND)
        bind(u.SetLayeredWindowAttributes, w.BOOL, w.HWND, w.COLORREF, w.BYTE, w.DWORD)
        bind(u.SetWindowPos, w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
        bind(u.SendMessageW, c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        bind(u.PeekMessageW, w.BOOL, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
        bind(u.DispatchMessageW, c.c_ssize_t, c.POINTER(w.MSG))
        bind(g.CreateBitmap, w.HBITMAP, c.c_int, c.c_int, w.UINT, w.UINT, c.c_void_p)
        bind(g.DeleteObject, w.BOOL, w.HANDLE)

    def close(self):
        if self.hwnd:
            self.user.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.bitmap:
            self.gdi.DeleteObject(self.bitmap)
            self.bitmap = None

    def show(self, lines):
        self.close()
        u = self.user
        game = u.GetForegroundWindow()
        rect = self.w.RECT()
        if not game or not u.GetWindowRect(game, c.byref(rect)):
            return
        scale = max(1, u.GetDpiForWindow(game) / 96)
        image = banner(lines, scale)
        width, height = image.size
        left = (rect.left + rect.right - width) // 2
        top = rect.top + round(64 * scale)
        # NOACTIVATE | LAYERED | TRANSPARENT | TOOLWINDOW | TOPMOST. WS_POPUP | SS_BITMAP.
        self.hwnd = u.CreateWindowExW(0x080800A8, "STATIC", None, 0x8000000E,
                                      left, top, width, height, None, None, None, None)
        self.bitmap = self.gdi.CreateBitmap(width, height, 1, 32, image.tobytes("raw", "BGRX"))
        if not self.hwnd or not self.bitmap:
            raise c.WinError(c.get_last_error())
        u.SendMessageW(self.hwnd, 0x0172, 0, self.bitmap)  # STM_SETIMAGE
        if not u.SetLayeredWindowAttributes(self.hwnd, 0, 245, 2):
            raise c.WinError(c.get_last_error())
        if not u.SetWindowPos(self.hwnd, -1, left, top, width, height, 0x50):  # SHOWWINDOW | NOACTIVATE
            raise c.WinError(c.get_last_error())

    def pump(self):
        msg = self.w.MSG()
        while self.hwnd and self.user.PeekMessageW(c.byref(msg), self.hwnd, 0, 0, 1):
            self.user.DispatchMessageW(c.byref(msg))


def watch(stop, events, foreground):
    from app.app_settings import ui_language
    window = NoticeWindow()
    watcher = FilterWatcher(loot.game_folder() / loot.FILTER_NAME)
    deadline = check = 0
    pending = False
    try:
        while not stop.is_set():
            try:
                kind = events.get(timeout=.08 if window.hwnd else .5)
            except queue.Empty:
                kind = None
            now = time.monotonic()
            if now >= check or kind == "sent":
                check = now + 2
                pending = watcher.changed() or pending
            if kind == "sent":
                pending = False
            if not (window.hwnd or pending or kind):
                continue
            if not foreground():
                window.close()
                continue
            if kind or pending:
                kind = kind or "updated"
                other = kind == "updated" and preferences()[0]
                try:
                    window.show(message(kind, ui_language() == "ru", other))
                except Exception:
                    window.close()
                    log.warning("Could not display filter notice", exc_info=True)
                deadline = now + (2 if kind == "sent" else 10)
                pending = False
            if now >= deadline:
                window.close()
            window.pump()
    finally:
        window.close()
