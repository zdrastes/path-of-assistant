import asyncio
import time

import pytest

from app import craft_profit as cp, main
from app.craft_plan import CraftSpec
from app.tools import trade_price
from tests.test_craft_base import facts
from tests.test_craft_odds import model


def sample(rarity, price, age=900):
    lines = {"normal": [], "magic": ["25% increased Movement Speed"],
             "rare": ["25% increased Movement Speed", "+85 to maximum Life", "+14 to Strength", "+20 to Armour"]}
    raw = trade_price.summarize_listings([{"item": {"baseType": "Rough Greaves", "explicitMods": lines[rarity]},
        "listing": {"price": {"currency": "exalted", "amount": price}}}] * 8, 8)
    return dict(raw, league="Test", observed_at=time.time() - age)


@pytest.mark.parametrize("price,action,net", [(50, "craft", 3.75), (8, "list", -.45)])
def test_limit_recovers_both_legs_and_recalculates_ev(monkeypatch, tmp_path, price, action, net):
    monkeypatch.setattr(trade_price, "STATE_PATH", tmp_path / "trade_price_state.json")
    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "cached_league", lambda: "Test")
    monkeypatch.setattr(main.overlay_hub.sale_history, "read", lambda: [])
    monkeypatch.setattr(main.merchant.store, "feedback", lambda: [])
    monkeypatch.setattr(cp, "inspect_item", lambda _: facts())
    odds = model(("p", "move", 1, "#% increased movement speed", 25, 25), ("s", "other", 9, "other", 1, 1))
    monkeypatch.setattr(cp, "craft_pool", lambda *_: odds)
    calls = []
    limited = False

    async def rates():
        return "Test", {} if limited else {"exalted": 1, "regal": .5, "transmute": .25, "alch": 1}

    async def search(spec):
        calls.append(spec["rarity"])
        if limited:
            return dict(error="rate_limited", retry_after_seconds=21)
        return sample(spec["rarity"], price if spec["rarity"] == "magic" else 1)

    monkeypatch.setattr(main, "_sale_rates", rates)
    monkeypatch.setattr(main, "price_check", search)
    monkeypatch.setattr(cp, "price_check", search)

    async def run():
        events = [e async for e in cp.profit_plan(CraftSpec(mode="profit", item="item"), main._craft_market)]
        return events[-2]["craft_result"]

    assert asyncio.run(run())["action"] == action
    calls.clear()
    limited = True
    card = asyncio.run(run())
    assert card["action"] == action
    assert card["routes"][0]["ev"] == pytest.approx(net)
    assert card["retry"] == 21 and 900 <= card["saved_age"] < 920
    assert card["saved_rates"]
    assert calls == ["normal"]  # no secondary requests on cooldown
    saved = asyncio.run(main._sale_market(*facts()[:3], lambda _: None))
    assert saved["market"]["saved_age"] >= 900 and not saved["_signals"]
    assert saved["market"]["price"]["median"] == 1


def test_recovery_requires_current_league_same_filters_and_recent_complete_quotes(monkeypatch, tmp_path):
    from app import craft_cache as cache
    monkeypatch.setattr(trade_price, "STATE_PATH", tmp_path / "state.json")
    spec = dict(base_type="Rough Greaves", rarity="magic", corrupted=False, stats=["24% increased Movement Speed"])
    limit = dict(error="rate_limited", retry_after_seconds=19, league="Test")
    cache.remember(spec, sample("magic", 4), {})
    assert cache.recover(spec, limit)["price"]["median"] == 4
    for changes in (dict(league="Other"), dict(base_type="Other"), dict(rarity="rare"), dict(corrupted=True),
                    dict(stats=["26% increased Movement Speed"])):
        assert cache.recover({**spec, **changes}, limit) == limit
    assert cache.recover(spec, dict(limit, league="Other"))["error"] == "rate_limited"
    assert cache.recover(spec, dict(limit, error="price_check_disabled"))["error"] == "price_check_disabled"
    for age in (21601, -300):
        other = dict(spec, min_item_level=age)
        cache.remember(other, sample("magic", 40, age), {})
        assert cache.recover(other, limit) == limit
    partial = sample("magic", 50)
    partial["reliability"]["partial"] = True
    cache.remember(spec, partial, {})
    assert cache.recover(spec, limit)["price"]["median"] == 4
    cache.remember(spec, dict(league="Test", observed_at=time.time(), total=0, price=None), {})
    assert cache.recover(spec, limit) == limit


def test_limit_on_upgraded_item_keeps_live_base_and_current_orb_cost(monkeypatch, tmp_path):
    from app import craft_cache as cache
    from app.craft_base import base_report
    from tests.test_craft_base import starting

    monkeypatch.setattr(trade_price, "STATE_PATH", tmp_path / "state.json")
    sale = starting()
    sale["_basis"][1]["transmute"] = .5
    key = "#% increased movement speed"
    pool = model(("p", "move", 1, key, 25, 25), ("s", "other", 9, "other", 1, 1))
    cached = dict(sale["_basis"][-1], rarity="magic", stats=[dict(text=key, min=25, type="explicit")], min_matches=1)
    cache.remember(cached, sample("magic", 50), {"transmute": 9})

    async def limited(spec):
        return dict(error="rate_limited", retry_after_seconds=28)

    async def check(spec):
        return await cache.peer_price(spec, sale, limited)

    card = {}
    asyncio.run(base_report(sale, {key: [(25, 25)]}, check, False, pool, card=card))
    cache.annotate(card, sale)
    assert card["action"] == "craft" and card["retry"] == 28 and card["saved_age"] >= 900
    assert card["routes"][0]["ev"] == pytest.approx(3.5)
    assert not card["saved_rates"]


def test_interrupted_fetch_uses_full_snapshot_without_duplicates(monkeypatch, tmp_path):
    from app import craft_cache as cache
    monkeypatch.setattr(trade_price, "STATE_PATH", tmp_path / "state.json")
    spec = dict(base_type="Rough Greaves", rarity="magic", league="Test", corrupted=False)
    cache.remember(spec, sample("magic", 7), {})
    partial = dict(sample("magic", 90), partial_limit=True, retry_after_seconds=42)
    partial["reliability"]["partial"] = True
    sale = {}
    result = asyncio.run(cache.peer_price(spec, sale, lambda _: asyncio.sleep(0, result=partial)))
    assert result["price"]["median"] == 7 and len(result["observations"]) == 8
    assert sale["_retry"] == 42


def test_tighter_filters_use_only_verified_rolls_and_levels(monkeypatch, tmp_path):
    from app import craft_cache as cache
    monkeypatch.setattr(trade_price, "STATE_PATH", tmp_path / "state.json")
    spec = dict(base_type="Rough Greaves", rarity="magic", corrupted=False, min_item_level=60,
                stats=["24% increased Movement Speed"])
    limit = dict(error="rate_limited", retry_after_seconds=19, league="Test")
    raw = sample("magic", 4)
    for row in raw["observations"]:
        row["item_level"] = 62
    cache.remember(spec, raw, {})
    tighter = dict(spec, stats=["25% increased Movement Speed"], min_item_level=62)
    assert cache.recover(tighter, limit)["price"]["median"] == 4
    assert cache.recover(dict(tighter, min_item_level=63), limit) == limit
    assert cache.recover(dict(tighter, stats=["25% increased Attack Speed"]), limit) == limit


def test_broken_cache_is_not_a_price(monkeypatch, tmp_path):
    from app import craft_cache as cache
    monkeypatch.setattr(trade_price, "STATE_PATH", tmp_path / "state.json")
    cache._path().write_bytes(b"not a database")
    spec = dict(base_type="Rough Greaves", rarity="magic")
    limit = dict(error="rate_limited", retry_after_seconds=10, league="Test")
    cache.remember(spec, sample("magic", 4), {})
    assert cache.recover(spec, limit) == limit


def test_unique_for_special_craft_requires_same_name_and_corruption(monkeypatch, tmp_path):
    from app import craft_cache as cache
    monkeypatch.setattr(trade_price, "STATE_PATH", tmp_path / "state.json")
    spec = dict(item_name="Unique Greaves", rarity="unique", corrupted=False)
    limit = dict(error="rate_limited", retry_after_seconds=21, league="Test")
    cache.remember(spec, sample("rare", 6), {})
    assert cache.recover(spec, limit)["price"]["median"] == 6
    assert cache.recover(dict(spec, item_name="Different"), limit) == limit
    assert cache.recover(dict(spec, corrupted=True), limit) == limit
