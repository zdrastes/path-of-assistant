import hashlib
import threading

import pytest

from app import filter_notice, loot, neversink, poe2brain


@pytest.fixture
def dashboard(monkeypatch, tmp_path):
    monkeypatch.setattr(loot, "game_folder", lambda: tmp_path)
    monkeypatch.setattr(loot, "last_error", None)
    monkeypatch.setattr(poe2brain, "DATA", tmp_path)
    monkeypatch.setattr(poe2brain, "bases", lambda: {"Ring", "Mace"})
    sources = {}
    for level in neversink.LEVELS:
        path = tmp_path / (level + ".filter")
        path.write_bytes(b"# " + level.encode())
        sources[level] = path, hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(neversink, "source", sources.__getitem__)
    groups = dict(route=["Ring", "Mace"], market=["Ring"])
    return lambda: dict(groups=groups, brain=2, level=70, **loot.status())


@pytest.mark.parametrize("level", neversink.LEVELS)
def test_completed_base_keeps_market_priority_and_notice(dashboard, tmp_path, level):
    target = tmp_path / loot.FILTER_NAME
    loot.update(dashboard, (level, True))
    watcher = filter_notice.FilterWatcher(target)
    assert b"Show # route" in target.read_bytes() and b"Show # market" not in target.read_bytes()
    dashboard()["groups"]["route"] = []
    loot.request_refresh(dashboard).join(timeout=3)
    result = target.read_bytes()
    assert result.endswith(level.encode()) and loot.settings() == (level, True)
    assert b"Show # route" not in result and b"Mace" not in result
    assert b'Show # market\n    BaseType == "Ring"' in result
    assert watcher.changed() and not watcher.changed()
    loot.update(dashboard, background=True)
    assert not watcher.changed()


def test_manual_creation_and_failed_publish_never_clobber_file(dashboard, tmp_path, monkeypatch):
    target = tmp_path / loot.FILTER_NAME
    target.write_bytes(b"manual")
    with pytest.raises(FileExistsError):
        loot._replace(target, b"staged", check=True)
    with pytest.raises(FileExistsError):
        loot._replace(target, b"staged", check=True, previous=b"older")
    assert target.read_bytes() == b"manual"
    target.unlink()
    loot.update(dashboard, ("Strict", True))
    previous = target.read_bytes()
    dashboard()["groups"]["route"] = []
    replace = loot.Path.replace

    def failed(path, dest):
        if dest == target:
            raise OSError("disk")
        return replace(path, dest)

    monkeypatch.setattr(loot.Path, "replace", failed)
    with pytest.raises(OSError):
        loot.update(dashboard, background=True)
    assert target.read_bytes() == previous


def test_event_during_refresh_uses_latest_state_once(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    calls = []

    def record(dashboard, *, background):
        calls.append((dashboard(), background))
        entered.set()
        release.wait(2)

    monkeypatch.setattr(loot, "update", record)
    worker = loot.request_refresh(lambda: 0)
    assert entered.wait(2)
    for i in range(1, 21):
        assert worker is loot.request_refresh(lambda value=i: value)
    release.set()
    worker.join(3)
    assert calls == [(0, True), (20, True)]
