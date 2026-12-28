"""Opt-in Windows login helper. No web server or WebView is loaded while idle."""
from __future__ import annotations

import ctypes as c
import hashlib
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Path of Assistant - PoE 2"
COMMAND = f'"{PYTHONW}" -I "{ROOT / "game_watcher.py"}"'
# Named objects are local to the Windows session and this installation.
_PREFIX = "Local\\PathOfAssistant-" + hashlib.sha256(str(ROOT).casefold().encode()).hexdigest()[:20]
OVERLAY = _PREFIX + "-Overlay"
GAME_SERVER = _PREFIX + "-GameServer"
OVERLAY_SERVER = _PREFIX + "-OverlayServer"
WATCHER = _PREFIX + "-GameWatcher"
WINDOWS = sys.platform == "win32"

if WINDOWS:
    import winreg
    from ctypes import wintypes as w

    kernel = c.WinDLL("kernel32", use_last_error=True)
    user = c.WinDLL("user32", use_last_error=True)

    def _bind(fn, result, *args):
        fn.restype = result
        fn.argtypes = args

    _bind(kernel.CreateEventW, w.HANDLE, c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
    _bind(kernel.OpenEventW, w.HANDLE, w.DWORD, w.BOOL, w.LPCWSTR)
    _bind(kernel.SetEvent, w.BOOL, w.HANDLE)
    _bind(kernel.CloseHandle, w.BOOL, w.HANDLE)
    _bind(kernel.WaitForSingleObject, w.DWORD, w.HANDLE, w.DWORD)
    _bind(kernel.OpenProcess, w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    _bind(kernel.QueryFullProcessImageNameW, w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
    _bind(user.FindWindowW, w.HWND, w.LPCWSTR, w.LPCWSTR)
    _bind(user.GetWindowThreadProcessId, w.DWORD, w.HWND, c.POINTER(w.DWORD))
    _tcp_table = c.WinDLL("iphlpapi").GetExtendedTcpTable
    _bind(_tcp_table, w.DWORD, c.c_void_p, c.POINTER(w.DWORD), w.BOOL, w.ULONG, w.ULONG, w.ULONG)


def _entry() -> str | None:
    if not WINDOWS:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0]
    except FileNotFoundError:
        return None


def startup_state() -> dict:
    try:
        current = _entry()
    except OSError:
        return {"available": False, "enabled": False}
    return {"available": WINDOWS and PYTHONW.is_file() and current in (None, COMMAND),
            "enabled": current == COMMAND}


def set_enabled(enabled: bool) -> dict:
    if not WINDOWS:
        raise OSError("Windows only")
    guard = claim(r"Local\PathOfAssistant-StartupSettings")
    if not guard:
        raise OSError("Another installation is changing startup settings")
    try:
        return _change_entry(enabled)
    finally:
        kernel.CloseHandle(guard)


def _change_entry(enabled: bool) -> dict:
    """Only modify this installation's own entry. The UI supplies a boolean, never a command."""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        current = _entry()
        if current not in (None, COMMAND):
            raise OSError("Another installation owns the startup entry")
        if enabled:
            if not PYTHONW.is_file() or len(COMMAND) > 259:
                raise OSError("Invalid startup path")
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, COMMAND)
            try:
                subprocess.Popen([str(PYTHONW), "-I", str(ROOT / "game_watcher.py")], cwd=ROOT)
            except OSError:
                if current is None and _entry() == COMMAND:
                    winreg.DeleteValue(key, RUN_NAME)
                raise
        elif current == COMMAND:
            winreg.DeleteValue(key, RUN_NAME)
    return startup_state()


def claim(name: str):
    """Single instance guard, also used to request a graceful overlay shutdown."""
    c.set_last_error(0)
    handle = kernel.CreateEventW(None, True, False, name)
    if not handle:
        raise c.WinError(c.get_last_error())
    if c.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle(handle)
        return None
    return handle


def event_exists(name: str, *, signal: bool = False) -> bool:
    handle = kernel.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
    if not handle:
        return False
    try:
        return bool(kernel.SetEvent(handle)) if signal else True
    finally:
        kernel.CloseHandle(handle)


def register_server():
    return claim(f"{_PREFIX}-server-{os.getpid()}") if WINDOWS else None


def server_ports() -> set[int]:
    """Only trust IPv4 loopback listeners owned by a backend from this installation."""
    size = w.DWORD()
    # TCP_TABLE_OWNER_PID_LISTENER rows contain six DWORDs after the count.
    for _ in range(3):
        buf = c.create_string_buffer(size.value) if size.value else None
        result = _tcp_table(buf, c.byref(size), False, socket.AF_INET, 3, 0)
        if result == 122:  # ERROR_INSUFFICIENT_BUFFER (table can grow between calls)
            continue
        if result or not buf:
            break
        ports = set()
        for i in range(struct.unpack_from("<I", buf)[0]):
            _, address, port, _, _, pid = struct.unpack_from("<6I", buf, 4 + 24 * i)
            if address == 0x0100007f and event_exists(f"{_PREFIX}-server-{pid}"):
                ports.add(socket.ntohs(port & 0xffff))
        return ports
    return set()


def _find_game():
    """Confirm both the PoE 2 window title and its executable, then track the process itself."""
    hwnd = user.FindWindowW(None, "Path of Exile 2")
    if not hwnd:
        return None
    pid = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION. No game memory access.
    handle = kernel.OpenProcess(0x100000 | 0x1000, False, pid.value)
    if not handle:
        return None
    buf = c.create_unicode_buffer(32768)
    size = w.DWORD(len(buf))
    if kernel.QueryFullProcessImageNameW(handle, 0, buf, c.byref(size)):
        exe = Path(buf.value).name.casefold()
        if exe.startswith("pathofexile") and exe.endswith(".exe"):
            return handle
    kernel.CloseHandle(handle)
    return None


def _launch():
    subprocess.Popen([str(PYTHONW), str(ROOT / "overlay_app.py"), "--game-session"], cwd=ROOT)


def watch():
    # Keep one process handle across Alt+Tab, minimising and display-mode changes.
    game = None
    in_session = False
    missing_since = None
    try:
        while _entry() == COMMAND:
            if game and kernel.WaitForSingleObject(game, 0) != 258:  # WAIT_TIMEOUT = alive
                kernel.CloseHandle(game)
                game = None
            if not game:
                game = _find_game()
            if game:
                missing_since = None
                if not in_session:
                    # Closing the overlay by hand keeps it off until the next game session.
                    if not event_exists(OVERLAY):
                        try:
                            _launch()
                        except OSError:
                            time.sleep(5)
                            continue
                    in_session = True
            elif in_session:
                if missing_since is None:
                    missing_since = time.monotonic()
                elif time.monotonic() - missing_since >= 4:
                    event_exists(OVERLAY, signal=True)
                    # The user may already have dismissed the overlay with X.
                    event_exists(GAME_SERVER, signal=True)
                    in_session = False
            time.sleep(2)
    finally:
        if game:
            kernel.CloseHandle(game)


if __name__ == "__main__" and WINDOWS:
    if sys.argv[1:] == ["--disable"]:
        if _entry() == COMMAND:
            set_enabled(False)
    elif not sys.argv[1:]:
        guard = claim(WATCHER)
        if guard:
            try:
                watch()
            finally:
                kernel.CloseHandle(guard)
