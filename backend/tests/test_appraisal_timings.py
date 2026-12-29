import asyncio
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import overlay_app as native
from app import appraisal_timings as timings, craft_profit


URL = "/api/overlay/timings"


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(timings, "DB", tmp_path / "timings.db")
    app = FastAPI()
    app.include_router(timings.router)
    with TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)) as client:
        yield client


def event(**changes):
    return {"id": "a" * 32, "key": "alt_e", "cache": "cold", "stage": "start",
            "started_ms": time.time_ns() // 1_000_000 - 1000, "ms": 0, **changes}


def test_local_only_bounded_numeric_events(api):
    assert api.get(URL, headers={"Origin": "https://other.invalid"}).status_code == 403
    assert api.post(URL, json=event(), headers={"Host": "other.invalid"}).status_code == 403
    with TestClient(api.app, base_url="http://localhost", client=("192.0.2.1", 50000)) as remote:
        assert remote.get(URL).status_code == 403
    for bad in ({"ms": -1}, {"ms": 300001}, {"ms": True}, {"stage": "wrong"}, {"raw_text": "Should not persist"},
                {"started_ms": 1}, {"id": "clipboard"}, {"reason": "arbitrary"}):
        assert api.post(URL, json=event(**bad)).status_code == 422
    assert not timings.DB.exists()


def test_out_of_order_paints_and_repeated_dismissal(api):
    begin = event()
    for stage, ms in [("final", 600), ("first", 120), ("refined", 330), ("first", 500),
                      ("start", 5), ("cancelled", 700), ("final", 800)]:
        assert api.post(URL, json=dict(begin, stage=stage, ms=ms)).status_code == 200
    assert api.post(URL, json=dict(begin, key="alt_q")).status_code == 409
    group = api.get(URL).json()["rows"][0]
    assert group["count"] == 1 and group["pending"] == group["cancelled"] == 0
    assert group["first"] == {"count": 1, "p50": 120, "p95": 120}
    assert group["refined"]["p95"] == 330
    assert group["final"]["p95"] == 600


def test_paint_before_dismissal_arrives_late(api):
    begin = event()
    for stage, ms in [("refined", 500), ("cancelled", 400), ("first", 120), ("refined", 420)]:
        assert api.post(URL, json=dict(begin, stage=stage, ms=ms)).is_success
    group = api.get(URL).json()["rows"][0]
    assert group["cancelled"] == 1 and group["first"]["p50"] == 120
    assert group["refined"]["count"] == group["final"]["count"] == 0
    assert api.post(URL, json=dict(begin, stage="final", ms=350)).is_success
    group = api.get(URL).json()["rows"][0]
    assert group["cancelled"] == 0 and group["final"]["p50"] == 350


def test_no_result_and_limits_not_success_latencies(api):
    for i, (stage, reason) in enumerate([("cancelled", None), ("no_result", "translation_failed"),
                                         ("no_result", "market_limit"), ("final", "market_limit")]):
        base = event(key="alt_q", cache="warm", id=f"{i:032x}")
        assert api.post(URL, json=dict(base, stage=stage, reason=reason, ms=99)).is_success
        if not i:
            assert api.post(URL, json=dict(base, stage="first", ms=110)).is_success
    group = api.get(URL).json()["rows"][3]
    assert group["count"] == 4 and group["cancelled"] == 1 and group["no_result"] == 2
    assert group["market_limit"] == 2 and group["translation_failed"] == 1
    assert group["first"] == {"count": 0, "p50": None, "p95": None}
    assert group["final"]["count"] == 1


def test_nearest_rank_retention_and_stale_pending(api, monkeypatch):
    monkeypatch.setattr(timings, "CAPACITY", 20)
    for i in range(21):
        timings.record(timings.TimingEvent(**event(id=f"{i:032x}", stage="first", ms=i)))
    assert timings.summary()["rows"][0]["first"] == {"count": 20, "p50": 10, "p95": 19}
    monkeypatch.setattr(timings, "MAX_AGE_MS", 1)
    assert timings.summary()["rows"][0]["no_result"] == 20


def test_native_marks_actual_hotkey_and_excludes_item(monkeypatch):
    monkeypatch.setattr(native, "_foreground_window_info", lambda: ("Game", "PathOfExileSteam.exe", 42))
    monkeypatch.setattr(native, "_get_clipboard_seq", lambda: 10)
    monkeypatch.setattr(native, "_send_item_copy", lambda pid: True)
    raw = "Item Class: Rings\nRarity: Rare\nName\nRuby Ring\n--------\n+78 to maximum Life"
    monkeypatch.setattr(native, "_read_clipboard_text", lambda: raw)
    controller = native.OverlayController(8765)
    sent = []
    monkeypatch.setattr(controller, "set_mode", lambda mode, activate: None)
    monkeypatch.setattr(controller, "_deliver_item", lambda action, body: sent.append(body))
    start = controller._start_timing("appraise", time.monotonic() - .050)
    controller._request_appraisal(42, 1, "appraise", start)
    controller._poll_item_copy(11, False, 1.05)
    assert controller._clip_compare_queue.get_nowait() == (raw, "appraise", start)
    first = controller._timing_events.get_nowait()
    assert first["ms"] >= 49 and first["cache"] == "cold" and "Ruby Ring" not in str(first)
    craft = controller._start_timing("profit", time.monotonic())
    assert controller._timing_events.get_nowait()["stage"] == "cancelled"
    assert craft["key"] == "alt_q" and craft["cache"] == "cold"
    controller._request_appraisal(42, 2, "profit", craft)
    controller._poll_item_copy(11, False, 2.05)
    assert sent == [{"item": raw, "timing": craft}]
    assert controller._start_timing("appraise", time.monotonic())["cache"] == "warm"


def test_no_clipboard_change_returns_no_result(monkeypatch):
    monkeypatch.setattr(native, "_verified_game_pid", lambda: 42)
    monkeypatch.setattr(native, "_get_clipboard_seq", lambda: 10)
    monkeypatch.setattr(native, "_send_item_copy", lambda pid: True)
    controller = native.OverlayController(8765)
    start = controller._start_timing("appraise", time.monotonic())
    controller._request_appraisal(42, 1, "appraise", start)
    controller._poll_item_copy(10, False, 1.5)
    assert [controller._timing_events.get_nowait()["stage"] for _ in range(2)] == ["start", "no_result"]


def test_craft_translation_is_distinct_from_invalid_copy(monkeypatch):
    monkeypatch.setattr(craft_profit, "inspect_item", lambda text: None)
    monkeypatch.setattr(craft_profit, "looks_like_item_copy", lambda text: True)
    monkeypatch.setattr(craft_profit, "is_english_item", lambda text: False)
    monkeypatch.setattr(craft_profit, "translate_item_offline", lambda text: {"unknown": ["stat"]})

    async def run():
        spec = craft_profit.CraftSpec(mode="profit", item="item")
        return [e async for e in craft_profit.profit_plan(spec, None)]

    assert asyncio.run(run())[0]["craft_status"] == "translation_failed"
    monkeypatch.setattr(craft_profit, "looks_like_item_copy", lambda text: False)
    assert "craft_status" not in asyncio.run(run())[0]
