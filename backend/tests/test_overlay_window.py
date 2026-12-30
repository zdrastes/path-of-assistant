from __future__ import annotations

from pathlib import Path

import pytest

import overlay_app as oa

WORK = (0, 0, 1920, 1040)


def test_background_services_never_start_a_screen_reader(monkeypatch):
    from unittest.mock import Mock
    controller = Mock()
    created=[]
    monkeypatch.setattr(oa,"IS_WINDOWS",True)
    monkeypatch.setenv("POA_PANEL_PROBE","1")
    monkeypatch.setattr(oa.threading,"Thread",lambda **kwargs: created.append(kwargs) or Mock())
    oa.OverlayController.start_background_services(controller)
    assert [t["target"] for t in created]==[
        controller._init_styles_delayed, oa.filter_notice.watch, controller._hotkey_loop,
        controller._clipboard_and_focus_loop, controller._clipboard_compare_loop, controller._timing_loop,
    ]


def test_idle_overlay_is_hidden_until_invoked(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setattr(oa, "IS_WINDOWS", False)
    controller = oa.OverlayController(8765)
    window = Mock()
    controller.attach_window(window)
    assert not controller._visible
    controller.set_mode("drawer")
    window.show.assert_called_once()
    controller.set_mode("mini")
    window.hide.assert_called_once()
    assert not controller._visible
    controller.set_auto_hide(False)
    controller.set_click_through(True)
    assert not controller._visible and not controller._click_through
    controller.set_mode("compare")
    assert controller._visible and window.show.call_count == 2
    controller.set_mode("mini")
    assert not controller._visible
    controller.set_show_mini_hud(True)
    assert controller._visible
    controller.set_mode("drawer")
    controller.set_show_mini_hud(False)
    assert controller._visible and controller._mode == "drawer"
    controller.set_mode("mini")
    assert not controller._visible


@pytest.mark.parametrize("mini", [True, False])
def test_header_close_keeps_hotkeys_and_can_reopen(monkeypatch, mini):
    from unittest.mock import Mock
    monkeypatch.setattr(oa, "IS_WINDOWS", False)
    controller = oa.OverlayController(8765)
    window = Mock()
    controller.attach_window(window)
    controller.set_show_mini_hud(mini)
    bridge = oa.OverlayBridge(controller)
    for mode in ("drawer", "compare", "mini"):
        controller.set_mode(mode)
        assert bridge.hide_overlay() == {"visible": False}
        assert bridge.hide_overlay() == {"visible": False}
        assert not controller._stop_event.is_set() and not controller._hotkey_paused
        assert controller._mode == "mini" and controller._show_mini_hud == mini
        controller.set_mode("compare")
        assert controller._visible
    window.destroy.assert_not_called()


def test_hidden_start_resumes_the_managed_browser_without_activating_it(monkeypatch):
    """A visible HWND and a populated DOM can still leave the WebView2 surface invisible."""
    from types import SimpleNamespace
    from unittest.mock import Mock

    controller = oa.OverlayController(8765)
    win = Mock()
    win.GetWindowLongW.return_value = oa.WS_EX_TOOLWINDOW
    monkeypatch.setattr(oa, "IS_WINDOWS", True)
    monkeypatch.setattr(oa, "_user32", win, raising=False)
    monkeypatch.setattr(controller, "_ensure_hwnd", lambda: 12)
    monkeypatch.setattr(controller, "_remember_user_position", lambda: None)
    monkeypatch.setattr(controller, "_anchor_geometry", lambda *a, **kw: (0, 0, 430, 460))
    controller._anchor = None
    form = SimpleNamespace(Visible=False, InvokeRequired=False)

    def show():
        assert win.SetWindowLongW.call_args.args[-1] & oa.WS_EX_NOACTIVATE
        form.Visible = True

    form.Show = show
    form.Hide = lambda: setattr(form, "Visible", False)
    controller.attach_window(SimpleNamespace(native=form))
    for mode in ("compare", "drawer"):
        controller.set_mode(mode, activate=False)
        assert form.Visible and win.SetWindowLongW.call_args.args[-1] == oa.WS_EX_TOOLWINDOW
        controller._hidden_by_focus = True
        controller._hide_window()
        assert not form.Visible
        controller._hidden_by_focus = False
        controller._apply_win32_styles(ensure_visible=True)
        assert form.Visible
        controller.set_mode("mini")
        assert not form.Visible
    win.SetForegroundWindow.assert_not_called()


def test_on_demand_compare_and_appraisal_respect_dismissal(monkeypatch):
    monkeypatch.setattr(oa, "IS_WINDOWS", False)
    for source in ("appraise", "clipboard"):
        for dismiss in (False, True):
            controller = oa.OverlayController(8765)
            controller._clip_compare_queue.put(("item", source))

            def respond(url, data, timeout):
                assert data["source"] == source
                if dismiss:
                    controller.set_mode("mini")
                controller.stop()
                return {"ok": True}

            monkeypatch.setattr(oa, "_http_post_json", respond)
            controller._clipboard_compare_loop()
            assert controller._visible is not dismiss
            assert controller._mode == ("mini" if dismiss else "compare")


def test_esc_is_only_reserved_for_an_open_overlay_in_game(monkeypatch):
    import pytest
    if not oa.IS_WINDOWS:
        pytest.skip("Windows message loop")
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 10)
    calls = []
    active = ("Game", "PathOfExileSteam.exe", 42)
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: active)

    class Win:
        def RegisterHotKey(self, hwnd, shortcut, mods, key):
            if shortcut == oa.HOTKEY_DISMISS:
                assert key == oa.VK_ESCAPE
                calls.append("register")
            return True

        def UnregisterHotKey(self, hwnd, shortcut):
            if shortcut == oa.HOTKEY_DISMISS:
                calls.append("release")

        def PeekMessageW(self, msg, *args):
            msg._obj.wParam = oa.HOTKEY_DISMISS
            controller.stop()
            return True

    monkeypatch.setattr(oa, "_user32", Win())
    for mode, game in (("mini", True), ("compare", False), ("drawer", True), ("compare", True)):
        active = ("Game", "PathOfExileSteam.exe", 42) if game else ("Browser", "chrome.exe", 10)
        calls.clear()
        controller = oa.OverlayController(8765)
        controller.set_mode(mode)
        monkeypatch.setattr(controller, "_dispatch_ui_command", calls.append)
        controller._hotkey_loop()
        if game and mode != "mini":
            assert calls == ["register", "release", "collapse"]
            assert not controller._visible and controller._mode == "mini"
        else:
            assert calls == []
            assert controller._mode == mode


def test_anchor_on_left_half_keeps_left_edge():
    # Mini HUD (340x38) dragged to the top-left: the drawer must grow out from the same left edge.
    anchor = oa._anchor_from_rect((40, 120, 380, 158), WORK)
    assert anchor == (40, 120, "left")
    assert oa._origin_from_anchor(anchor, (450, 660)) == (40, 120)


def test_anchor_on_right_half_keeps_right_edge():
    # Mini HUD at the top-right: the wider drawer opens leftwards so it stays under the mini, not off-screen.
    anchor = oa._anchor_from_rect((1560, 10, 1900, 48), WORK)
    assert anchor == (1900, 10, "right")
    assert oa._origin_from_anchor(anchor, (450, 660)) == (1450, 10)
    assert oa._origin_from_anchor(anchor, (340, 38)) == (1560, 10)


def test_resolve_position_uses_default_without_saved_point():
    assert oa._resolve_position(None, (450, 660), WORK, (1458, 12)) == (1458, 12)


def test_resolve_position_clamps_inside_monitor_work_area():
    assert oa._resolve_position((1800, 900), (450, 660), WORK, (1458, 12)) == (1470, 380)
    # Second monitor on the left (negative coordinates) is honoured.
    assert oa._resolve_position((-1500, 50), (450, 660), (-1920, 0, 0, 1040), (1458, 12)) == (-1500, 50)


def test_resolve_position_falls_back_when_monitor_is_gone():
    assert oa._resolve_position((-1500, 50), (450, 660), None, (1458, 12)) == (1458, 12)


def test_anchor_round_trip(tmp_path: Path):
    path = tmp_path / "overlay_positions.json"
    assert oa._load_anchor(path) is None
    oa._save_anchor(path, (40, 120, "left"))
    assert oa._load_anchor(path) == (40, 120, "left")
    # Old per-mode format or garbage is ignored instead of crashing.
    path.write_text('{"mini": [1, 2], "panel": [3, 4]}', encoding="utf-8")
    assert oa._load_anchor(path) is None
    path.write_text("not json", encoding="utf-8")
    assert oa._load_anchor(path) is None


def test_alt_q_only_uses_fresh_item_and_preserves_craft_action(monkeypatch):
    import pytest
    with pytest.raises(ValueError):
        oa._validate_hotkey(oa.VK_Q, oa.MOD_ALT, "Alt+Q")
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: ("Game", "PathOfExileSteam.exe", 42))
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 10)
    monkeypatch.setattr(oa, "_send_item_copy", lambda pid: True)
    raw = "Item Class: Rings\nRarity: Rare\nName\nRuby Ring\n--------\n+78 to maximum Life"
    monkeypatch.setattr(oa, "_read_clipboard_text", lambda: raw)
    controller = oa.OverlayController(8765)
    controller.set_auto_compare(False)
    sent = []
    monkeypatch.setattr(controller, "set_mode", lambda mode, activate: sent.append((mode, activate)))
    monkeypatch.setattr(controller, "_deliver_item", lambda action, body: sent.append((action, body)))
    controller._request_appraisal(42, 1, "profit")
    controller._poll_item_copy(10, True, 1.05)
    assert not sent
    controller._poll_item_copy(11, False, 1.1)
    assert sent == [("drawer", False), ("craft_for_sale", {"item": raw})]
    assert controller._clip_compare_queue.empty()


def test_alt_e_triggers_a_single_fresh_copy_only_in_poe(monkeypatch):
    import pytest
    with pytest.raises(ValueError):
        oa._validate_hotkey(0x45, oa.MOD_ALT, "Alt+E")
    active = ("Path of Exile 2", "PathOfExileSteam.exe", 42)
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: active)
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 10)
    controller = oa.OverlayController(8765)
    controller.set_auto_compare(False)
    sent, reads = [], []
    monkeypatch.setattr(oa, "_send_item_copy", lambda pid: sent.append(pid) or True)
    text = "Item Class: Rings\nRarity: Rare\nName\nRuby Ring\n--------\n{ Prefix }\n+78(70-84) to maximum Life"
    monkeypatch.setattr(oa, "_read_clipboard_text", lambda: reads.append(True) or text)
    controller._request_appraisal(42, 1.0)
    controller._poll_item_copy(10, False, 1.05)
    assert not reads and sent == [42]
    controller._poll_item_copy(11, False, 1.10)
    controller._poll_item_copy(12, False, 1.12)
    copied, source = controller._clip_compare_queue.get_nowait()
    assert source == "appraise" and "+78 to maximum Life" in copied and "Prefix" not in copied
    assert len(reads) == 1 and controller._clip_compare_queue.empty()
    controller.pause_hotkey(True)
    controller._request_appraisal(42, 2.0)
    controller.pause_hotkey(False)
    controller._request_appraisal(99, 2.1)
    active = ("Path of Exile 2", "chrome.exe", 42)
    controller._request_appraisal(42, 2.2)
    active = ("Path of Exile 2", "", 42)
    controller._request_appraisal(42, 2.3)
    assert sent == [42]


def test_alt_e_failed_copy_and_focus_switch_do_not_submit_the_previous_item(monkeypatch):
    active = ("Path of Exile 2", "PathOfExile.exe", 42)
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: active)
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 1)
    controller = oa.OverlayController(8765)
    controller.set_auto_compare(False)
    monkeypatch.setattr(oa, "_read_clipboard_text", lambda: (_ for _ in ()).throw(AssertionError("stale copy")))
    monkeypatch.setattr(oa, "_send_item_copy", lambda pid: False)
    controller._request_appraisal(42, 1)
    controller._poll_item_copy(2, False, 1.1)
    monkeypatch.setattr(oa, "_send_item_copy", lambda pid: True)
    controller._request_appraisal(42, 2)
    controller._poll_item_copy(3, False, 2.7)
    controller._request_appraisal(42, 3)
    active = ("Path of Exile 2", "PathOfExile.exe", 47)
    controller._poll_item_copy(4, False, 3.1)
    assert controller._clip_compare_queue.empty()


def test_native_alt_e_registers_without_repeat_and_releases_on_exit(monkeypatch):
    import pytest
    if not oa.IS_WINDOWS:
        pytest.skip("Windows message loop")
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 10)
    controller = oa.OverlayController(8765)
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: ("Game", "PathOfExileSteam.exe", 42))
    registrations, released, sent = [], [], []

    class Win:
        def RegisterHotKey(self, hwnd, shortcut, mods, key):
            registrations.append((shortcut, mods, key))
            return True

        def UnregisterHotKey(self, hwnd, shortcut):
            released.append(shortcut)

        def PeekMessageW(self, msg, *args):
            msg._obj.wParam = oa.HOTKEY_APPRAISE
            controller.stop()
            return True

        def GetAsyncKeyState(self, key):
            return 0

        def SendInput(self, count, batch, size):
            assert size == (40 if oa.ctypes.sizeof(oa.ctypes.c_void_p) == 8 else 28)
            sent.append([(e.type, e.data.key.vk, e.data.key.flags) for e in batch])
            return count

    monkeypatch.setattr(oa, "_user32", Win())
    controller._hotkey_loop()
    assert (oa.HOTKEY_APPRAISE, oa.MOD_NOREPEAT | oa.MOD_ALT, oa.VK_E) in registrations
    assert oa.HOTKEY_APPRAISE in released
    assert (oa.HOTKEY_PROFIT, oa.MOD_NOREPEAT | oa.MOD_ALT, oa.VK_Q) in registrations
    assert oa.HOTKEY_PROFIT in released
    assert controller._sale_requests.get_nowait()[0] == 42 and controller._sale_requests.empty()
    assert not oa._send_item_copy(77)  # process changed after the message arrived
    assert oa._send_item_copy(42)
    assert sent == [[(1, 0x11, 0), (1, 0x43, 0), (1, 0x43, 2), (1, 0x11, 2)]]


def test_only_ctrl_c_opens_automatic_comparison(monkeypatch):
    game = ("Path of Exile 2", "PathOfExile.exe", 42)
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: game)
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 10)
    text = "Item Class: Rings\nRarity: Rare\nName\nRuby Ring\n--------\n+78 to maximum Life"
    reads = []
    monkeypatch.setattr(oa, "_read_clipboard_text", lambda: reads.append(True) or text)
    c = oa.OverlayController(8765)
    c._poll_item_copy(11, False, 1, cancel=True)  # Ctrl+E
    c._poll_item_copy(12, False, 1.1)  # unrelated write
    c._poll_item_copy(12, False, 1.2, compare=True)
    c._poll_item_copy(13, False, 1.3, cancel=True)  # E cancels a stale C
    assert not reads
    c._poll_item_copy(13, False, 2, compare=True)
    c._poll_item_copy(14, False, 2.05)  # Ctrl+C released before the write
    assert c._clip_compare_queue.get_nowait() == (text, "clipboard")
    c._poll_item_copy(15, False, 2.1)
    assert len(reads) == 1


def test_sale_shortcut_needs_a_fresh_in_game_copy_even_with_auto_compare_off(monkeypatch):
    game = ("Path of Exile 2", "PathOfExileSteam.exe", 42)
    active = game
    text = "Item Class: Rings\nRarity: Rare\nName\nRuby Ring\n--------\n{ Prefix }\n+78(70-84) to maximum Life"
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: active)
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 10)
    controller = oa.OverlayController(8765)
    controller.set_auto_compare(False)
    reads = []
    monkeypatch.setattr(oa, "_read_clipboard_text", lambda: reads.append(True) or text)
    controller._poll_item_copy(10, True, 1.0)
    assert not reads
    controller._poll_item_copy(11, False, 1.1)  # keys already released when the copy arrives
    copied, source = controller._clip_compare_queue.get_nowait()
    assert source == "appraise" and "+78 to maximum Life" in copied and "Prefix" not in copied
    controller._poll_item_copy(12, False, 1.2)
    active = ("Path of Exile 2 Wiki", "chrome.exe", 43)
    controller._poll_item_copy(13, True, 2.0)
    active = game
    controller._poll_item_copy(13, False, 2.1)
    controller._poll_item_copy(14, False, 2.2)
    assert len(reads) == 1 and controller._clip_compare_queue.empty()


def test_sale_shortcut_never_swallowed_or_inferred_from_plain_ctrl_c(monkeypatch):
    import pytest

    with pytest.raises(ValueError):
        oa._validate_hotkey(oa.VK_C, oa.MOD_CONTROL | oa.MOD_ALT, "Ctrl+Alt+C")
    monkeypatch.setattr(oa, "_foreground_window_info", lambda: ("Path of Exile 2", "PathOfExile.exe", 42))
    monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 1)
    controller = oa.OverlayController(8765)
    text = "Item Class: Rings\nRarity: Rare\nName\nRuby Ring\n--------\n+78 to maximum Life"
    monkeypatch.setattr(oa, "_read_clipboard_text", lambda: text)
    controller._poll_item_copy(1, True, 1.0)
    controller._poll_item_copy(2, False, 2.0)  # missed copy must expire
    assert controller._clip_compare_queue.empty()
    controller._poll_item_copy(3, True, 2.1)  # explicitly appraise the very same item
    controller._poll_item_copy(4, True, 2.2)  # duplicate write for same key press
    assert controller._clip_compare_queue.get_nowait() == (text, "appraise")
    assert controller._clip_compare_queue.empty()


def test_hotkey_only_active_in_game_or_overlay():
    own = 4242
    # The game, by program name (title-independent)
    assert oa._hotkey_allowed("Path of Exile 2", "PathOfExileSteam.exe", 10, own)
    assert oa._hotkey_allowed("Path of Exile 2", "PathOfExile_x64.exe", 10, own)
    # This overlay's own window
    assert oa._hotkey_allowed("Path of Assistant Overlay", "pythonw.exe", own, own)
    # A browser tab or video *about* PoE 2 is not the game
    assert not oa._hotkey_allowed("Path of Exile 2 Wiki - Google Chrome", "chrome.exe", 10, own)
    assert not oa._hotkey_allowed("Path of Exile 2 - YouTube", "msedge.exe", 11, own)
    assert not oa._hotkey_allowed("Discord", "Discord.exe", 12, own)
    # Program name unknown: only the game's exact title counts
    assert oa._hotkey_allowed("Path of Exile 2", "", 13, own)
    assert not oa._hotkey_allowed("Path of Exile 2 builds", "", 13, own)
    assert not oa._hotkey_allowed("", "", 0, own)


def test_same_item_copied_again_is_compared_again():
    # Same text inside the debounce window: ignore (PoE can write the clipboard twice).
    assert not oa._is_new_clip("item", 10.5, "item", 10.0)
    # Same item copied again later: compare again so the popup comes back.
    assert oa._is_new_clip("item", 13.0, "item", 10.0)
    assert oa._is_new_clip("other", 10.1, "item", 10.0)


def test_validate_hotkey_accepts_plain_and_modified_keys():
    assert oa._validate_hotkey(0x75, 0, "F6") == (0x75, 0, "F6")
    assert oa._validate_hotkey(0x44, oa.MOD_ALT | oa.MOD_SHIFT, "Alt+Shift+D") == (0x44, 5, "Alt+Shift+D")


def test_validate_hotkey_rejects_unusable_keys():
    for vk, mods in ((0x1B, 0), (0x11, 0), (0x01, 0), (0x43, oa.MOD_CONTROL), (0x75, 0x0008), (0, 0), (300, 0)):
        with pytest.raises(ValueError):
            oa._validate_hotkey(vk, mods, "x")


def test_hotkey_round_trip_and_defaults(tmp_path: Path):
    path = tmp_path / "overlay_settings.json"
    assert oa._load_hotkey(path) == oa.DEFAULT_HOTKEY  # missing file
    oa._save_hotkey(path, (0x75, 0, "F6"))
    assert oa._load_hotkey(path) == (0x75, 0, "F6")
    path.write_text('{"hotkey": {"vk": 27, "mods": 0}}', encoding="utf-8")  # Esc is not allowed
    assert oa._load_hotkey(path) == oa.DEFAULT_HOTKEY
    path.write_text("garbage", encoding="utf-8")
    assert oa._load_hotkey(path) == oa.DEFAULT_HOTKEY


OVERLAY, GAME = 11, 22


class _User32:
    """Just the window calls that can move the focus."""

    def __init__(self, foreground: int, game: int = GAME) -> None:
        self.foreground, self.game, self.shown = foreground, game, []

    def FindWindowW(self, _cls, title):
        return {oa.OVERLAY_TITLE: OVERLAY, oa.GAME_WINDOW_TITLE: self.game}.get(title, 0)

    def FindWindowExW(self, _parent, after, cls, title):
        return 0 if after else self.FindWindowW(cls, title)

    def GetWindowThreadProcessId(self, hwnd, pid):
        pid._obj.value = oa.OWN_PID if hwnd == OVERLAY else oa.OWN_PID + 1

    def IsWindow(self, _hwnd):
        return True

    def GetForegroundWindow(self):
        return self.foreground

    def SetForegroundWindow(self, hwnd):
        self.foreground = hwnd

    def ShowWindow(self, hwnd, how):
        self.shown.append((hwnd, how))

    def SetWindowPos(self, hwnd, _after, _x, _y, _w, _h, flags):
        if not flags & oa.SWP_NOACTIVATE:
            self.foreground = hwnd
        return True


class _Window:
    def show(self):
        raise AssertionError("pywebview's show() activates the window")


@pytest.fixture
def overlay(monkeypatch):
    # The Win32 simulator needs the PID output type even on Linux runners.
    from types import SimpleNamespace
    import ctypes
    monkeypatch.setattr(oa, "wt", SimpleNamespace(DWORD=ctypes.c_uint32))

    def make(foreground: int, game: int = GAME):
        user32 = _User32(foreground, game)
        monkeypatch.setattr(oa, "IS_WINDOWS", True)
        monkeypatch.setattr(oa, "_user32", user32, raising=False)
        monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 0)
        monkeypatch.setattr(oa, "_load_anchor", lambda _path: None)
        monkeypatch.setattr(oa.OverlayController, "_remember_user_position", lambda _self: None)
        monkeypatch.setattr(oa.OverlayController, "_apply_win32_styles", lambda _self, **_kw: None)
        monkeypatch.setattr(oa.OverlayController, "_anchor_geometry", lambda _self, _mode, **_kw: (0, 0, 450, 660))
        controller = oa.OverlayController(port=0)
        controller.attach_window(_Window())
        return controller, user32

    return make


def test_opening_and_closing_the_drawer_leaves_the_game_in_front(overlay):
    controller, user32 = overlay(foreground=GAME)
    for mode in ("drawer", "mini", "compare", "mini"):
        oa.OverlayBridge(controller).set_mode(mode)
        assert user32.foreground == GAME


def test_a_hidden_overlay_comes_back_without_taking_the_focus(overlay):
    controller, user32 = overlay(foreground=GAME)
    controller._hidden_by_focus = True
    controller.set_mode("drawer")
    assert user32.shown == [(OVERLAY, oa.SW_SHOWNOACTIVATE)] and user32.foreground == GAME


def test_closing_a_clicked_overlay_gives_the_focus_back_to_the_game(overlay):
    controller, user32 = overlay(foreground=OVERLAY)
    controller.set_mode("drawer")
    assert user32.foreground == OVERLAY  # still in use: the player may be typing
    controller.set_mode("mini")
    assert user32.foreground == GAME


@pytest.mark.parametrize(("foreground", "game"), [(33, GAME), (OVERLAY, 0)])
def test_closing_the_overlay_moves_no_other_focus(overlay, foreground, game):
    controller, user32 = overlay(foreground, game)
    controller.set_mode("mini")
    assert user32.foreground == foreground
