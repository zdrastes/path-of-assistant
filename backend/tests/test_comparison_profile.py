"""Profile identity must survive newer imports, profile switches and slow calculations."""
import asyncio
import os

import pytest
from fastapi import HTTPException

from app import main, pob_parser
from app.overlay_state import OverlayHub
from app.sessions import SessionStore


ITEM = "Item Class: Rings\nRarity: Magic\nRuby Ring\n--------\nItem Level: 62\n--------\n+18 to Strength"


@pytest.fixture
def profiles(monkeypatch, tmp_path):
    store = SessionStore(db_path=tmp_path / "profiles.db")
    hub = OverlayHub(prefs_path=tmp_path / "prefs.json")
    monkeypatch.setattr(main, "session_store", store)
    monkeypatch.setattr(main, "overlay_hub", hub)
    monkeypatch.setattr(main.pob_engine, "available", lambda: False)
    monkeypatch.setattr(hub, "poll_client_log", lambda: {})
    monkeypatch.setattr(main, "_find_running_overlay_hwnd", lambda: None)
    monkeypatch.setattr(main.game_watcher, "startup_state", lambda: {})
    hero = {
        "url": "pob2-local://Hero", "local_file": str(tmp_path / "Hero.xml"), "level": 73,
        "title": "Hero", "pob_character": "hero", "variants": [{"weapon_set": 2}],
        "local_saved_at": 123.0, "synced_at": 124.0, "main_skill": "",
    }
    sid = store.create_session("Hero", env_key=hero["url"], loaded_build=hero)["id"]
    guide = store.create_session("Guide", env_key="pob2://guide", loaded_build={
        "url": "pob2://guide", "title": "Guide", "level": 90, "variants": [{}],
    })["id"]
    return store, hub, sid, guide


@pytest.mark.parametrize("source", ["clipboard", "appraise"])
def test_local_hero_precedes_import_until_explicit_choice(profiles, source):
    _, hub, hero, guide = profiles
    req = main.OverlayCompareRequest(raw_text=ITEM, source=source)
    assert asyncio.run(main._compare_item(req, publish=False))["session_id"] == hero
    state = asyncio.run(main.overlay_state_endpoint(None))["build"]
    assert (state["level"], state["weapon_set"], state["local_saved_at"]) == (73, 2, 123.0)
    hub.update_config(comparison_session_id=guide)
    assert asyncio.run(main._compare_item(req, publish=False))["session_id"] == guide


def test_missing_save_and_unlinked_pin_do_not_refresh_from_other_xml(profiles, tmp_path, monkeypatch):
    store, hub, hero, guide = profiles
    other = tmp_path / "Other.xml"
    other.write_text("<PathOfBuilding2/>")
    monkeypatch.setattr(pob_parser, "find_local_pob2_builds", lambda: [{"path": str(other), "name": "Other"}])
    monkeypatch.setattr(pob_parser, "_parse_import", lambda *_: pytest.fail("read another character"))
    for sid in (hero, guide):
        hub.update_config(comparison_session_id=sid)
        with pytest.raises(HTTPException) as exc:
            asyncio.run(main._sync_character(main.SyncLocalPoBRequest(session_id=sid, refresh_current=True)))
        assert exc.value.status_code == 400
    assert len(store.list_sessions()) == 2
    store.delete_session(hero)
    assert main._resolve_active_overlay_session(hero) is None


@pytest.mark.parametrize("change", ["switch", "weapon_set"])
def test_late_comparison_cannot_replace_new_profile_card(profiles, monkeypatch, change):
    store, hub, hero, guide = profiles
    hub.update_config(comparison_session_id=hero)

    async def delay(*_):
        if change == "switch":
            hub.update_config(comparison_session_id=guide)
        else:
            build = store.get_session(hero)["loaded_build"]
            build["variants"][0]["weapon_set"] = 1
            store.update_session(hero, loaded_build=build)
        hub.record_comparison(ITEM, {"new": True})

    monkeypatch.setattr(main, "_add_item_value", delay)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main._compare_item(main.OverlayCompareRequest(raw_text=ITEM, source="clipboard")))
    assert exc.value.status_code == 409
    assert hub.latest_comparison == {"new": True}


def test_late_translation_cannot_overwrite_same_item_after_switch(profiles, monkeypatch):
    store, hub, hero, guide = profiles
    hub.record_comparison(ITEM, {}, meta={"session_id": hero})
    stamp = hub.latest_comparison_at

    async def translate(_):
        return {"ok": True, "text": ITEM}

    async def delay(*_):
        hub.record_comparison(ITEM, {"new": True}, meta={"session_id": guide})
        hub.latest_comparison_at = stamp + 1

    monkeypatch.setattr(main, "_translate_item_shared", translate)
    monkeypatch.setattr(main, "_add_item_value", delay)
    asyncio.run(main._overlay_translated_character_dps(
        main.OverlayCompareRequest(raw_text=ITEM), store.get_session(hero)["loaded_build"], "<x/>", ITEM, stamp))
    assert hub.latest_comparison == {"new": True}


def test_refresh_during_appraisal_recalculates_with_new_weapon_set(profiles, monkeypatch):
    store, hub, hero, _ = profiles
    hub.update_config(comparison_session_id=hero)
    calculations = []

    async def idle(*args, **kwargs):
        pass

    monkeypatch.setattr(main.pob_engine, "available", lambda: True)
    monkeypatch.setattr(main, "read_build_xml", lambda build: f'<ItemSet weaponSet="{build["variants"][0]["weapon_set"]}"/>')
    monkeypatch.setattr(main.pob_engine, "compare_item", lambda xml, text: calculations.append((xml, text)))
    monkeypatch.setattr(main, "_appraise_sale", idle)
    monkeypatch.setattr(main, "_overlay_translated_character_dps", idle)
    monkeypatch.setattr(main, "_local_sale", lambda *_: {"pending": True, "decision": "check"})

    async def switch():
        await main._compare_item(main.OverlayCompareRequest(raw_text=ITEM, source="appraise"))
        assert hub.latest_comparison["pob_pending"]
        build = store.get_session(hero)["loaded_build"]
        build["variants"][0]["weapon_set"] = 1
        store.update_session(hero, loaded_build=build)
        await main._local_changes_replaced(hero, build)

    asyncio.run(switch())
    assert calculations == [('<ItemSet weaponSet="1"/>', ITEM)]
    assert "pob_pending" not in hub.latest_comparison


def test_refresh_cannot_overwrite_edits_made_while_importing(profiles, monkeypatch):
    store, _, hero, _ = profiles
    old = store.get_session(hero)["loaded_build"]

    async def import_save(**kwargs):
        store.update_session(hero, loaded_build={**old, "local_changes": [{"slot": "mainHand"}]})
        return {**old, "level": 74}

    monkeypatch.setattr(main, "import_local_pob2_xml", import_save)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main._sync_character(main.SyncLocalPoBRequest(session_id=hero, refresh_current=True)))
    assert exc.value.status_code == 409
    assert store.get_session(hero)["loaded_build"]["local_changes"] == [{"slot": "mainHand"}]


def test_new_save_during_enrichment_does_not_commit_old_xml(tmp_path, monkeypatch):
    path = tmp_path / "Hero.xml"
    path.write_text("<PathOfBuilding2/>")
    monkeypatch.setattr(pob_parser, "find_local_pob2_builds", lambda: [{"path": str(path), "name": "Hero"}])
    monkeypatch.setattr(pob_parser, "_parse_import", lambda xml, *_: (xml, {}))
    monkeypatch.setattr(pob_parser, "cache_build_xml", lambda _: "snapshot")

    async def save_again(_):
        stamp = path.stat().st_mtime + 1
        os.utime(path, (stamp, stamp))

    monkeypatch.setattr(pob_parser, "_enrich_pob_icons", save_again)
    with pytest.raises(ValueError, match="changed during import"):
        asyncio.run(pob_parser.import_local_pob2_xml(file_path=str(path)))
