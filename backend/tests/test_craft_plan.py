import asyncio
import threading
from collections import OrderedDict

from fastapi.testclient import TestClient
import pytest

from app import craft_plan, main
from app.sessions import SessionStore

COPY = """Item Class: Rings
Rarity: Rare
Storm Heart
Ruby Ring
--------
Item Level: 80
--------
+70 to maximum Life
--------
Corrupted"""


@pytest.mark.parametrize("spec", [
    {"mode": "improve", "item": "   "},
    {"mode": "new", "item": "x" * 12001},
    {"mode": "new", "budget": "x" * 121},
    {"mode": "other"},
])
def test_bad_plan_cannot_start_cli(spec):
    r = TestClient(main.app).post("/api/chat", json={
        "messages": [{"role": "user", "content": "Ring"}], "craft": spec,
    })
    assert r.status_code == 422


def test_craft_reads_snapshot_without_saving_or_equipping(tmp_path, monkeypatch):
    store = SessionStore(db_path=tmp_path / "sessions.db")
    monkeypatch.setattr(main, "session_store", store)
    sid = store.create_session(loaded_build={"url": "pob2://test", "pob_xml_path": "trusted.xml"})["id"]
    seen = []

    async def stream(**kw):
        seen.append(kw)
        yield {"type": "token", "text": "Test plan"}
        yield {"type": "done", "usage": {}}

    monkeypatch.setattr(main, "stream_poe2_chat", stream)
    monkeypatch.setattr(main, "_skill_details", lambda _: {})
    monkeypatch.setattr(craft_plan.pob_engine, "item_mods", lambda text: None)
    r = TestClient(main.app).post("/api/chat", json={
        "messages": [{"role": "user", "content": "Сохранить здоровье"}], "session_id": sid,
        "loaded_build": {"url": "pob2://test", "pob_xml_path": "untrusted.xml"},
        "craft": {"mode": "improve", "item": COPY, "budget": "10 ex", "language": "ru", "detailed": True},
    })
    assert r.status_code == 200 and "Test plan" in r.text
    assert len(seen) == 1
    request = seen[0]
    assert request["session_id"] is None and request["compare_items"] is None
    assert request["loaded_build"]["pob_xml_path"] == "trusted.xml"
    prompt = request["history"][0]["content"]
    assert all(term in prompt for term in ("Сохранить здоровье", "10 ex", "Reply in ru",
                                            "THIS existing item", '"status": "locked"'))
    assert store.get_session(sid, include_messages=True)["messages"] == []


def test_target_is_not_a_base_and_unknowns_stay_unknown(monkeypatch):
    monkeypatch.setattr(craft_plan, "is_english_item", lambda _: False)
    monkeypatch.setattr(craft_plan, "translate_item_offline", lambda _: {"ok": False})
    spec = craft_plan.CraftSpec(mode="new", item=COPY)
    prompt = craft_plan.craft_prompt(spec, "Similar ring")
    assert "TARGET EXAMPLE" in prompt and "Ruby Ring" in prompt
    assert '"translation": "unavailable"' in prompt
    assert "affix_estimate" not in prompt
    assert "fresh base" in craft_plan.craft_prompt(craft_plan.CraftSpec(mode="new"), "Boots")


def test_quick_plan_reuses_only_identical_inputs(monkeypatch):
    calls = []
    monkeypatch.setattr(craft_plan, "_PLANS", OrderedDict())

    async def refs():
        return [{"url": "https://www.poe2wiki.net/wiki/Crafting", "effect": "test"}]

    async def fast(prompt, timeout_seconds):
        calls.append(prompt)
        return "Plan " + str(len(calls))

    def no_chat(*args, **kwargs):
        pytest.fail("The quick path must not start a full chat or skill audit")

    monkeypatch.setattr(craft_plan, "_references", refs)
    monkeypatch.setattr(craft_plan.agent, "run_cli_oneshot", fast)
    monkeypatch.setattr(main, "stream_poe2_chat", no_chat)
    monkeypatch.setattr(main, "_with_skill_details", no_chat)
    client = TestClient(main.app)
    request = {
        "messages": [{"role": "user", "content": "Ring"}],
        "craft": {"mode": "new", "budget": "5 ex", "language": "ru"},
        "loaded_build": {"title": "Titan", "pob_xml_path": "private.xml",
                         "variants": [{"items": [{"slot": "Ring 1", "name": "Ruby Ring"}]}]},
    }

    def send():
        res = client.post("/api/chat", json=request)
        assert res.status_code == 200 and '"type": "done"' in res.text
        return res.text

    assert "Plan 1" in send()
    assert "craft_cache" in send() and len(calls) == 1
    assert "Ruby Ring" in calls[0] and "private.xml" not in calls[0]
    assert "5 ex" in calls[0] and "Answer in ru" in calls[0]
    request["craft"]["budget"] = "6 ex"
    assert "Plan 2" in send()
    request["loaded_build"]["title"] = "Other build"
    assert "Plan 3" in send()
    request["craft"]["item"] = "Different ring"
    assert "Plan 4" in send()
    request["messages"][0]["content"] = "More life"
    assert "Plan 5" in send()
    request["craft"]["language"] = "en"
    assert "Plan 6" in send()
    monkeypatch.setattr(craft_plan, "_PLAN_TTL", -1)
    request["craft"]["budget"] = "7 ex"
    assert "Plan 7" in send() and "Plan 8" in send()


def test_quick_wiki_timeout_and_cli_failure_do_not_poison_cache(monkeypatch):
    cache = OrderedDict()
    monkeypatch.setattr(craft_plan, "_PLANS", cache)

    async def timeout(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(craft_plan, "get_poe2_wiki_pages", timeout)
    monkeypatch.setattr(craft_plan.agent, "run_cli_oneshot", timeout)
    client = TestClient(main.app)
    result = client.post("/api/chat", json={"messages": [{"role": "user", "content": "Ring"}],
                                            "craft": {"mode": "new"}})
    assert '"type": "error"' in result.text and not cache


def test_quick_checks_in_parallel(monkeypatch):
    async def run():
        began = asyncio.Event()
        loop = asyncio.get_running_loop()
        release = threading.Event()

        def facts(raw):
            loop.call_soon_threadsafe(began.set)
            assert release.wait(3)
            return {"affix_estimate": {"status": "locked"}}

        async def refs():
            await asyncio.wait_for(began.wait(), 2)
            release.set()
            return []

        async def fast(prompt, **kwargs):
            assert '"status":"locked"' in prompt
            return "OK"

        monkeypatch.setattr(craft_plan, "_item_facts", facts)
        monkeypatch.setattr(craft_plan, "_references", refs)
        monkeypatch.setattr(craft_plan.agent, "run_cli_oneshot", fast)
        spec = craft_plan.CraftSpec(mode="improve", item=COPY)
        events = [ev async for ev in craft_plan.quick_plan(spec, "life", None, None)]
        assert events[-1]["type"] == "done"

    asyncio.run(run())
