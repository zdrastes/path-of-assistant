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
        "craft": {"mode": "improve", "item": COPY, "budget": "10 ex", "language": "ru"},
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
