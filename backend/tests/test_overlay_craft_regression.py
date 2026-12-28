"""Regression cases for native comparisons and the offline Alt+Q preview."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app import craft_profit, main
from app.craft_plan import CraftSpec
from app.item_sale import sale_search
from app.overlay_state import OverlayHub
from app.pob_engine import PobEngine
from app.sessions import SessionStore


def test_native_comparisons_follow_persistent_character_not_latest_guide(monkeypatch, tmp_path):
    store = SessionStore(db_path=tmp_path / "characters.db")
    path = tmp_path / "preferences.json"
    monkeypatch.setattr(main, "session_store", store)
    monkeypatch.setattr(main, "overlay_hub", OverlayHub(prefs_path=path))
    monkeypatch.setattr(main.pob_engine, "available", lambda: False)
    character = store.create_session("Character", loaded_build={"title": "Current", "variants": [{}]})["id"]
    client = TestClient(main.app)
    config = "/api/overlay/config"
    assert client.post(config, json={"comparison_session_id": character}).status_code == 200
    guide = store.create_session("Guide", loaded_build={"title": "Target", "variants": [{}]})["id"]
    assert client.post(config, json={"comparison_session_id": "missing"}).status_code == 404
    monkeypatch.setattr(main, "overlay_hub", OverlayHub(prefs_path=path))
    assert client.get("/api/overlay/state").json()["active_session"]["id"] == character
    raw = "Item Class: Rings\nRarity: Magic\nRuby Ring\n--------\nItem Level: 62\n--------\n+18 to Strength"
    for source in ("clipboard", "appraise"):
        req = main.OverlayCompareRequest(raw_text=raw, source=source)
        res = asyncio.run(main._compare_item(req, publish=False))
        assert res["comparison"]["session_id"] == character
    assert main._resolve_active_overlay_session(guide)["id"] == guide
    store.delete_session(character)
    assert main._resolve_active_overlay_session() is None
    assert client.post(config, json={"comparison_session_id": guide}).status_code == 200
    assert main._resolve_active_overlay_session()["id"] == guide


@pytest.mark.parametrize("kind,template,implicit,affixes", [
    ("Ring", "+(7-13)% to Chaos Resistance", ["+8% to Chaos Resistance"], ["+18 to maximum Life", "+18 to Strength"]),
    ("Amulet", "+(20-30) to maximum Energy Shield", ["+22 to maximum Energy Shield"], ["+39 to Accuracy Rating"]),
    ("Belt", "Has (1-3) Charm Slot\n(20-30)% increased Charm Charges gained",
     ["21% increased Charm Charges gained", "Has 2 Charm Slots"], ["+29% to Fire Resistance"]),
    ("Ring", "+(7-13)% to Chaos Resistance", ["+8% to Chaos Resistance"], ["+8% to Chaos Resistance"]),
])
def test_basic_copy_implicit_and_explicit_overlap(monkeypatch, kind, template, implicit, affixes):
    engine = PobEngine()
    result = dict(ok=True, rarity="MAGIC", type=kind, base_name="Test " + kind, base_implicit=template,
                  mods=[dict(lines=template.splitlines())], explicits=implicit + affixes)
    monkeypatch.setattr(engine, "available", lambda: True)
    monkeypatch.setattr(engine, "_ensure_started", lambda: None)
    monkeypatch.setattr(engine, "_request", lambda *_: result.copy())
    text = "Rarity: Magic\nTest\n--------\nItem Level: 62\n--------\n" + "\n".join(implicit)
    text += "\n--------\n" + "\n".join(affixes)
    item = engine.item_mods(text, crafting=True)
    assert item["explicits"] == affixes
    search = sale_search(item, {"rarity": "Magic"})
    assert search["stats"] == (["Has 2 Charm Slots"] if kind == "Belt" else []) + affixes
    result["explicits"] = affixes
    assert engine.item_mods(text)["explicits"] == affixes
    if kind != "Belt":
        result["explicits"] = implicit + affixes
        assert engine.item_mods(text.replace("--------\n", ""))["explicits"] == implicit + affixes


def test_local_path_precedes_market_even_when_rate_limited(monkeypatch):
    item = dict(ok=True, rarity="NORMAL", type="Ring", base_name="Sapphire Ring", explicits=[],
                mods=[dict(id="Life", type="Prefix", group="life", level=30, lines=["+(10-15) to maximum Life"])])
    monkeypatch.setattr(craft_profit, "inspect_item", lambda _: (
        item, {"item_level": 62, "base_type": "Sapphire Ring"}, None, {"status": "base"}))

    async def run():
        release = asyncio.Event()

        async def market(*_):
            await asyncio.wait_for(release.wait(), 3)
            return {"market": {"error": "rate_limited", "retry_after_seconds": 9}}

        async for event in craft_profit.profit_plan(CraftSpec(mode="profit", item="test"), market):
            card = event.get("craft_result", {})
            if "preview" in card:
                assert card["preview"]["unit"] == "transmute"
                release.set()
            if "simulator" in card:
                assert release.is_set()
                assert card["retry"] == 9 and card["action"] == "hold" and not card["price"]
                assert card["simulator"]["example"]["goal"] == 0
                return True

    assert asyncio.run(run())
