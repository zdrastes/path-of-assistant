import ctypes
import hashlib
from unittest.mock import Mock

import pytest

import overlay_app as oa
from app import filter_notice as fn


def test_only_new_valid_content_triggers_notice(tmp_path):
    path = tmp_path / "demo.filter"

    def update(body):
        header = b"# POA-SHA256 " + hashlib.sha256(body).hexdigest().encode()
        tmp = tmp_path / "temp"
        tmp.write_bytes(header + b"\n" + body)
        tmp.replace(path)

    watcher = fn.FilterWatcher(path)
    assert not watcher.changed()
    update(b"Show")
    assert watcher.changed() and not watcher.changed()
    watcher = fn.FilterWatcher(path)
    assert not watcher.changed()
    update(b"Show")
    assert not watcher.changed()
    path.write_bytes(b"manual")
    assert not watcher.changed()
    update(b"Hide")
    assert watcher.changed() and not watcher.changed()


def test_background_refresh_waits_for_focus_then_dismisses_on_manual_reload(monkeypatch, tmp_path):
    import queue
    from app import app_settings

    monkeypatch.setattr(fn.loot, "game_folder", lambda: tmp_path)
    monkeypatch.setattr(app_settings, "ui_language", lambda: "ru")
    window = Mock(hwnd=None)
    monkeypatch.setattr(fn, "NoticeWindow", lambda: window)
    stop, events = Mock(), Mock()
    stop.is_set.side_effect = [False,False,False,False,True]
    now = iter([1,4,5,6])
    monkeypatch.setattr(fn, "time", Mock(monotonic=lambda: next(now)))
    focus = Mock(side_effect=[False,True,True])

    def receive(timeout):
        if events.get.call_count == 2:
            body = b"Show"
            payload = b"# POA-SHA256 " + hashlib.sha256(body).hexdigest().encode() + b"\n" + body
            (tmp_path / fn.loot.FILTER_NAME).write_bytes(payload)
        if events.get.call_count == 4:
            return "sent"
        raise queue.Empty

    events.get.side_effect = receive
    fn.watch(stop, events, focus)
    assert [call.args[0] for call in window.show.call_args_list] == [
        fn.message("updated",True), fn.message("sent",True)]
    events.put.assert_not_called()


def test_selection_and_chat_binding_are_read_only(tmp_path, monkeypatch):
    monkeypatch.setattr(fn.loot, "game_folder", lambda: tmp_path)
    config = tmp_path / "poe2_production_Config.ini"
    assert fn.preferences() == (False, False)
    config.write_text("item_filter=other\nchat=13\nchat=70")
    assert fn.preferences() == (True, True)
    config.write_text("item_filter=Path of Assistant - Adaptive.filter\nchat=13")
    assert fn.preferences() == (False, False)
    assert "Adaptive" in fn.message("updated",True,True)[1]
    assert "Alt+F" in fn.message("updated",True)[1]


def test_shortcut_requires_game_and_is_reserved():
    assert oa._filter_game_pid("Path of Exile 2","PathOfExileSteam.exe",42) == 42
    for title, exe in [("Path of Exile 2",""), ("Path of Exile 2","PathOfExileHelper.exe"),
                       ("Path of Exile","PathOfExile.exe"), ("Path of Exile 2","chrome.exe")]:
        assert not oa._filter_game_pid(title, exe, 42)
    with pytest.raises(ValueError,match="Alt\\+F"):
        oa._validate_hotkey(oa.VK_F, oa.MOD_ALT, "Alt+F")


def test_wait_for_release_once_or_cancel_on_focus_loss_timeout_pause(monkeypatch):
    controller = oa.OverlayController(8765)
    keys = Mock()
    monkeypatch.setattr(oa, "_user32", keys, raising=False)
    monkeypatch.setattr(oa, "_filter_foreground", lambda: 42)
    send = Mock(return_value=True)
    monkeypatch.setattr(oa, "_send_filter_reload", send)
    keys.GetAsyncKeyState.side_effect = lambda key: 0x8000 if key == 0x12 else 0
    controller._reload_pending = (42, 4)
    controller._poll_filter_hotkey(4.1)
    send.assert_not_called()
    keys.GetAsyncKeyState.side_effect = lambda key: 0
    controller._poll_filter_hotkey(4.2)
    controller._poll_filter_hotkey(4.3)
    send.assert_called_once_with(42)
    assert controller._filter_events.get_nowait() == "sent"
    for pid, when, paused in [(43,4,False),(42,2,False),(42,4,True)]:
        controller._reload_pending = (pid, when)
        controller._hotkey_paused = paused
        controller._poll_filter_hotkey(4.5)
        assert not controller._reload_pending
    assert send.call_count == 1


@pytest.mark.skipif(not oa.IS_WINDOWS, reason="Native Windows keyboard layout")
def test_one_manual_hotkey_sends_only_literal_command_without_clipboard(monkeypatch):
    game = ("Path of Exile 2","PathOfExileSteam.exe",42)
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: game)
    monkeypatch.setattr(fn, "preferences", lambda: (False,False))
    native = Mock()
    native.GetAsyncKeyState.return_value = 0
    native.GetClipboardSequenceNumber.return_value = 0
    monkeypatch.setattr(oa, "_user32", native)
    controller = oa.OverlayController(8765)
    native.RegisterHotKey.return_value = True
    events = []

    def next_message(msg, *args):
        if native.PeekMessageW.call_count == 1:
            msg._obj.wParam = oa.HOTKEY_FILTER
            return True
        controller.stop()
        return False

    def send(count, batch, size):
        assert not events
        events.extend((x.data.key.vk,x.data.key.scan,x.data.key.flags) for x in batch)
        return count

    native.PeekMessageW.side_effect = next_message
    native.SendInput.side_effect = send
    controller._hotkey_loop()
    native.RegisterHotKey.assert_any_call(None, oa.HOTKEY_FILTER, oa.MOD_NOREPEAT | oa.MOD_ALT, oa.VK_F)
    native.UnregisterHotKey.assert_any_call(None, oa.HOTKEY_FILTER)
    assert events[:2] == events[-2:] == [(13,0,0),(13,0,2)]
    assert events[6:-2] == [(0,ord(ch),flag) for ch in "/reloaditemfilter" for flag in (4,6)]
    assert native.SendInput.call_count == 1
    native.OpenClipboard.assert_not_called()
    assert controller._filter_events.get_nowait() == "sent"
    monkeypatch.setattr(fn, "preferences", lambda: (False,True))
    assert not oa._send_filter_reload(42)
    monkeypatch.setattr(fn, "preferences", lambda: (False,False))
    monkeypatch.setattr(oa, "_filter_foreground", Mock(side_effect=[42,99]))
    assert not oa._send_filter_reload(42)
    assert native.SendInput.call_count == 1


@pytest.mark.skipif(not oa.IS_WINDOWS, reason="Native Windows drawing")
def test_native_notice_bitmap_without_showing_or_activating(monkeypatch):
    window = fn.NoticeWindow()
    u = window.user
    u.GetDesktopWindow.restype = window.w.HWND
    monkeypatch.setattr(u, "GetForegroundWindow", u.GetDesktopWindow)
    monkeypatch.setattr(u, "SetWindowPos", Mock(return_value=True))
    try:
        window.show(fn.message("updated", True))
        assert window.hwnd and window.bitmap
        bitmap = u.SendMessageW(window.hwnd, 0x0173, 0, 0)
        assert ctypes.c_void_p(bitmap).value == window.bitmap
        assert u.SetWindowPos.call_args.args[-1] & oa.SWP_NOACTIVATE
        window.pump()
    finally:
        window.close()
