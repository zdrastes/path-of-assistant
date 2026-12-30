"""Read-only trial detector for the left PoE2 panel. Never persist images or OCR text."""
from __future__ import annotations

import ctypes
import os
import re
import time
from ctypes import wintypes as wt

# Only titles are read. "Buy / Sell" is deliberately not a merchant-stash signal.
_MERCHANT = re.compile(r"\b(?:merchant(?:['’]s)?|торгов(?:ец|ца|ые вкладки|ая лавка))\b")
_STASH = re.compile(r"\b(?:stash|тайник|сундук|хранилище)\b")


def classify(title):
    title = " ".join(title.casefold().split())
    if _MERCHANT.search(title):
        return "merchant"
    if _STASH.search(title):
        return "stash"
    return "unknown"


def title_region(width, height):
    if width < 800 or height < 540:
        return None
    # Include the horizontal offset of the side panels on ultrawide displays.
    x = max(0, (width - round(height * 21 / 9)) // 2)
    return x, 0, min(width // 2, round(height * .76)), round(height * .16)


class _Window:
    """Bind private prototypes so the overlay's other Win32 calls are unaffected."""
    def __init__(self, game_pid):
        self.game_pid = game_pid
        user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        def bind(lib, name, result, *args):
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result
            setattr(self, name, fn)
        H, I, P = wt.HANDLE, ctypes.c_int, ctypes.c_void_p
        bind(user, "GetForegroundWindow", H)
        bind(user, "GetWindowThreadProcessId", wt.DWORD, H, P)
        bind(user, "GetClientRect", wt.BOOL, H, P)
        bind(user, "IsIconic", wt.BOOL, H)
        bind(user, "GetDC", H, H)
        bind(user, "ReleaseDC", I, H, H)
        bind(gdi, "CreateCompatibleDC", H, H)
        bind(gdi, "CreateDIBSection", H, H, P, wt.UINT, P, H, wt.DWORD)
        bind(gdi, "SelectObject", H, H, H)
        bind(gdi, "BitBlt", wt.BOOL, H, I, I, I, I, H, I, I, wt.DWORD)
        bind(gdi, "GdiFlush", wt.BOOL)
        bind(gdi, "DeleteObject", wt.BOOL, H)
        bind(gdi, "DeleteDC", wt.BOOL, H)

    def target(self):
        hwnd = self.GetForegroundWindow()
        if not hwnd or self.IsIconic(hwnd):
            return None
        pid, rect = wt.DWORD(), wt.RECT()
        self.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if (not pid.value or self.game_pid() != pid.value or not self.GetClientRect(hwnd, ctypes.byref(rect))
                or self.GetForegroundWindow() != hwnd):
            return None
        area = title_region(rect.right, rect.bottom)
        return (hwnd, pid.value, rect.right, rect.bottom, area) if area else None

    def capture(self, target, panel=False):
        from PIL import Image
        import struct
        hwnd, _, _, _, (x, y, w, h) = target
        if panel:
            w, h = min(target[2] // 2, target[2]-x), target[3]
        if not hwnd or self.target() != target:
            return None
        src = self.GetDC(hwnd)  # Only the verified client DC, never a desktop screenshot.
        if not src:
            return None
        dc = bitmap = old = None
        try:
            dc = self.CreateCompatibleDC(src)
            if not dc:
                return None
            info = ctypes.create_string_buffer(struct.pack("<IiiHH24x", 40, w, -h, 1, 32))
            data = ctypes.c_void_p()
            bitmap = self.CreateDIBSection(src, info, 0, ctypes.byref(data), None, 0)
            if not bitmap or not data.value:
                return None
            old = self.SelectObject(dc, bitmap)
            if not old or self.target() != target:
                return None
            if not self.BitBlt(dc, 0, 0, w, h, src, x, y, 0x00CC0020) or not self.GdiFlush():
                return None
            if self.target() != target:
                return None
            return Image.frombytes("RGB", (w, h), ctypes.string_at(data, w*h*4), "raw", "BGRX")
        finally:
            if old:
                self.SelectObject(dc, old)
            if bitmap:
                self.DeleteObject(bitmap)
            if dc:
                self.DeleteDC(dc)
            self.ReleaseDC(hwnd, src)


class _LocalOCR:
    """Use installed Windows recognizers through pywebview's pythonnet runtime."""
    def __init__(self):
        import clr
        import System
        clr.AddReference("System.Runtime.WindowsRuntime")
        from System.Runtime.InteropServices.WindowsRuntime import WindowsRuntimeBufferExtensions
        def winrt(name):
            return System.Type.GetType("Windows." + name + ", Windows.Foundation, ContentType=WindowsRuntime", True)
        ocr = winrt("Media.Ocr.OcrEngine")
        create = ocr.GetMethod("TryCreateFromLanguage")
        self.engines = []
        for lang in ("ru", "en-US"):
            locale = System.Activator.CreateInstance(winrt("Globalization.Language"), [lang])
            engine = create.Invoke(None, [locale])
            if engine is not None:
                self.engines.append(engine)
        if not self.engines:
            raise RuntimeError("No compatible OCR packs")
        self.recognize = ocr.GetMethod("RecognizeAsync")
        self.make = next(m for m in winrt("Graphics.Imaging.SoftwareBitmap").GetMethods()
                         if m.Name == "CreateCopyFromBuffer" and len(m.GetParameters()) == 4)
        self.gray = System.Enum.Parse(winrt("Graphics.Imaging.BitmapPixelFormat"), "Gray8")
        result = winrt("Media.Ocr.OcrResult")
        self.task = next(m for m in clr.GetClrType(System.WindowsRuntimeSystemExtensions).GetMethods()
                         if m.Name == "AsTask" and len(m.GetParameters()) == 1
                         and m.GetParameters()[0].ParameterType.Name.startswith("IAsyncOperation`")
                         ).MakeGenericMethod(result)
        self.text = result.GetProperty("Text")
        self.dispose = clr.GetClrType(System.IDisposable).GetMethod("Dispose")
        self.buffer = lambda raw: WindowsRuntimeBufferExtensions.AsBuffer(System.Array[System.Byte](raw))
        self.integer = System.Int32

    def read(self, image):
        from PIL import ImageOps
        # The panel title is bright over a dark background. Keep dark text on light for Windows OCR.
        scale = min(2, 200 / image.height)
        gray = image.convert("L").resize((round(image.width * scale), round(image.height * scale)))
        gray = ImageOps.expand(gray.point(lambda v: max(0, min(255, (180 - v) * 3))), 12, 255)
        bitmap = self.make.Invoke(None, [self.buffer(gray.tobytes()), self.gray,
                                         self.integer(gray.width), self.integer(gray.height)])
        try:
            for engine in self.engines:
                task = self.task.Invoke(None, [self.recognize.Invoke(engine, [bitmap])])
                if not task.Wait(1500):
                    raise TimeoutError("OCR stalled")
                label = classify(self.text.GetValue(task.Result) or "")
                if label != "unknown":
                    return label
            return "unknown"
        finally:
            self.dispose.Invoke(bitmap, None)


class PanelProbe:
    """Publish only a short-lived stable label. No actions, raw text, images or coordinates."""
    def __init__(self):
        self._window = None
        self._epoch = 0
        self._sample = (None, "idle", 0.0, 0)
        self._previous = None

    def focus_changed(self):
        self._epoch += 1

    def status(self):
        active = self._window
        target = active.target() if active else None
        window, label, stamp, epoch = self._sample
        if not target or target != window or time.monotonic() - stamp > 2 or epoch != self._epoch:
            return "idle"
        return label

    def poll(self, window, reader, stop):
        epoch = self._epoch
        target = window.target()
        if not target or stop.is_set():
            self._previous = None
            self._sample = (None, "idle", 0, epoch)
            return
        started = time.monotonic()
        frame = window.capture(target)
        valid = frame is not None and window.target() == target and epoch == self._epoch
        label = reader.read(frame) if valid else "unknown"
        if stop.is_set() or window.target() != target or time.monotonic() - started > 1 or epoch != self._epoch:
            self._previous = None
            self._sample = (None, "idle", 0, epoch)
            return
        same = self._previous == (target, label, epoch) and started - self._sample[2] <= 2
        self._sample = (target, label if same else "unknown", started, epoch)
        self._previous = (target, label, epoch)

    def watch(self, stop, game_pid, channel=None):
        if os.name != "nt":
            return
        try:
            window = self._window = _Window(game_pid)
            reader = None
            if channel:
                from app.panel_worker import LatestFrame
                worker = LatestFrame(stop, channel)
            while not stop.wait(.8):
                if reader is None and window.target():
                    reader = _LocalOCR()
                if reader is not None:
                    try:
                        self.poll(window, reader, stop)
                        if channel:
                            target, label, _, epoch = self._sample
                            worker.offer(window, target, label, epoch, self)
                    except Exception:
                        self.focus_changed()
                        reader = None
                        if stop.wait(10):
                            return
        except Exception:
            # Optional feature: absent CLR/WinRT and unsupported drivers never interrupt overlay hotkeys.
            self._sample = (None, "idle", 0, self._epoch)
        finally:
            self._window = None
