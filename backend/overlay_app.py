"""Path of Assistant — Windows In-Game Overlay Runner (WebView2).

- Never modifies Path of Exile 2 game files
- Never reads game process memory or injects DLLs
- Alt+E requests one item copy while the game is foreground
- Alt+F manually reloads the active item filter in PoE 2
- Uses standard Windows Borderless-Windowed always-on-top WebView2, standard
  RegisterHotKey desktop shortcuts, clipboard text parsing on Ctrl+C, and
  read-only tailing of PoE 2's logs/Client.txt.

Run directly:
    python backend/overlay_app.py
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import webbrowser
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    import ctypes.wintypes as wt
else:
    wt = None  # type: ignore[assignment]

# Ensure `app.*` imports resolve when executed from repo root or backend/
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.item_parser import ADVANCED_HEADER_RE, is_poe_item_text, strip_advanced_copy  # noqa: E402
from app import filter_notice, hot_priority  # noqa: E402
from app.game_panel_probe import PanelProbe  # noqa: E402
import game_watcher  # noqa: E402

LOG_PATH = BACKEND_DIR / "data" / "overlay.log"
POSITIONS_PATH = BACKEND_DIR / "data" / "overlay_positions.json"
SETTINGS_PATH = BACKEND_DIR / "data" / "overlay_settings.json"

logger = logging.getLogger("poe2.overlay")


def _configure_logging() -> None:
    """Set up file + stderr logging. Called from main() only, so importing this module never truncates the log."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [overlay] %(levelname)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stderr),
            logging.FileHandler(str(LOG_PATH), encoding="utf-8", mode="w"),
        ],
    )

IS_WINDOWS = sys.platform == "win32"

# Win32 constants
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
LWA_ALPHA = 0x00000002

HWND_TOPMOST = wt.HWND(-1) if wt is not None else -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020

SW_SHOWNOACTIVATE = 4
SW_HIDE = 0

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000

VK_OEM_3 = 0xC0  # " key on Turkish Q keyboard (` / ~ key on US keyboard, left of 1)

HOTKEY_TOGGLE_DRAWER = 1
HOTKEY_APPRAISE = 2
HOTKEY_DISMISS = 3
HOTKEY_PROFIT = 4
HOTKEY_FILTER = 5
VK_ESCAPE = 0x1B

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
HOTKEY_MOD_MASK = MOD_ALT | MOD_CONTROL | MOD_SHIFT

# A hotkey is (virtual-key code, MOD_* flags, label shown in the UI). Default: the " key left of 1.
Hotkey = tuple[int, int, str]
DEFAULT_HOTKEY: Hotkey = (VK_OEM_3, 0, '"')

# Keys that can't be the toggle: mouse buttons, bare modifiers / Windows keys, and Esc (the HUD's "back to mini").
_FORBIDDEN_HOTKEY_VKS = frozenset({0x01, 0x02, 0x04, 0x05, 0x06, 0x10, 0x11, 0x12, 0x14, 0x1B, 0x5B, 0x5C, 0x5D,
                                   0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5})
VK_C = 0x43
VK_E = 0x45
VK_Q = 0x51
VK_F = 0x46
VK_CONTROL = 0x11

CF_UNICODETEXT = 13

OVERLAY_TITLE = "Path of Assistant Overlay"

MODE_GEOMETRY: dict[str, tuple[int, int]] = {
    "mini": (340, 38),
    "compare": (430, 460),
    "drawer": (450, 660),
}

# The hotkey is only held while the game or the overlay itself is in front, so the key types normally elsewhere.
# The game is recognised by its program (PathOfExile.exe, PathOfExileSteam.exe, PathOfExile_x64*.exe, ...), not by
# window title: a browser tab or video called "Path of Exile 2 ..." must not count as the game.
GAME_EXE_PREFIX = "pathofexile"
GAME_WINDOW_TITLE = "path of exile 2"
OWN_PID = os.getpid()

# PoE can write the clipboard more than once for a single Ctrl+C; ignore the same text inside this window.
CLIP_DEBOUNCE_SECONDS = 1.5

MONITOR_DEFAULTTONULL = 0


Anchor = tuple[int, int, str]  # (edge x, top y, "left" | "right")


def _anchor_from_rect(rect: tuple[int, int, int, int], work: tuple[int, int, int, int] | None) -> Anchor:
    """One shared anchor for every mode: the window's top edge plus whichever side edge faces the screen edge.

    On the right half of the monitor the right edge is kept, so a wider drawer grows leftwards under the
    Mini HUD instead of jumping elsewhere; on the left half the left edge is kept.
    """
    left, top, right, _bottom = rect
    if work is not None:
        mid = (work[0] + work[2]) // 2
        if (left + right) // 2 > mid:
            return (right, top, "right")
    return (left, top, "left")


def _origin_from_anchor(anchor: Anchor, size: tuple[int, int]) -> tuple[int, int]:
    x, y, side = anchor
    return (x - size[0], y) if side == "right" else (x, y)


def _resolve_position(
    saved: tuple[int, int] | None,
    size: tuple[int, int],
    work_rect: tuple[int, int, int, int] | None,
    default: tuple[int, int],
) -> tuple[int, int]:
    """Place the window at the user's saved point, kept inside the work area of the monitor it was saved on."""
    if saved is None or work_rect is None:
        return default
    left, top, right, bottom = work_rect
    w, h = size
    x = max(left, min(saved[0], right - w))
    y = max(top, min(saved[1], bottom - h))
    return (x, y)


def _load_anchor(path: Path) -> Anchor | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        x, y, side = raw["anchor"]
        if side not in ("left", "right"):
            return None
        return (int(x), int(y), side)
    except Exception:
        return None


def _save_anchor(path: Path, anchor: Anchor) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"anchor": list(anchor)}), encoding="utf-8")
    except Exception as exc:
        logger.debug("Could not save overlay position: %s", exc)


def _validate_hotkey(vk: Any, mods: Any, label: Any) -> Hotkey:
    """Normalise a hotkey chosen in the overlay settings; raises ValueError with a message the UI can show."""
    try:
        vk_i, mods_i = int(vk), int(mods)
    except (TypeError, ValueError):
        raise ValueError("Unrecognised key.") from None
    if not 0x01 <= vk_i <= 0xFE or vk_i in _FORBIDDEN_HOTKEY_VKS:
        raise ValueError("That key can't be used. Pick another one.")
    if mods_i & ~HOTKEY_MOD_MASK:
        raise ValueError("Only Ctrl, Alt and Shift can be combined with the key.")
    if vk_i == VK_C and mods_i == MOD_CONTROL:
        raise ValueError("Ctrl+C is how PoE 2 copies items. Pick another key.")
    if vk_i == VK_C and mods_i == MOD_CONTROL | MOD_ALT:
        raise ValueError("Ctrl+Alt+C is reserved for item appraisal. Pick another key.")
    if vk_i == VK_E and mods_i == MOD_ALT:
        raise ValueError("Alt+E is reserved for item appraisal. Pick another key.")
    if vk_i == VK_Q and mods_i == MOD_ALT:
        raise ValueError("Alt+Q is reserved for resale crafting. Pick another key.")
    if vk_i == VK_F and mods_i == MOD_ALT:
        raise ValueError("Alt+F is reserved for reloading the active item filter. Pick another key.")
    text = str(label or "").strip()[:24] or f"Key {vk_i}"
    return (vk_i, mods_i, text)


def _load_hotkey(path: Path) -> Hotkey:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))["hotkey"]
        return _validate_hotkey(raw["vk"], raw.get("mods", 0), raw.get("label"))
    except Exception:
        return DEFAULT_HOTKEY


def _save_hotkey(path: Path, hotkey: Hotkey) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        vk, mods, label = hotkey
        data["hotkey"] = {"vk": vk, "mods": mods, "label": label}
        path.write_text(json.dumps(data), encoding="utf-8")
    except Exception as exc:
        logger.debug("Could not save overlay hotkey: %s", exc)


def _hotkey_payload(hotkey: Hotkey) -> dict[str, Any]:
    vk, mods, label = hotkey
    return {"vk": vk, "mods": mods, "label": label}


def _is_game_window(title: str, exe: str) -> bool:
    """True when a window with this title and program is Path of Exile 2 itself."""
    if exe:
        return exe.lower().startswith(GAME_EXE_PREFIX)
    # Program name unavailable (rare): fall back to the game's exact window title, never a substring.
    return title.strip().lower() == GAME_WINDOW_TITLE


def _hotkey_allowed(title: str, exe: str, pid: int, own_pid: int = OWN_PID) -> bool:
    """True when the foreground window is PoE 2 or this overlay (the only places the drawer key may be swallowed)."""
    if pid and pid == own_pid:
        return True
    return _is_game_window(title, exe)


def _clipboard_read_allowed(title: str, exe: str) -> bool:
    """The automatic watcher reads the clipboard text only for a copy made in the game window.

    A copy made in any other program (a browser, a chat, a password manager) is never read; to compare
    an item copied elsewhere the player uses the manual "Compare clipboard item" button or pastes it.
    """
    return _is_game_window(title, exe)


def _is_new_clip(text: str, now: float, last_text: str, last_at: float) -> bool:
    return text != last_text or (now - last_at) >= CLIP_DEBOUNCE_SECONDS

# Properly typed 64-bit Win32 prototypes (critical: untyped ctypes truncates 64-bit HWND & HWND_TOPMOST!)
if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
    _user32.FindWindowExW.restype = wt.HWND
    _user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
    _user32.FindWindowW.restype = wt.HWND

    _user32.IsWindow.argtypes = [wt.HWND]
    _user32.IsWindow.restype = wt.BOOL

    _user32.IsWindowVisible.argtypes = [wt.HWND]
    _user32.IsWindowVisible.restype = wt.BOOL

    _user32.IsIconic.argtypes = [wt.HWND]
    _user32.IsIconic.restype = wt.BOOL

    _user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = wt.LONG

    _user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    _user32.GetWindowRect.restype = wt.BOOL

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("rcMonitor", wt.RECT),
            ("rcWork", wt.RECT),
            ("dwFlags", wt.DWORD),
        ]

    _user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
    _user32.MonitorFromPoint.restype = wt.HMONITOR

    _user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wt.BOOL

    _user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, wt.LONG]
    _user32.SetWindowLongW.restype = wt.LONG

    _user32.SetWindowPos.argtypes = [
        wt.HWND,
        wt.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wt.UINT,
    ]
    _user32.SetWindowPos.restype = wt.BOOL

    _user32.SetLayeredWindowAttributes.argtypes = [
        wt.HWND,
        wt.COLORREF,
        wt.BYTE,
        wt.DWORD,
    ]
    _user32.SetLayeredWindowAttributes.restype = wt.BOOL

    _user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wt.BOOL

    _user32.SetForegroundWindow.argtypes = [wt.HWND]
    _user32.SetForegroundWindow.restype = wt.BOOL

    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wt.HWND

    _user32.GetWindowTextLengthW.argtypes = [wt.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int

    _user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int

    _user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wt.DWORD

    _kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    _kernel32.OpenProcess.restype = wt.HANDLE

    _kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    _kernel32.QueryFullProcessImageNameW.restype = wt.BOOL

    _kernel32.CloseHandle.argtypes = [wt.HANDLE]
    _kernel32.CloseHandle.restype = wt.BOOL
    _kernel32.GetTickCount.argtypes = []
    _kernel32.GetTickCount.restype = wt.DWORD

    _user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
    _user32.SystemParametersInfoW.restype = wt.BOOL

    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int

    if hasattr(_user32, "GetDpiForWindow"):
        _user32.GetDpiForWindow.argtypes = [wt.HWND]
        _user32.GetDpiForWindow.restype = wt.UINT

    _user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
    _user32.RegisterHotKey.restype = wt.BOOL

    _user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wt.BOOL

    _user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wt.MSG),
        wt.HWND,
        wt.UINT,
        wt.UINT,
        wt.UINT,
    ]
    _user32.PeekMessageW.restype = wt.BOOL

    _user32.GetClipboardSequenceNumber.argtypes = []
    _user32.GetClipboardSequenceNumber.restype = wt.DWORD

    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = wt.SHORT

    class _KeyInput(ctypes.Structure):
        _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("extra", ctypes.c_size_t)]

    class _InputData(ctypes.Union):
        # INPUT's largest variant is MOUSEINPUT (32 bytes on Win64, 24 on Win32).
        _fields_ = [("key", _KeyInput), ("padding", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("data", _InputData)]

    _user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    _user32.SendInput.restype = wt.UINT

    _user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
    _user32.IsClipboardFormatAvailable.restype = wt.BOOL

    _user32.OpenClipboard.argtypes = [wt.HWND]
    _user32.OpenClipboard.restype = wt.BOOL

    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wt.BOOL

    _user32.GetClipboardData.argtypes = [wt.UINT]
    _user32.GetClipboardData.restype = wt.HANDLE

    _kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalLock.restype = ctypes.c_void_p

    _kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wt.BOOL


def _http_get_json(url: str, timeout: float = 2.0) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def _http_post_json(url: str, payload: dict[str, Any], timeout: float = 5.0) -> dict[str, Any] | None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        logger.debug("POST %s failed: %s", url, exc)
        return None


def _resolve_server_port(explicit_port: int | None = None) -> int:
    """Find a running Path of Assistant server (saved port or 8765..8775), else first free port."""
    import socket

    if explicit_port is not None:
        return explicit_port
    env_port = os.environ.get("PORT", "").strip()
    if env_port.isdigit():
        return int(env_port)

    port_file = BACKEND_DIR / "data" / "server_port.txt"
    candidates: list[int] = []
    try:
        saved = port_file.read_text(encoding="utf-8").strip()
        if saved.isdigit() and len(saved) == 4 and 8765 <= int(saved) <= 8775:
            candidates.append(int(saved))
    except OSError:
        pass
    for p in range(8765, 8776):
        if p not in candidates:
            candidates.append(p)

    owned = game_watcher.server_ports() if IS_WINDOWS else None
    for p in candidates:
        if owned is not None and p not in owned:
            continue
        if _http_get_json(f"http://127.0.0.1:{p}/api/overlay/state", timeout=0.8):
            return p

    # Merchant pairing is scoped to the saved loopback port, even after a game-only shutdown.
    for p in candidates:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            sock.close()
    return 8765


def _ensure_backend_running(port: int, *, game_session: bool = False) -> subprocess.Popen[bytes] | None:
    """Start local FastAPI server if not already listening on 127.0.0.1:<port> with overlay support."""
    overlay_state_url = f"http://127.0.0.1:{port}/api/overlay/state"
    if (not IS_WINDOWS or port in game_watcher.server_ports()) and _http_get_json(overlay_state_url, timeout=1.5):
        logger.info("Reusing existing Path of Assistant server on port %d.", port)
        return None

    logger.info("Starting local Path of Assistant server on port %d...", port)
    try:
        port_file = BACKEND_DIR / "data" / "server_port.txt"
        port_file.parent.mkdir(parents=True, exist_ok=True)
        port_file.write_text(str(port), encoding="utf-8")
    except OSError:
        pass
    creation_flags = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW
    python_exe = sys.executable
    if IS_WINDOWS and python_exe.lower().endswith("pythonw.exe"):
        candidate = Path(python_exe).with_name("python.exe")
        if candidate.is_file():
            python_exe = str(candidate)

    if IS_WINDOWS:
        command = [python_exe, str(BACKEND_DIR / "game_server.py"), str(port)]
        if game_session:
            command.append("--game-session")
    else:
        command = [python_exe, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)]
    proc = subprocess.Popen(
        command,
        cwd=str(BACKEND_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creation_flags,
    )

    for _ in range(40):
        time.sleep(0.35)
        if (not IS_WINDOWS or port in game_watcher.server_ports()) and _http_get_json(overlay_state_url, timeout=1.0):
            logger.info("Backend server ready on http://127.0.0.1:%d", port)
            return proc
        if proc.poll() is not None:
            raise RuntimeError(f"Backend server exited early with code {proc.returncode}.")

    raise RuntimeError("Timed out waiting for local FastAPI server to start.")


def _get_screen_work_area() -> tuple[int, int, int, int]:
    """Return primary monitor work area (left, top, right, bottom) on Windows."""
    if not IS_WINDOWS:
        return (0, 0, 1920, 1080)
    rect = wt.RECT()
    SPI_GETWORKAREA = 0x0030
    if _user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return (rect.left, rect.top, rect.right, rect.bottom)
    w = _user32.GetSystemMetrics(0)
    h = _user32.GetSystemMetrics(1)
    return (0, 0, w or 1920, h or 1080)


def _monitor_work_area_at(x: int, y: int) -> tuple[int, int, int, int] | None:
    """Work area of the monitor containing (x, y), or None if that point is on no monitor (e.g. unplugged)."""
    if not IS_WINDOWS:
        return None
    hmon = _user32.MonitorFromPoint(wt.POINT(x, y), MONITOR_DEFAULTTONULL)
    if not hmon:
        return None
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not _user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
        return None
    r = info.rcWork
    return (r.left, r.top, r.right, r.bottom)


def _find_window_hwnd(title: str) -> int:
    if not IS_WINDOWS:
        return 0
    hwnd = None
    while hwnd := _user32.FindWindowExW(None, hwnd, None, title):
        pid = wt.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == OWN_PID:
            return int(hwnd)
    return 0


def _get_foreground_title() -> str:
    if not IS_WINDOWS:
        return ""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return ""
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _foreground_window_info() -> tuple[str, str, int]:
    """(title, program file name, pid) of the foreground window; empty values when unknown."""
    if not IS_WINDOWS:
        return ("", "", 0)
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return ("", "", 0)
    title = _get_foreground_title()
    pid = wt.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    if pid.value:
        handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if handle:
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wt.DWORD(len(buf))
                if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    exe = Path(buf.value).name
            finally:
                _kernel32.CloseHandle(handle)
    return (title, exe, int(pid.value))


def _foreground_is_game_or_overlay() -> bool:
    return _hotkey_allowed(*_foreground_window_info())


def _verified_game_pid() -> int:
    # Remapping requires an actual game executable, never just a matching title.
    _, exe, pid = _foreground_window_info()
    return pid if exe and _is_game_window("", exe) else 0


def _filter_game_pid(title: str, exe: str, pid: int) -> int:
    if title.strip().casefold() != GAME_WINDOW_TITLE:
        return 0
    return pid if exe.casefold() in {
        "pathofexile.exe", "pathofexilesteam.exe", "pathofexile_x64.exe", "pathofexile_x64steam.exe",
        "pathofexileegs.exe", "pathofexile_x64egs.exe",
    } else 0


def _filter_foreground() -> int:
    return _filter_game_pid(*_foreground_window_info())


def _send_filter_reload(pid: int) -> bool:
    """One explicit Alt+F, one fixed command. No clipboard access, retries or window activation."""
    if not IS_WINDOWS or not pid or _filter_foreground() != pid:
        return False
    if filter_notice.preferences()[1]:
        return False
    # The game may prefill a channel prefix. Select it before typing, independent of keyboard layout.
    enter = [(0x0D, 0, 0), (0x0D, 0, 2)]
    events = enter + [(VK_CONTROL, 0, 0), (0x41, 0, 0), (0x41, 0, 2), (VK_CONTROL, 0, 2)]
    events += [(0, ord(char), flags) for char in "/reloaditemfilter" for flags in (4, 6)]
    events += enter
    batch = (_Input * len(events))()
    for event, (vk, scan, flags) in zip(batch, events):
        event.type = 1
        event.data.key.vk, event.data.key.scan, event.data.key.flags = vk, scan, flags
    if any(_user32.GetAsyncKeyState(key) & 0x8000 for key in (VK_F, 0x12, VK_CONTROL, 0x10, 0x5B, 0x5C, 0x0D)):
        return False
    if _filter_foreground() != pid:
        return False
    return _user32.SendInput(len(batch), batch, ctypes.sizeof(_Input)) == len(batch)


def _send_item_copy(pid: int) -> bool:
    """Translate a single physical Alt+E into the copy chord. Leave the user's Alt key alone."""
    if not IS_WINDOWS or not pid:
        return False
    if any(_user32.GetAsyncKeyState(key) & 0x8000 for key in (VK_CONTROL, VK_C, 0x10, 0x5B, 0x5C)):
        return False
    # With Alt still down the game supplies the advanced copy. A quick tap gives a normal copy.
    batch = (_Input * 4)()
    for event, key, flags in zip(batch, (VK_CONTROL, VK_C, VK_C, VK_CONTROL), (0, 0, 2, 2)):
        event.type = 1  # INPUT_KEYBOARD
        event.data.key.vk = key
        event.data.key.flags = flags  # KEYEVENTF_KEYUP
    if _verified_game_pid() != pid:
        return False
    return _user32.SendInput(len(batch), batch, ctypes.sizeof(_Input)) == len(batch)


def _read_clipboard_text() -> str:
    """Safely read Unicode text from the Windows clipboard without extra dependencies."""
    if not IS_WINDOWS:
        return ""
    if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return ""

    for _ in range(3):
        if _user32.OpenClipboard(None):
            try:
                handle = _user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = _kernel32.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    _kernel32.GlobalUnlock(handle)
            finally:
                _user32.CloseClipboard()
        time.sleep(0.02)
    return ""


def _get_clipboard_seq() -> int:
    if not IS_WINDOWS:
        return 0
    return int(_user32.GetClipboardSequenceNumber())


class OverlayController:
    """Coordinates the native WebView2 window, Win32 styles, global hotkeys, and clipboard watcher."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}"
        self.window: Any = None
        self._hwnd: int = 0
        self._mode: str = "mini"
        self._show_mini_hud = False
        self._visible = False
        self._dismissals = 0
        self._hidden_by_focus: bool = False
        self._click_through: bool = False
        self._opacity: float = 0.94
        self._auto_compare_clipboard: bool = True
        self._auto_hide_outside_poe2: bool = False
        self._stop_event = threading.Event()
        self._panel_probe = PanelProbe()
        self.exit_signal = None
        self._lock = threading.Lock()
        self._last_clip_seq = _get_clipboard_seq()
        self._last_clip_text = ""
        self._last_clip_at = 0.0
        # Items waiting for the compare request, sent by their own thread so a slow backend never
        # stalls the clipboard / focus / topmost poll loop.
        self._clip_compare_queue: queue.Queue[tuple[str, str] | tuple[str, str, dict]] = hot_priority.Latest()
        self._timing_events: queue.Queue[dict] = queue.Queue(maxsize=64)
        self._dismiss_queue: queue.SimpleQueue[dict] = queue.SimpleQueue()
        self._timing_lock = threading.RLock()
        self._timing_seen: set[str] = set()
        self._timing_active: dict | None = None
        self._copy_timing: dict | None = None
        self._filter_events: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._reload_pending: tuple[int, float] | None = None
        self._compare_down = False
        self._compare_until = 0.0
        self._compare_pid = 0
        self._sale_chord_down = False
        self._sale_copy_until = 0.0
        self._sale_copy_pid = 0
        self._copy_source = "appraise"
        self._delivery = 0
        self._sale_requests = hot_priority.Latest()
        # Geometry changes come from the JS bridge, hotkey and clipboard threads: serialise them.
        self._geom_lock = threading.RLock()
        # One remembered anchor shared by mini, compare and drawer, persisted so a restart reopens in the same spot.
        self._anchor: Anchor | None = _load_anchor(POSITIONS_PATH)
        # Where we last put the window; if it is somewhere else now, the user dragged it.
        self._last_applied: tuple[int, int] | None = None
        # The drawer toggle; the hotkey thread re-registers whenever this changes.
        self._hotkey: Hotkey = _load_hotkey(SETTINGS_PATH)
        # While the settings panel is listening for a new key, release the old one so it can be picked again.
        self._hotkey_paused = False

    def attach_window(self, window: Any) -> None:
        self.window = window

    def _ensure_hwnd(self) -> int:
        if not IS_WINDOWS:
            return 0
        if self._hwnd and _user32.IsWindow(self._hwnd):
            return self._hwnd
        self._hwnd = _find_window_hwnd(OVERLAY_TITLE)
        return self._hwnd

    def _apply_win32_styles(self, *, ensure_visible: bool = False) -> None:
        if not IS_WINDOWS:
            return
        hwnd = self._ensure_hwnd()
        if not hwnd:
            return
        ex_style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex_style |= WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
        if self._click_through and self._mode == "mini":
            ex_style |= WS_EX_TRANSPARENT
        else:
            ex_style &= ~WS_EX_TRANSPARENT
        _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
        alpha = max(90, min(255, int(round(self._opacity * 255))))
        _user32.SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)

        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED
        if ensure_visible and self._visible and not self._hidden_by_focus:
            flags |= SWP_SHOWWINDOW
        ok = _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        if not ok:
            logger.warning("SetWindowPos(HWND_TOPMOST) returned False (err=%s)", ctypes.get_last_error())
        if flags & SWP_SHOWWINDOW:
            self._set_form_visible(hwnd, True)

    def _set_form_visible(self, hwnd: int, visible: bool) -> bool:
        """Keep WinForms and WebView2 in sync with the native window.

        SetWindowPos alone shows the frame but leaves a hidden-start WebView2 suspended.
        pywebview.show() explicitly activates the window, stealing input from PoE.
        """
        form = getattr(self.window, "native", None)
        if form is None:
            return False

        def update():
            if form.Visible == visible:
                return
            if not visible:
                form.Hide()
                return
            style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE)
            try:
                form.Show()
            finally:
                _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)

        if form.InvokeRequired:
            from System import Action
            form.Invoke(Action(update))
        else:
            update()
        return True

    def _panel_channel(self, payload=None):
        url = self.base_url + "/api/panels"
        if payload is None:
            return _http_get_json(url + "?brief=true", timeout=.6)
        return _http_post_json(url, payload, timeout=1.5)

    def _get_dpi_scale(self) -> float:
        if not IS_WINDOWS:
            return 1.0
        hwnd = self._ensure_hwnd()
        if hwnd and hasattr(_user32, "GetDpiForWindow"):
            try:
                dpi = int(_user32.GetDpiForWindow(hwnd))
                if 72 <= dpi <= 384:
                    return dpi / 96.0
            except Exception:
                pass
        return 1.0

    def _anchor_geometry(self, mode: str, *, physical: bool = False) -> tuple[int, int, int, int]:
        left, top, right, bottom = _get_screen_work_area()
        base_w, base_h = MODE_GEOMETRY.get(mode, MODE_GEOMETRY["mini"])
        scale = self._get_dpi_scale() if physical else 1.0
        w = int(round(base_w * scale))
        h = int(round(base_h * scale))
        margin = int(round(12 * scale))
        avail_w = max(320, right - left)
        avail_h = max(200, bottom - top)
        w = min(w, avail_w - margin * 2)
        h = min(h, avail_h - margin * 2)
        if mode == "mini":
            # Default Mini HUD spot is top-center so it never covers PoE 2's top-right minimap
            x = left + (avail_w - w) // 2
            y = top + int(round(8 * scale))
        else:
            x = right - w - margin
            y = top + margin
        return (x, y, w, h)

    def _deliver_item(self, command: str, payload: dict[str, Any]) -> None:
        """A hidden WebView may miss SSE. Deliver to this window only, once its page is ready."""
        if self.window is None:
            return
        self._delivery += 1
        ticket, dismissed = self._delivery, self._dismissals
        js = ("typeof window.__poaOverlayCommand === 'function' && "
              f"(window.__poaOverlayCommand({json.dumps(command)}, {json.dumps(payload)}), true)")

        def deliver():
            for attempt in range(32):
                if self._stop_event.is_set() or ticket != self._delivery or dismissed != self._dismissals:
                    return
                try:
                    if self.window.evaluate_js(js) is True:
                        return
                except Exception:
                    logger.debug("Overlay page not ready for %s", command)
                if attempt == 9 and ticket == self._delivery and dismissed == self._dismissals:
                    try:
                        self.window.load_url(self.base_url + "/overlay?native=1")
                    except Exception:
                        logger.debug("Overlay reload failed")
                self._stop_event.wait(.15)
            logger.warning("Overlay did not accept %s", command)
            timing = payload.get("timing") or ((payload.get("comparison") or {}).get("sale") or {}).get("timing")
            if timing:
                self._timing_event(timing, "no_result")

        threading.Thread(target=deliver, daemon=True).start()

    def _dispatch_ui_command(self, command: str, payload: dict[str, Any] | None = None) -> None:
        """Push overlay mode/tab commands directly to WebView2 JS (0ms) + SSE fallback."""
        data = payload or {}
        if self.window is not None:
            try:
                js = (
                    "window.__poaOverlayCommand && "
                    f"window.__poaOverlayCommand({json.dumps(command)}, {json.dumps(data)})"
                )
                self.window.evaluate_js(js)
            except Exception as exc:
                logger.debug("evaluate_js command(%s) failed: %s", command, exc)
        _http_post_json(
            f"{self.base_url}/api/overlay/command",
            {"command": command, "payload": data},
        )

    def _get_current_rect(self, hwnd: int) -> tuple[int, int, int, int] | None:
        if not IS_WINDOWS or not hwnd:
            return None
        r = wt.RECT()
        if _user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return (r.left, r.top, r.right, r.bottom)
        return None

    def _remember_user_position(self) -> None:
        """If the user dragged the window since we last placed it, make that spot the anchor for every mode."""
        with self._geom_lock:
            if self._last_applied is None or not self._visible or self._hidden_by_focus:
                return
            hwnd = self._ensure_hwnd()
            # A minimized window sits at (-32000, -32000): that is not a spot the user chose
            if not hwnd or _user32.IsIconic(hwnd) or not _user32.IsWindowVisible(hwnd):
                return
            cur = self._get_current_rect(hwnd)
            if cur is None or _monitor_work_area_at((cur[0] + cur[2]) // 2, cur[1] + 8) is None:
                return
            if abs(cur[0] - self._last_applied[0]) <= 2 and abs(cur[1] - self._last_applied[1]) <= 2:
                return
            work = _monitor_work_area_at((cur[0] + cur[2]) // 2, cur[1] + 8)
            self._anchor = _anchor_from_rect(cur, work)
            self._last_applied = (cur[0], cur[1])
            _save_anchor(POSITIONS_PATH, self._anchor)
            logger.info("Remembered overlay anchor %s (dragged in %s mode)", self._anchor, self._mode)

    def _show_window(self) -> None:
        """Show the hidden window without taking keyboard and mouse from the game (pywebview's show() activates it)."""
        hwnd = self._ensure_hwnd()
        if hwnd:
            _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        else:
            self.window.show()

    def _return_focus_to_game(self) -> None:
        """A click in the overlay takes keyboard and mouse from the game: give them back once it is closed."""
        hwnd = self._ensure_hwnd()
        if not hwnd or _user32.GetForegroundWindow() != hwnd:
            return
        # _find_window_hwnd deliberately accepts only windows owned by our process.
        game = _user32.FindWindowW(None, GAME_WINDOW_TITLE)
        if game:
            _user32.SetForegroundWindow(game)

    def _apply_win32_geometry(self, mode: str) -> None:
        if not IS_WINDOWS:
            return
        hwnd = self._ensure_hwnd()
        if not hwnd:
            return
        with self._geom_lock:
            if not self._visible or self._hidden_by_focus:
                return
            dx, dy, w, h = self._anchor_geometry(mode, physical=True)
            saved = _origin_from_anchor(self._anchor, (w, h)) if self._anchor else None
            work = _monitor_work_area_at(saved[0] + w // 2, saved[1] + 8) if saved else None
            x, y = _resolve_position(saved, (w, h), work, (dx, dy))
            flags = SWP_SHOWWINDOW | SWP_FRAMECHANGED | SWP_NOACTIVATE
            ok = _user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, flags)
            if not ok:
                logger.warning("SetWindowPos geometry failed (err=%s)", ctypes.get_last_error())
            self._last_applied = (x, y)
            if not self._set_form_visible(hwnd, True):
                self._show_window()

    def set_mode(self, mode: str, *, activate: bool = False) -> dict[str, Any]:
        with self._geom_lock:
            if mode == "mini":
                self._dismissals += 1
                self._end_timing("cancelled")
            return self._switch_mode(mode, activate=activate)

    def _hide_window(self) -> None:
        hwnd = self._ensure_hwnd()
        if hwnd:
            if not self._set_form_visible(hwnd, False):
                _user32.ShowWindow(hwnd, SW_HIDE)
        else:
            self.window.hide()

    def hide_overlay(self) -> dict[str, Any]:
        # X always hides, including when the user normally keeps the mini HUD visible.
        with self._geom_lock:
            self._dismissals += 1
            self._end_timing("cancelled")
            self._switch_mode("mini", activate=False, hide=True)
            return {"visible": self._visible}

    def _switch_mode(self, mode: str, *, activate: bool, hide: bool = False) -> dict[str, Any]:
        if mode not in MODE_GEOMETRY:
            mode = "mini"
        # Save where the user left the current mode before it is resized/moved for the next one
        self._remember_user_position()
        unlocked = False
        with self._lock:
            self._mode = mode
            was_hidden = not self._visible or self._hidden_by_focus
            self._visible = not hide and (mode != "mini" or self._show_mini_hud)
            self._hidden_by_focus = False
            # Automatically unlock click-through whenever expanding into compare or drawer
            if mode != "mini" and self._click_through:
                self._click_through = False
                unlocked = True
        if unlocked:
            # Otherwise the HUD keeps showing the lock badge after the drawer key unlocked the window
            self._publish_click_through(False)
        if self.window is not None:
            try:
                if mode == "mini" and IS_WINDOWS:
                    self._return_focus_to_game()
                if not self._visible:
                    self._hide_window()
                elif IS_WINDOWS and self._ensure_hwnd():
                    # Size the frame before resuming the WebView2 surface.
                    self._apply_win32_styles()
                    self._apply_win32_geometry(mode)
                else:
                    x, y, w, h = self._anchor_geometry(mode, physical=False)
                    self.window.resize(w, h)
                    self.window.move(x, y)
                    if was_hidden:
                        self.window.show()
            except Exception as exc:
                logger.warning("set_mode(%s) failed: %s", mode, exc)
        return {"mode": self._mode, "click_through": self._click_through}

    def set_opacity(self, opacity: float) -> dict[str, Any]:
        with self._lock:
            self._opacity = max(0.35, min(1.0, float(opacity)))
        # Only update layered alpha directly — never trigger SWP_FRAMECHANGED (prevents vertical jitter!)
        if IS_WINDOWS:
            hwnd = self._ensure_hwnd()
            if hwnd:
                alpha = max(90, min(255, int(round(self._opacity * 255))))
                _user32.SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)
        return {"opacity": self._opacity}

    def set_click_through(self, enabled: bool) -> dict[str, Any]:
        enabled = enabled and self._show_mini_hud
        self._remember_user_position()
        with self._lock:
            self._click_through = bool(enabled)
            if self._click_through and self._mode != "mini":
                self._mode = "mini"
        if self._click_through and self.window is not None:
            try:
                if IS_WINDOWS and self._ensure_hwnd():
                    self._apply_win32_geometry("mini")
                else:
                    x, y, w, h = self._anchor_geometry("mini", physical=False)
                    self.window.resize(w, h)
                    self.window.move(x, y)
            except Exception:
                pass
        self._apply_win32_styles(ensure_visible=True)
        return {"click_through": self._click_through, "mode": self._mode}

    def set_show_mini_hud(self, enabled: bool) -> dict[str, Any]:
        with self._geom_lock:
            self._show_mini_hud = bool(enabled)
            if not enabled:
                self._click_through = False
            if self._mode == "mini":
                self._switch_mode("mini", activate=False)
        return {"show_mini_hud": self._show_mini_hud}

    def set_auto_compare(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            self._auto_compare_clipboard = bool(enabled)
        return {"auto_compare_clipboard": self._auto_compare_clipboard}

    def set_auto_hide(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            self._auto_hide_outside_poe2 = bool(enabled)
            if not self._auto_hide_outside_poe2 and self._hidden_by_focus:
                self._hidden_by_focus = False
                if self.window is not None and self._visible:
                    if not IS_WINDOWS or not self._ensure_hwnd():
                        self.window.show()
                    self._apply_win32_styles(ensure_visible=True)
        return {"auto_hide_outside_poe2": self._auto_hide_outside_poe2}

    def compare_clipboard_now(self, source: str = "hotkey") -> dict[str, Any]:
        text = _read_clipboard_text().strip()
        if not text or not is_poe_item_text(text):
            return {"ok": False, "reason": "Clipboard does not contain a PoE 2 Ctrl+C item."}
        resp = _http_post_json(
            f"{self.base_url}/api/overlay/compare-item",
            {"raw_text": text, "source": source},
            timeout=5.0,
        )
        if not resp:
            return {"ok": False, "reason": "Backend comparison request failed."}
        if self._mode == "mini":
            self.set_mode("compare", activate=False)
        if resp.get("comparison"):
            self._deliver_item("show_result", {"item": text, "comparison": resp["comparison"], "mode": self._mode})
        return {"ok": True, "result": resp}

    def toggle_visible(self) -> dict[str, Any]:
        if not self._show_mini_hud:
            target = "mini" if self._visible else "drawer"
            self.set_mode(target, activate=target == "drawer")
            self._dispatch_ui_command("toggle_drawer", {"mode": target})
            return {"visible": self._visible}
        self._remember_user_position()
        with self._lock:
            self._visible = not self._visible
            self._hidden_by_focus = False
        if self.window is not None:
            try:
                if self._visible:
                    self._show_window()
                    self._apply_win32_styles(ensure_visible=True)
                else:
                    self.window.hide()
            except Exception as exc:
                logger.warning("toggle_visible failed: %s", exc)
        return {"visible": self._visible}

    def open_full_workspace(self) -> dict[str, Any]:
        webbrowser.open(self.base_url)
        return {"ok": True}

    def open_support_url(self) -> dict[str, Any]:
        webbrowser.open("https://buymeacoffee.com/ariftahab")
        return {"ok": True}

    def close_overlay(self) -> dict[str, Any]:
        self._remember_user_position()
        self._stop_event.set()
        if self.window is not None:
            def _destroy_later() -> None:
                try:
                    self.window.destroy()
                except Exception:
                    pass
            threading.Timer(0.05, _destroy_later).start()
        return {"ok": True}

    def get_hotkey(self) -> dict[str, Any]:
        return {"ok": True, "hotkey": _hotkey_payload(self._hotkey)}

    def set_hotkey(self, vk: Any, mods: Any, label: Any) -> dict[str, Any]:
        try:
            hotkey = _validate_hotkey(vk, mods, label)
        except ValueError as exc:
            return {"ok": False, "reason": str(exc), "hotkey": _hotkey_payload(self._hotkey)}
        self._hotkey = hotkey
        self._hotkey_paused = False
        _save_hotkey(SETTINGS_PATH, hotkey)
        logger.info("Drawer hotkey set to %s (vk=0x%02X mods=%d)", hotkey[2], hotkey[0], hotkey[1])
        return {"ok": True, "hotkey": _hotkey_payload(hotkey)}

    def reset_hotkey(self) -> dict[str, Any]:
        return self.set_hotkey(*DEFAULT_HOTKEY)

    def pause_hotkey(self, paused: bool) -> dict[str, Any]:
        self._hotkey_paused = bool(paused)
        return {"ok": True}

    def _sync_preferences_from_server(self) -> None:
        """Adopt the saved HUD preferences so the native window matches what the settings panel shows.

        Click-through always starts unlocked: a fresh overlay must be clickable, so the server is told too.
        """
        state = _http_get_json(f"{self.base_url}/api/overlay/state", timeout=3.0) or {}
        prefs = state.get("preferences") or {}
        if not prefs:
            return
        if "auto_compare_clipboard" in prefs:
            self.set_auto_compare(bool(prefs["auto_compare_clipboard"]))
        if "show_mini_hud" in prefs:
            self.set_show_mini_hud(bool(prefs["show_mini_hud"]))
        if "auto_hide_outside_poe2" in prefs:
            self.set_auto_hide(bool(prefs["auto_hide_outside_poe2"]))
        if isinstance(prefs.get("opacity"), (int, float)):
            self.set_opacity(float(prefs["opacity"]))
        if prefs.get("click_through"):
            self._publish_click_through(False)
        logger.info("Applied saved overlay preferences: %s", {k: prefs.get(k) for k in sorted(prefs)})

    def _publish_click_through(self, enabled: bool) -> None:
        """Tell the server (and through it the HUD) about a click-through change made on the native side."""
        threading.Thread(
            target=_http_post_json,
            args=(f"{self.base_url}/api/overlay/config", {"click_through": bool(enabled)}),
            daemon=True,
        ).start()

    def start_background_services(self) -> None:
        threading.Thread(target=self._init_styles_delayed, daemon=True).start()
        if IS_WINDOWS:
            threading.Thread(target=filter_notice.watch, args=(self._stop_event, self._filter_events,
                                                              _filter_foreground), daemon=True).start()
            threading.Thread(target=self._hotkey_loop, daemon=True).start()
            threading.Thread(target=self._clipboard_and_focus_loop, daemon=True).start()
            threading.Thread(target=self._clipboard_compare_loop, daemon=True).start()
            threading.Thread(target=self._timing_loop, daemon=True).start()
            if os.environ.get("POA_PANEL_PROBE", "1") != "0":
                threading.Thread(target=self._panel_probe.watch, args=(self._stop_event, _filter_foreground, self._panel_channel),
                                 name="panel-probe", daemon=True).start()

    def stop(self) -> None:
        self._stop_event.set()

    def _init_styles_delayed(self) -> None:
        for _ in range(30):
            if self._stop_event.is_set():
                return
            hwnd = self._ensure_hwnd()
            if hwnd:
                self._apply_win32_styles()
                self._apply_win32_geometry(self._mode)
                logger.info("Overlay HWND ready: %s (mode=%s, dpi_scale=%.2f)", hwnd, self._mode, self._get_dpi_scale())
                self._sync_preferences_from_server()
                return
            time.sleep(0.15)

    def _poll_filter_hotkey(self, now: float) -> None:
        # Never schedule commands from the filter watcher. Wait briefly for the physical chord
        # to be released so Enter cannot become Alt+Enter or go to a different application.
        if not self._reload_pending:
            return
        pid, pressed = self._reload_pending
        if self._hotkey_paused or self._stop_event.is_set() or _filter_foreground() != pid:
            self._reload_pending = None
            return
        if now - pressed < 1 and any(_user32.GetAsyncKeyState(k) & 0x8000 for k in (0x12, VK_F)):
            return
        self._reload_pending = None
        sent = now - pressed < 1 and _send_filter_reload(pid)
        self._filter_events.put("sent" if sent else "failed")

    def _hotkey_loop(self) -> None:
        """Register the drawer toggle and game-only shortcuts.

        RegisterHotKey swallows the key system-wide, so it is held only while PoE 2 or the overlay is in front;
        in every other app (Discord, a browser, an editor) the key types normally. A new binding from the
        settings panel is picked up here within ~0.2 s.
        """
        registered: Hotkey | None = None
        warned: Hotkey | None = None
        sale_pid = 0
        sale_warned = False
        craft_pid = 0
        craft_warned = False
        filter_pid = 0
        filter_warned = False
        esc_registered = False

        def _release() -> None:
            nonlocal registered
            if registered is not None:
                _user32.UnregisterHotKey(None, HOTKEY_TOGGLE_DRAWER)
                registered = None

        def _sync_registration() -> None:
            nonlocal registered, warned, sale_pid, sale_warned, esc_registered
            nonlocal craft_pid, craft_warned, filter_pid, filter_warned
            hotkey = self._hotkey
            title, exe, pid = _foreground_window_info()
            want = not self._hotkey_paused and _hotkey_allowed(title, exe, pid)
            game_pid = pid if want and exe and _is_game_window(title, exe) else 0
            # A comparison opens without taking focus. Its Esc otherwise goes to PoE.
            # When the overlay itself has focus, WebView handles Esc (including key capture).
            need_esc = bool(game_pid and self._visible and not self._hidden_by_focus and self._mode != "mini")
            if need_esc and not esc_registered:
                esc_registered = bool(_user32.RegisterHotKey(None, HOTKEY_DISMISS, MOD_NOREPEAT, VK_ESCAPE))
            elif not need_esc and esc_registered:
                _user32.UnregisterHotKey(None, HOTKEY_DISMISS)
                esc_registered = False
            if sale_pid and sale_pid != game_pid:
                _user32.UnregisterHotKey(None, HOTKEY_APPRAISE)
                sale_pid = 0
            if game_pid and not sale_pid:
                if _user32.RegisterHotKey(None, HOTKEY_APPRAISE, MOD_ALT | MOD_NOREPEAT, VK_E):
                    sale_pid, sale_warned = game_pid, False
                    logger.info("Registered Alt+E for item appraisal")
                elif not sale_warned:
                    logger.warning("Alt+E is already in use. Ctrl+Alt+C still appraises items.")
                    sale_warned = True
            if craft_pid and craft_pid != game_pid:
                _user32.UnregisterHotKey(None, HOTKEY_PROFIT)
                craft_pid = 0
            if game_pid and not craft_pid:
                if _user32.RegisterHotKey(None, HOTKEY_PROFIT, MOD_ALT | MOD_NOREPEAT, VK_Q):
                    craft_pid, craft_warned = game_pid, False
                elif not craft_warned:
                    logger.warning("Alt+Q is already in use. Use the Craft tab instead.")
                    craft_warned = True
            target = _filter_game_pid(title, exe, game_pid)
            if filter_pid and filter_pid != target:
                _user32.UnregisterHotKey(None, HOTKEY_FILTER)
                self._reload_pending = None
                filter_pid = 0
            if target and not filter_pid:
                if _user32.RegisterHotKey(None, HOTKEY_FILTER, MOD_ALT | MOD_NOREPEAT, VK_F):
                    filter_pid, filter_warned = target, False
                elif not filter_warned:
                    self._filter_events.put("conflict")
                    filter_warned = True
            if registered is not None and (not want or registered != hotkey):
                _release()
            if want and registered is None:
                vk, mods, label = hotkey
                if _user32.RegisterHotKey(None, HOTKEY_TOGGLE_DRAWER, mods | MOD_NOREPEAT, vk):
                    registered = hotkey
                    warned = None
                    logger.info("Registered drawer hotkey %s while PoE 2 / overlay is focused", label)
                elif warned != hotkey:
                    warned = hotkey
                    logger.warning("Could not register drawer hotkey %s (already in use by another app).", label)

        msg = wt.MSG()
        PM_REMOVE = 0x0001
        tick = 0
        try:
            while not self._stop_event.is_set():
                if tick % 4 == 0 or esc_registered or self._mode != "mini":
                    _sync_registration()
                tick += 1
                self._poll_filter_hotkey(time.monotonic())
                if _user32.PeekMessageW(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, PM_REMOVE):
                    hk_id = int(msg.wParam)
                    pressed_at = time.monotonic()
                    # MSG.time includes time spent in the Win32 queue. Both counters wrap at 32 bits.
                    if getattr(msg, "time", 0):
                        pressed_at -= ((_kernel32.GetTickCount() - msg.time) & 0xFFFFFFFF) / 1000
                    logger.info("Hotkey pressed: id=%d (current mode=%s)", hk_id, self._mode)
                    if hk_id == HOTKEY_APPRAISE and sale_pid and not self._hotkey_paused:
                        self._sale_requests.put((sale_pid, pressed_at, "appraise"))
                    elif hk_id == HOTKEY_PROFIT and craft_pid and not self._hotkey_paused:
                        self._sale_requests.put((craft_pid, pressed_at, "profit"))
                    elif hk_id == HOTKEY_FILTER and filter_pid and not self._hotkey_paused:
                        if self._reload_pending is None and _filter_foreground() == filter_pid:
                            self._reload_pending = (filter_pid, time.monotonic())
                    elif hk_id == HOTKEY_DISMISS and esc_registered:
                        if self._mode != "mini" and not self._hotkey_paused and _foreground_is_game_or_overlay():
                            self.set_mode("mini")
                            _sync_registration()
                            self._dispatch_ui_command("collapse")
                    elif hk_id == HOTKEY_TOGGLE_DRAWER:
                        next_mode = "mini" if self._mode == "drawer" else "drawer"
                        self.set_mode(next_mode, activate=(next_mode == "drawer"))
                        _sync_registration()
                        self._dispatch_ui_command("toggle_drawer", {"mode": next_mode})
                else:
                    time.sleep(0.05)
        finally:
            if esc_registered:
                _user32.UnregisterHotKey(None, HOTKEY_DISMISS)
            if sale_pid:
                _user32.UnregisterHotKey(None, HOTKEY_APPRAISE)
            if craft_pid:
                _user32.UnregisterHotKey(None, HOTKEY_PROFIT)
            if filter_pid:
                _user32.UnregisterHotKey(None, HOTKEY_FILTER)
            _release()

    def _timing_loop(self) -> None:
        """A stalled local metrics write must never delay the next item copy."""
        while not self._stop_event.is_set():
            while not self._dismiss_queue.empty():
                control = self._dismiss_queue.get_nowait()
                for _ in range(2):
                    if _http_post_json(f"{self.base_url}/api/overlay/timings/dismiss", control, timeout=.5):
                        break
            try:
                event = self._timing_events.get(timeout=.5)
            except queue.Empty:
                continue
            _http_post_json(f"{self.base_url}/api/overlay/timings", event, timeout=1)

    def _timing_event(self, timing: dict, stage: str) -> None:
        elapsed = time.time_ns() // 1_000_000 - timing["started_ms"]
        if 0 <= elapsed <= 300_000:
            try:
                self._timing_events.put_nowait({**timing, "stage": stage, "ms": elapsed})
            except queue.Full:
                pass

    def _end_timing(self, stage: str) -> None:
        with self._timing_lock:
            if self._timing_active:
                if stage == "cancelled" and self._timing_active["key"] == "alt_e":
                    self._dismiss_queue.put(self._timing_active)
                self._timing_event(self._timing_active, stage)
                self._timing_active = None

    def _start_timing(self, source: str, pressed_at: float) -> dict:
        # Timestamp back to WM_HOTKEY, including the hand-off to the clipboard thread.
        started = time.time_ns() // 1_000_000 - round((time.monotonic() - pressed_at) * 1000)
        hot_priority.foreground()
        timing = {"started_ms": started, "id": uuid.uuid4().hex,
                  "key": "alt_q" if source == "profit" else "alt_e",
                  "cache": "warm" if source in self._timing_seen else "cold"}
        self._timing_seen.add(source)
        with self._timing_lock:
            self._end_timing("cancelled")
            self._timing_active = timing
            self._timing_event(timing, "start")
        return timing

    def _clipboard_compare_loop(self) -> None:
        """Send queued Ctrl+C items to the backend, newest only, off the poll thread."""
        while not self._stop_event.is_set():
            try:
                request = self._clip_compare_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                while True:  # several copies while a request was running: only the last one matters
                    request = self._clip_compare_queue.get_nowait()
            except queue.Empty:
                pass
            text, source, *metadata = request
            timing = metadata[0] if metadata else None
            try:
                dismissals, delivery = self._dismissals, self._delivery
                resp = _http_post_json(
                    f"{self.base_url}/api/overlay/compare-item",
                    {"raw_text": text, "source": source, **({"timing": timing} if timing else {})},
                    timeout=15.0,
                )
                with self._geom_lock:
                    if timing and not resp:
                        self._timing_event(timing, "no_result")
                    if not resp or dismissals != self._dismissals or delivery != self._delivery:
                        continue
                    if self._mode == "mini":
                        self.set_mode("compare", activate=False)
                    if resp.get("comparison"):
                        self._deliver_item("show_result", {"item": text, "comparison": resp["comparison"],
                                                          "mode": self._mode})
            except Exception as exc:
                logger.debug("Clipboard compare failed: %s", exc)

    def _request_appraisal(self, pid: int, now: float, source: str = "appraise", timing: dict | None = None) -> None:
        """Run on the clipboard thread so the baseline and the copy cannot race the watcher."""
        if self._hotkey_paused or not pid or _verified_game_pid() != pid:
            if timing:
                self._timing_event(timing, "cancelled")
            return
        self._last_clip_seq = _get_clipboard_seq()
        self._sale_copy_until = 0.0
        if _send_item_copy(pid):
            self._copy_timing = timing
            self._copy_source = source
            self._sale_copy_pid = pid
            self._sale_copy_until = now + .35
        elif timing:
            self._timing_event(timing, "no_result")

    def _poll_item_copy(self, seq: int, chord: bool, now: float, *, compare=False, cancel=False) -> None:
        """Observe Ctrl+Alt+C without swallowing it: PoE itself must still make the copy."""
        if self._copy_timing and now >= self._sale_copy_until:
            self._timing_event(self._copy_timing, "no_result")
            self._copy_timing = None
        if cancel:
            self._compare_until = 0.0
        copying = compare and not self._compare_down and not self._hotkey_paused and not cancel
        self._compare_down = compare
        pressed = chord and not self._sale_chord_down and not self._hotkey_paused
        self._sale_chord_down = chord
        changed = seq != self._last_clip_seq
        self._last_clip_seq = seq
        if not (changed or pressed or copying):
            return
        title, exe, pid = _foreground_window_info()
        if not _clipboard_read_allowed(title, exe):
            self._sale_copy_until = self._compare_until = 0.0
            return
        if copying and self._auto_compare_clipboard and now >= self._sale_copy_until:
            self._compare_until, self._compare_pid = now + .35, pid
        if pressed and not (now < self._sale_copy_until and self._sale_copy_pid == pid):
            self._copy_timing = None
            self._copy_source = "appraise"
            self._sale_copy_pid = pid
            self._sale_copy_until = now + 0.35
        if not changed:
            return
        sale = now < self._sale_copy_until and self._sale_copy_pid == pid
        self._sale_copy_until = 0.0
        explicit_copy = now < self._compare_until and pid == self._compare_pid
        self._compare_until = 0.0
        if not (sale or (self._auto_compare_clipboard and explicit_copy)):
            return
        text = _read_clipboard_text().strip()
        if not text or not is_poe_item_text(text):
            return
        # Debounce the original copy before removing advanced rolls, even if PoE writes it twice.
        if not sale and not _is_new_clip(text, now, self._last_clip_text, self._last_clip_at):
            return
        self._last_clip_text, self._last_clip_at = text, now
        timing = self._copy_timing if sale else None
        self._copy_timing = None
        if not timing:
            self._end_timing("cancelled")
        if sale:
            text = "\n".join(strip_advanced_copy(line) for line in text.splitlines()
                             if not ADVANCED_HEADER_RE.match(line))
        if sale and self._copy_source == "profit":
            self.set_mode("drawer", activate=False)
            self._deliver_item("craft_for_sale", {"item": text, **({"timing": timing} if timing else {})})
            return
        self._clip_compare_queue.put((text, "appraise", timing) if timing else
                                     (text, "appraise" if sale else "clipboard"))

    def _clipboard_and_focus_loop(self) -> None:
        """Sample the copy chord promptly, keeping window and focus maintenance on the slower timer."""
        tick = 0
        next_focus = 0.0
        last_hwnd = None
        while not self._stop_event.is_set():
            try:
                # Invalidate pending recognition even when Alt+Tab returns before OCR finishes.
                hwnd = _user32.GetForegroundWindow()
                if hwnd != last_hwnd:
                    self._panel_probe.focus_changed()
                    last_hwnd = hwnd
                now = time.monotonic()
                if not self._sale_requests.empty():
                    pid, pressed_at, source = self._sale_requests.get_nowait()
                    timing = self._start_timing(source, pressed_at)
                    if now - pressed_at < .2:
                        self._request_appraisal(pid, now, source, timing)
                    else:
                        self._timing_event(timing, "cancelled")
                # PoE also writes an item for Ctrl+E. A clipboard change alone is not a request.
                ctrl = bool(_user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                c = ctrl and bool(_user32.GetAsyncKeyState(VK_C) & 0x8000)
                alt = c and bool(_user32.GetAsyncKeyState(0x12) & 0x8000)
                other = ctrl and any(_user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_E, 0x10, 0x5B, 0x5C))
                self._poll_item_copy(_get_clipboard_seq(), alt and not other, now,
                                     compare=c and not alt and not other, cancel=other)
                if now < next_focus:
                    self._stop_event.wait(0.015)
                    continue
                next_focus = now + 0.25
                tick += 1
                if self.exit_signal and game_watcher.kernel.WaitForSingleObject(self.exit_signal, 0) == 0:
                    self.close_overlay()
                    return

                # 2. Optional auto-hide when Path of Exile 2 is not focused
                if self._auto_hide_outside_poe2 and self._visible and self.window is not None:
                    is_poe_or_self = _foreground_is_game_or_overlay()
                    with self._geom_lock:
                        if is_poe_or_self and self._hidden_by_focus and self._visible:
                            self._hidden_by_focus = False
                            self._apply_win32_styles(ensure_visible=True)
                        elif not is_poe_or_self and not self._hidden_by_focus:
                            self._hidden_by_focus = True
                            self._hide_window()

                # 3. Periodically re-assert HWND_TOPMOST (every ~2s) so borderless PoE 2 focus doesn't cover HUD
                if tick % 8 == 0 and self._visible and not self._hidden_by_focus:
                    # Also catch drags that end without a mode change, so a restart reopens in the same spot
                    self._remember_user_position()
                    hwnd = self._ensure_hwnd()
                    if hwnd:
                        _user32.SetWindowPos(
                            hwnd,
                            HWND_TOPMOST,
                            0,
                            0,
                            0,
                            0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                        )
            except Exception as exc:
                logger.debug("Background poll error: %s", exc)

            self._stop_event.wait(0.015)


class OverlayBridge:
    """JS-accessible API injected into the WebView2 page via `window.pywebview.api`."""

    def __init__(self, controller: OverlayController) -> None:
        self._c = controller

    def set_mode(self, mode: str) -> dict[str, Any]:
        return self._c.set_mode(mode)

    def set_opacity(self, opacity: float) -> dict[str, Any]:
        return self._c.set_opacity(opacity)

    def set_click_through(self, enabled: bool) -> dict[str, Any]:
        return self._c.set_click_through(enabled)

    def set_auto_compare(self, enabled: bool) -> dict[str, Any]:
        return self._c.set_auto_compare(enabled)

    def set_show_mini_hud(self, enabled: bool) -> dict[str, Any]:
        return self._c.set_show_mini_hud(enabled)

    def set_auto_hide(self, enabled: bool) -> dict[str, Any]:
        return self._c.set_auto_hide(enabled)

    def compare_clipboard_now(self) -> dict[str, Any]:
        return self._c.compare_clipboard_now(source="hotkey")

    def open_full_workspace(self) -> dict[str, Any]:
        return self._c.open_full_workspace()

    def open_support_url(self) -> dict[str, Any]:
        return self._c.open_support_url()

    def get_hotkey(self) -> dict[str, Any]:
        return self._c.get_hotkey()

    def get_game_panel(self) -> str:
        """Only a stable local trial classification, never pixels or OCR output."""
        return self._c._panel_probe.status()

    def set_hotkey(self, vk: int, mods: int, label: str) -> dict[str, Any]:
        return self._c.set_hotkey(vk, mods, label)

    def reset_hotkey(self) -> dict[str, Any]:
        return self._c.reset_hotkey()

    def pause_hotkey(self, paused: bool) -> dict[str, Any]:
        return self._c.pause_hotkey(paused)

    def hide_overlay(self) -> dict[str, Any]:
        return self._c.hide_overlay()

    def close_overlay(self) -> dict[str, Any]:
        return self._c.close_overlay()


def main() -> None:
    parser = argparse.ArgumentParser(description="Path of Assistant — PoE 2 In-Game Overlay")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--mode", choices=tuple(MODE_GEOMETRY.keys()), default="mini")
    parser.add_argument("--game-session", action="store_true", help="Started by the PoE 2 login helper")
    parser.add_argument("--debug", action="store_true", help="Enable WebView2 developer tools")
    args = parser.parse_args()
    _configure_logging()

    try:
        import webview  # type: ignore
    except ImportError:
        logger.error("pywebview is not installed. Run: pip install pywebview")
        sys.exit(1)

    # The kernel releases this guard on process exit, including a failed startup.
    guard = game_watcher.claim(game_watcher.OVERLAY) if IS_WINDOWS else None
    if IS_WINDOWS and not guard:
        return
    port = _resolve_server_port(args.port)
    server_proc = _ensure_backend_running(port, game_session=args.game_session)
    controller = OverlayController(port=port)
    controller.exit_signal = guard
    bridge = OverlayBridge(controller)

    x, y, w, h = controller._anchor_geometry(args.mode)
    overlay_url = f"http://127.0.0.1:{port}/overlay?native=1"

    window = webview.create_window(
        title=OVERLAY_TITLE,
        url=overlay_url,
        js_api=bridge,
        x=x,
        y=y,
        width=w,
        height=h,
        min_size=(220, 34),
        hidden=args.mode == "mini",
        frameless=True,
        on_top=True,
        easy_drag=False,
        background_color="#090607",
    )
    controller.attach_window(window)

    def _on_started() -> None:
        controller._mode = args.mode
        controller._visible = args.mode != "mini"
        controller.start_background_services()

    try:
        gui_backend = "edgechromium" if IS_WINDOWS else None
        webview.start(_on_started, gui=gui_backend, debug=args.debug)
    finally:
        controller.stop()
        # The login helper owns game sessions even if X closed the overlay early.
        if not args.game_session and server_proc is not None and server_proc.poll() is None:
            if IS_WINDOWS:
                game_watcher.event_exists(game_watcher.OVERLAY_SERVER, signal=True)
            else:
                server_proc.terminate()


if __name__ == "__main__":
    main()
