import asyncio
import sqlite3
import time
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app import craft_cache, local_appraisal as model, main, market_journal
from app.item_sale import sale_snapshot
from app.tools.trade_price import summarize_listings

SPEC = dict(category="Two Hand Maces", rarity="rare", corrupted=False, min_pdps=151,
            required_stats=["Crushes Enemies on Hit (implicit)"])
ITEM = dict(base_name="Anvil Maul", explicits=["10% increased Attack Speed"])
PARSED = dict(base_type="Anvil Maul", rarity="Rare", dps=dict(physical_dps=168, total_dps=168))


def sample(n=16, total=10000):
    offers = []
    for i in range(n):
        fast = i >= n//2
        offers.append(dict(listing=dict(account=dict(name=str(i)), price=dict(currency="exalted", amount=10 if fast else 2)),
                           item=dict(extended=dict(pdps=160+i), baseType="Anvil Maul", ilvl=66,
                                     explicitMods=ITEM["explicits"] if fast else [])))
    return {**summarize_listings(offers, total), "league": "Test"}


def test_learn_local_dedupe_explain_and_expire(tmp_path, monkeypatch):
    path = tmp_path / "model.sqlite"
    monkeypatch.setattr(craft_cache, "_path", lambda: path)
    now = time.time()
    with sqlite3.connect(path) as db:
        for i in range(3):
            market_journal.archive(db, "Test", SPEC, now-i, sample()["observations"], {})
    result = model.predict("Test", ITEM, PARSED, SPEC, now)
    assert result["count"] == 16 and result["median"] == 10
    assert result["effects"] == [dict(stat="10% increased Attack Speed", delta=8, count=8)]
    assert not model.predict("Other", ITEM, PARSED, SPEC)
    assert model.predict("Test", ITEM, PARSED, SPEC, now + 8*86400)
    assert not model.predict("Test", ITEM, PARSED, SPEC, now + 31*86400)
    assert not model.predict("Test", ITEM, PARSED, dict(SPEC, corrupted=True))
    assert not model.predict("Test", ITEM, PARSED, dict(SPEC, required_stats=["Other"]))
    assert not model.predict("Test", ITEM, dict(PARSED, sockets=2), SPEC)
    initial = dict(_prediction=result, decision="check")
    assert "_features" not in sale_snapshot(initial, pending=True)["prediction"]
    assert "prediction" not in sale_snapshot(dict(initial, market={"league": "Other"}), pending=False)


def test_demand_uses_only_comparable_observed_outcomes():
    prediction = dict(_features={"pDPS": 168, "#% increased attack speed": 10}, median=10, low=8, high=12, league="Test")
    record = dict(profile=dict(base="anvil maul", rarity="rare", corrupted=False, rolls=prediction["_features"]),
                  league="Test", amount=10, currency="exalted", sold=False, outcome=False)
    assert model.personalize(prediction, [record]*4, ITEM, PARSED)["median"] == 9
    for changes in (dict(outcome=None), dict(league="Other"), dict(currency="regal")):
        assert model.personalize(prediction, [dict(record, **changes)]*4, ITEM, PARSED) == prediction
    assert model.personalize(prediction, [dict(record, sold=True, amount=30, outcome=None)]*4,
                             ITEM, PARSED)["median"] == 12


def test_select_closer_peers_without_rewriting_cache():
    raw = sample()
    original = deepcopy(raw)
    result = model.nearest(raw, SPEC, ITEM, PARSED)
    assert result["screened"] == 16 and result["reliability"]["sellers"] == 8
    assert result["price"]["median"] == 10 and len(result["observations"]) == 8
    assert raw == original
    assert model.nearest(dict(raw, similar="range"), SPEC, ITEM, PARSED).get("screened") is None


def test_reserve_last_trade_query(monkeypatch):
    guard = model.trade_price.RateGuard(clock=lambda: 80)
    monkeypatch.setattr(model.trade_price, "GUARD", guard)
    guard.checks.extend([1, 21, 22])
    assert model.spare_query()
    guard.record_check()
    assert not model.spare_query()


def test_new_market_batch_can_supply_missing_local_prediction(monkeypatch, tmp_path):
    from app.overlay_state import OverlayHub
    from unittest.mock import Mock

    hub = OverlayHub(tmp_path / "prefs.json")
    hub.record_comparison("example", {"sale": {"pending": True}})
    monkeypatch.setattr(main, "overlay_hub", hub)
    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "cached_league", lambda: "Test")
    monkeypatch.setattr(main, "sale_search", lambda *_: SPEC)
    monkeypatch.setattr(main, "_sale_advice", AsyncMock(return_value={}))
    monkeypatch.setattr(main.merchant.store, "feedback", lambda: [])
    monkeypatch.setattr(main.craft_market, "hint", lambda *_: {})
    basis = (dict(sample(), observed_at=time.time()), {}, ITEM, PARSED, SPEC)
    market = AsyncMock(return_value={"market": {"league": "Test"}, "_basis": basis})
    monkeypatch.setattr(main, "_sale_market", market)
    predict = Mock(side_effect=[None, dict(league="Test", median=3)])
    monkeypatch.setattr(model, "predict", predict)
    asyncio.run(main._appraise_sale("example", hub.latest_comparison_meta["comparison_id"], PARSED,
                                    ITEM, None, {"ai": False, "craft": {}}, {}, time.time()))
    assert market.await_count == 1 and predict.call_count == 2
    assert hub.latest_comparison["sale"]["prediction"]["median"] == 3


def test_too_wide_distribution_is_not_a_prediction(tmp_path, monkeypatch):
    path = tmp_path / "model.sqlite"
    monkeypatch.setattr(craft_cache, "_path", lambda: path)
    rows = sample()["observations"]
    for row in rows:
        if row["amount"] == 2:
            row["amount"] = 1
    with sqlite3.connect(path) as db:
        market_journal.archive(db, "Test", SPEC, time.time(), rows, {})
    assert model.predict("Test", ITEM, PARSED, SPEC) is None


@pytest.mark.parametrize("blocked", [True, False])
def test_one_bounded_refinement_preserves_initial_floor(monkeypatch, blocked):
    monkeypatch.setattr(model, "spare_query", lambda: True)
    search = AsyncMock(side_effect=[sample(), {"error": "rate_limited"} if blocked else sample(12, 41)])
    monkeypatch.setattr(main, "price_check", search)
    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "_sale_rates", AsyncMock(return_value=("Test", {})))
    monkeypatch.setattr(main, "sale_search", lambda *_: SPEC)
    previews = []
    result = asyncio.run(main._sale_market_lookup(ITEM, PARSED, None, previews.append))
    assert previews[0]["refining"] and search.await_count == 2
    first, second = [call.args[0] for call in search.await_args_list]
    assert first["stats"] == ["9% increased Attack Speed"]
    assert second["min_pdps"] == 164 and second["required_stats"] == SPEC["required_stats"]
    assert result["market"]["total"] == (10000 if blocked else 41)
    if blocked:
        assert result["market"]["broad"]
        assert sale_snapshot(dict(result, decision="list"), pending=False)["decision"] == "check"
    else:
        assert result["market"]["refined_from"] == 10000
