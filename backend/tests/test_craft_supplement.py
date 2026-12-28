import asyncio
import json

import pytest

from app import craft_odds as odds
from app.craft_base import base_report, decision_card
from app.craft_profit import targets


@pytest.fixture
def local(tmp_path, monkeypatch):
    file = tmp_path / "weights.json"
    monkeypatch.setattr(odds, "LOCAL_WEIGHTS", file)
    odds._supplement.cache_clear()
    yield file
    odds._supplement.cache_clear()


def test_local_pool_uses_verified_ranges_and_excludes_genesis_only(local):
    local.write_text(json.dumps({"schema": 1, "bases": {"Test Ring": "Rings:all"},
                                 "classes": {"Rings:all": [
                                     ["p", "Stout", 1, "Life", 750, False, [[10, 19]]],
                                     ["p", "Stout", 1, "Mana", 50, False, [[1, 5]]],
                                     ["s", "of Test", 8, "Suffix", 250, False, []],
                                     ["s", "Unknown", 3, "Suffix", 1, False, []],
                                 ]}}))
    item = dict(explicits=[], mods=[
        dict(type="Prefix", group="Life", affix="Stout", level=1, lines=["+(10-19) to maximum Life"]),
        dict(type="Suffix", group="Res", affix="of Test", level=8, lines=["+10% to Fire Resistance"]),
        dict(type="Prefix", group="Other", affix="Other", level=2, lines=["10% increased Spell Damage"],
             genesis_only=True)])
    parsed = dict(base_type="Test Ring", item_level=60)
    pool = odds.craft_pool(item, parsed)
    assert pool.supplemental and pool.complete and len(pool.rolls) == 2
    assert pool.chance({"+# to maximum life": [(10, 19)]}, "transmute") == .75
    assert "#% increased spell damage" not in targets(item, 60, dict(prefixes=1, suffixes=1))
    item["mods"][-1]["genesis_only"] = False
    partial = odds.craft_pool(item, parsed)
    assert not partial.complete and partial.missing == 1


def test_bad_file_preserves_bundled_fallback(local):
    local.write_text("invalid")
    assert odds._supplement() == ({}, {})
    assert odds._tables()[0].get("Prismatic Ring")


def test_no_advice_to_spend_on_partial_weights_or_below_floor():
    market = dict(plans={"market": dict(amount=1, currency="exalted")})
    data = {"market": market, "_basis": (None, {"regal": .9})}
    pool = odds.Pool((("p", "Life", 100, "life", 1, 1),), 0, frozenset(), 0, 0, True, 1)
    assert decision_card(data, pool, [{"ev": 10}], True)["action"] == "list"
    data["_basis"][1]["regal"] = 1.1
    assert decision_card(data, pool, [{"ev": 10}], True)["action"] == "hold"


def test_recommendation_survives_a_rate_limited_second_route():
    async def limited(spec):
        return {"error": "rate_limited", "retry_after_seconds": 39}
    sale = {"market": {"plans": {"market": {"amount": 1, "currency": "regal"}}},
            "_basis": ({"league": "test"}, {"regal": .9, "transmute": .25, "alch": 1.2}, {}, {}, {})}
    card = {}
    asyncio.run(base_report(sale, {"life": [(1, 1)], "mana": [(1, 1)]}, limited, True, card=card))
    assert card["action"] == "list" and card["price"] == "1 regal"
    assert card["retry"] == 39 and all(r["issue"] == "rate_limited" for r in card["routes"])
