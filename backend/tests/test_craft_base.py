import asyncio

import pytest

from app import craft_profit as cp
from app.craft_base import base_goals, base_report
from app.craft_plan import CraftSpec
from app.item_sale import craft_potential, sale_search
from app.tools.trade_price import summarize_listings


def facts():
    item = dict(ok=True, rarity="NORMAL", type="Boots", explicits=[], mods=[
        dict(lines=[line], group=str(i), type="Prefix", level=level)
        for i, (line, level) in enumerate([("25% increased Movement Speed", 60),
                                           ("35% increased Movement Speed", 82),
                                           ("+(80-89) to maximum Life", 55)])])
    parsed = dict(base_type="Rough Greaves", item_level=75, rarity="Normal", properties={})
    return item, parsed, None, craft_potential(item, parsed, None)


def starting():
    item, parsed, *_ = facts()
    return {"market": {"plans": {"market": {"amount": 2, "currency": "regal"}}},
            "_basis": ({"league": "Test"}, {"regal": .5, "transmute": .25, "alch": 1.5},
                       item, parsed, sale_search(item, parsed))}


def offers(rare=False):
    lines = ["25% increased Movement Speed"]
    if rare:
        lines += ["+85 to maximum Life", "+14 to Strength", "+20 to Armour"]
    raw = summarize_listings([{"item": {"explicitMods": lines},
                               "listing": {"price": {"currency": "exalted", "amount": 6 if rare else 2}}}] * 6, 6)
    return {**raw, "league": "Test"}


def test_normal_search_and_restrictions():
    item, parsed, _, space = facts()
    assert space == {"status": "base"}
    assert sale_search(item, parsed) == dict(base_type="Rough Greaves", min_item_level=75,
                                             corrupted=False, rarity="normal")
    for flag in ("corrupted", "mirrored", "unidentified"):
        assert craft_potential(item, dict(parsed, properties={flag: True}), None)["status"] != "base"
    assert craft_potential(dict(item, craft_locked=True), parsed, None)["status"] == "locked"
    assert not sale_search(item, dict(parsed, item_level=None))


def test_limit_still_shows_whole_break_even_without_inventing_asks():
    async def limited(spec):
        return {"error": "rate_limited"}

    goals = base_goals(cp.targets(facts()[0], 75, dict(prefixes=1, suffixes=1)))
    result = asyncio.run(base_report(starting(), goals, limited, True))
    assert "Лимит запросов" in result and "продажа от 3 regal" in result
    assert "продажа от 3 exalted" in result and "по 6 объявлениям" not in result


def test_alt_q_checks_both_routes_and_deducts_base_and_orb(monkeypatch):
    monkeypatch.setattr(cp, "inspect_item", lambda _: facts())
    calls = []

    async def run():
        both = asyncio.Event()

        async def market(*args):
            return starting()

        async def check(spec):
            calls.append(spec)
            if len(calls) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 1)
            return offers(spec["rarity"] == "rare")

        monkeypatch.setattr(cp, "price_check", check)
        return [e async for e in cp.profit_plan(CraftSpec(mode="profit", language="ru", item="item"), market)]
    events = asyncio.run(run())
    assert events[-1]["type"] == "done"
    text = "".join(e.get("text", "") for e in events)
    assert "Сфера алхимии, +3.5 ex" in text and "+0.75 ex" in text and "41.7%" in text
    assert "35%" not in text and "25%" in text
    assert any(s["text"] == "#% increased movement speed" and s["min"] == 25 for s in calls[0]["stats"])
    card = events[-2]["craft_result"]
    assert card["action"] == "list" and card["price"] == "2 regal"  # No verified weights.
    assert {s["rarity"]: s["min_matches"] for s in calls} == {"magic": 1, "rare": 2}
    assert all(s["min_item_level"] == 75 and s["league"] == "Test" and not s["corrupted"] for s in calls)


@pytest.mark.parametrize("problem", ["no_base", "disabled", "partial", "wrong_league", "wrong_lines", "too_high"])
def test_no_speculative_margin(problem):
    sale = starting()
    if problem == "no_base":
        sale["market"] = {}
    if problem == "disabled":
        sale = {"market": {"error": "price_check_disabled"}}

    async def check(spec):
        assert problem != "disabled"
        raw = offers(spec["rarity"] == "rare")
        if problem == "partial":
            raw["reliability"]["partial"] = True
        if problem == "wrong_league":
            raw["league"] = "Other"
        for row in raw["observations"]:
            if problem == "wrong_lines":
                row["explicit_lines"] = 2
            if problem == "too_high":
                row["rolls"]["#% increased movement speed"] = 35
        return raw

    goals = base_goals(cp.targets(facts()[0], 75, dict(prefixes=1, suffixes=1)))
    text = asyncio.run(base_report(sale, goals, check, True))
    assert "Окупаемость не подтверждена" in text and "После вычета" not in text
    assert "Сфера превращения" in text and "Сфера алхимии" in text
