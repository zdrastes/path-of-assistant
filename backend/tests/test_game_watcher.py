from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import game_watcher as watcher
from game_server import SessionLifetime
from app import main


@pytest.mark.parametrize("overlay_alive", [True, False])
def test_game_server_waits_for_exit_and_respects_workspace_takeover(monkeypatch, overlay_alive):
    wait = Mock(return_value=258)
    monkeypatch.setattr(watcher, "kernel", SimpleNamespace(WaitForSingleObject=wait), raising=False)
    monkeypatch.setattr(watcher, "event_exists", lambda name: overlay_alive)
    clock = Mock(return_value=10)
    monkeypatch.setattr("game_server.time", SimpleNamespace(monotonic=clock))
    state = SimpleNamespace()
    session = SessionLifetime(42, state)
    assert not session.finished()
    wait.assert_called_once_with(42, 0)
    wait.return_value = 0
    assert session.finished() is (not overlay_alive)
    clock.return_value = 14
    assert session.finished()
    state.workspace_opened = True
    assert not session.finished()


def test_only_local_workspace_stream_claims_the_server(monkeypatch):
    import asyncio
    from fastapi import Request
    state = SimpleNamespace()
    monkeypatch.setattr(main.app, "state", state)
    monkeypatch.setattr(main.overlay_hub, "subscribe", Mock())
    scope = dict(type="http", app=main.app, headers=[], client=("127.0.0.1", 55555))
    asyncio.run(main.overlay_events_endpoint(Request(scope)))
    assert not hasattr(state, "workspace_opened")
    remote = Request(dict(scope, client=("192.0.2.1", 55555)))
    asyncio.run(main.overlay_events_endpoint(remote, workspace=True))
    assert not hasattr(state, "workspace_opened")
    asyncio.run(main.overlay_events_endpoint(Request(scope), workspace=True))
    assert state.workspace_opened


def test_restart_prefers_saved_merchant_port(monkeypatch, tmp_path):
    import overlay_app
    import socket

    (tmp_path / "data").mkdir()
    port = tmp_path / "data" / "server_port.txt"
    monkeypatch.setattr(overlay_app, "BACKEND_DIR", tmp_path)
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.setattr(watcher, "server_ports", lambda: set())
    monkeypatch.setattr(overlay_app, "_http_get_json", lambda *args, **kwargs: None)
    listener = Mock()
    monkeypatch.setattr(socket, "socket", Mock(return_value=listener))
    port.write_text("8769")
    assert overlay_app._resolve_server_port() == 8769
    listener.bind.side_effect = [OSError(), None]
    assert overlay_app._resolve_server_port() == 8765
    listener.bind.side_effect = None
    port.write_text("9999")
    assert overlay_app._resolve_server_port() == 8765


def test_startup_api_accepts_only_local_boolean(monkeypatch):
    save = Mock(return_value={"available": True, "enabled": True})
    monkeypatch.setattr(watcher, "set_enabled", save)
    host = "http://127.0.0.1:8766"
    path = "/api/overlay/game-startup"
    local = TestClient(main.app, base_url=host, client=("127.0.0.1", 55555))
    remote = TestClient(main.app, base_url=host, client=("192.0.2.1", 55555))
    assert remote.post(path, json={"enabled": True}).status_code == 403
    for origin in ("https://other.invalid", "http://localhost:3000", "null"):
        assert local.post(path, json={"enabled": True}, headers={"origin": origin}).status_code == 403
    assert local.post(path, json={"enabled": "true"}).status_code == 422
    save.assert_not_called()
    assert local.post(path, json={"enabled": True}, headers={"origin": host}).json()["enabled"]
    save.assert_called_once_with(True)


def test_login_setting_uses_fixed_command_and_only_removes_its_own(monkeypatch):
    # No real Windows startup changes, even when running this test on a Windows machine.
    entry = {}
    registry = SimpleNamespace(
        HKEY_CURRENT_USER=1, KEY_QUERY_VALUE=1, KEY_SET_VALUE=2, REG_SZ=1,
        CreateKeyEx=lambda *args: nullcontext("key"),
        SetValueEx=lambda key, name, _, kind, value: entry.update({name: value}),
        DeleteValue=lambda key, name: entry.pop(name),
    )
    monkeypatch.setattr(watcher, "WINDOWS", True)
    monkeypatch.setattr(watcher, "winreg", registry, raising=False)
    monkeypatch.setattr(watcher, "_entry", lambda: entry.get(watcher.RUN_NAME))
    monkeypatch.setattr(watcher, "claim", lambda name: 7)
    monkeypatch.setattr(watcher, "kernel", SimpleNamespace(CloseHandle=Mock()), raising=False)
    monkeypatch.setattr(watcher, "PYTHONW", watcher.ROOT / "game_watcher.py")
    launch = Mock()
    monkeypatch.setattr(watcher, "subprocess", SimpleNamespace(Popen=launch))
    assert watcher.set_enabled(True)["enabled"]
    assert entry == {watcher.RUN_NAME: watcher.COMMAND}
    launch.assert_called_once_with([str(watcher.PYTHONW), "-I", str(watcher.ROOT / "game_watcher.py")],
                                   cwd=watcher.ROOT)
    assert not watcher.set_enabled(False)["enabled"] and not entry
    launch.side_effect = OSError("failed")
    with pytest.raises(OSError):
        watcher.set_enabled(True)
    assert not entry
    entry[watcher.RUN_NAME] = "other installation"
    for enabled in (False, True):
        with pytest.raises(OSError):
            watcher.set_enabled(enabled)
    assert entry[watcher.RUN_NAME] == "other installation"


@pytest.mark.parametrize("already_open", [True, False])
def test_watch_tracks_process_and_respects_manual_close(monkeypatch, already_open):
    actions = []
    # The window disappears at t=4 while the process remains alive. A short gap at t=8
    # precedes a replacement client. A real exit is followed by a new game at t=20.
    clock = [0]
    game = {2: 1, 10: 2, 20: 3}
    exits = {1: 8, 2: 12, 3: 30}
    monkeypatch.setattr(watcher, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda t: clock.__setitem__(0, clock[0] + t)))
    monkeypatch.setattr(watcher, "_entry", lambda: watcher.COMMAND if clock[0] < 24 else None)
    monkeypatch.setattr(watcher, "_find_game", lambda: game.get(clock[0]))
    monkeypatch.setattr(watcher, "kernel", SimpleNamespace(
        WaitForSingleObject=lambda h, _: 258 if clock[0] < exits[h] else 0,
        CloseHandle=Mock()), raising=False)
    monkeypatch.setattr(watcher, "_launch", lambda: actions.append(("start", clock[0])))

    def event(name, *, signal=False):
        if name == watcher.GAME_SERVER:
            assert signal
            actions.append(("release", clock[0]))
            return True
        assert name == watcher.OVERLAY
        if signal:
            actions.append(("close", clock[0]))
        return already_open and clock[0] == 2

    monkeypatch.setattr(watcher, "event_exists", event)
    watcher.watch()
    assert actions == ([] if already_open else [("start", 2)]) + [
        ("close", 16), ("release", 16), ("start", 20)]
    assert watcher.kernel.CloseHandle.call_count == 3


@pytest.mark.skipif(not watcher.WINDOWS, reason="Windows session objects")
def test_only_this_installation_receives_the_shutdown_event():
    import uuid
    name = "Local\\PoATest-" + uuid.uuid4().hex
    guard = watcher.claim(name)
    try:
        assert guard and not watcher.claim(name)
        assert not watcher.event_exists(name + "-other", signal=True)
        assert watcher.kernel.WaitForSingleObject(guard, 0) == 258
        assert watcher.event_exists(name, signal=True)
        assert watcher.kernel.WaitForSingleObject(guard, 0) == 0
    finally:
        watcher.kernel.CloseHandle(guard)
    assert not watcher.event_exists(name)
