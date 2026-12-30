from types import SimpleNamespace
import asyncio

import pytest

from app import craft_profit, craft_simulator


def setup_case():
    item = dict(base_name="Voltaic Staff", rarity="NORMAL", explicits=[])
    sale = dict(market=dict(league="L", plans={"market": dict(amount=1, currency="exalted")}),
                _basis=({"league": "L"}, {"transmute": 1, "aug": .5}, item, {}, {"category": "Staves"}))
    sim = dict(example=dict(goal=0, method=0), goals=[dict(mod=dict(lines=["+4 to Level of all Lightning Spell Skills"]),
               paths=[[0, .002], [1, .004]])], methods=[dict(units=u, complete=False, destructive=False)
               for u in [["transmute"], ["transmute", "aug"]]])
    return item, sale, sim


def asks(extra=False, price=1500):
    rolls = {"+# to level of all lightning spell skills": 4}
    if extra:
        rolls["+# to maximum mana"] = 20
    return [dict(base="Voltaic Staff", explicit_lines=len(rolls), rolls=rolls.copy(),
                 amount=price, currency="exalted") for _ in range(3)]


def test_targeted_query_and_small_chance_profit(monkeypatch):
    item, sale, sim = setup_case()
    async def price(spec):
        assert spec["stats"] == [dict(text="+# to level of all lightning spell skills", type="explicit", min=4, max=4)]
        assert spec["rarity"] == "magic" and spec["base_type"] == item["base_name"]
        return dict(league="L", observations=asks() + asks(True))
    monkeypatch.setattr(craft_profit, "price_check", price)
    asyncio.run(craft_profit.search_target(item, sale, sim))
    # Every item here is expensive because the search required +4 levels.
    # Incidental mana cannot be priced like +4 levels at a much higher hit chance.
    sim["goals"].append(dict(mod=dict(lines=["+20 to maximum Mana"]), paths=[[1, .2]]))
    card = dict(price="1 exalted", action="list")
    craft_simulator.finish(sim, card, item, sale, ("", {}), SimpleNamespace(estimates=2, missing=0))
    # +4 levels alone cannot justify the proceeds of +4 AND mana.
    assert sim["preferred"]["method"] == 0
    assert sim["preferred"]["goal"] == 0
    assert sim["preferred"]["estimated"]
    assert [r["ev"] for r in sim["ranked"]] == pytest.approx([1])
    assert card["action"] == "craft"


@pytest.mark.parametrize("reason", ["missing", "base", "tier", "too_few", "league", "loss"])
def test_no_false_margin(reason):
    item, sale, sim = setup_case()
    offers = asks(price=10 if reason == "loss" else 1500)
    if reason == "base":
        offers[0]["base"] = "Other"
    if reason == "tier":
        offers[0]["rolls"] = {"+# to level of all lightning spell skills": 3}
    if reason == "too_few":
        offers.pop()
    data = dict(league="L" if reason != "league" else "Other", observations=offers)
    sale["_craft_peers"] = {"magic": data}
    sale["_focus"] = ("magic", data)
    craft_simulator.finish(sim, dict(price="1 exalted"), item, sale, ("", {}),
                           SimpleNamespace(estimates=2, missing=int(reason == "missing")))
    assert "preferred" not in sim
    if reason == "loss":
        assert sim["ranked"][0]["ev"] < 0


def test_rare_keeps_dps_and_original_stats(monkeypatch):
    item, sale, sim = setup_case()
    item.update(rarity="RARE", base_name="Lead Trap", explicits=["+15 to Strength"])
    sale["_basis"][-1].update(category="Traps", min_pdps=111, stats=[{"text": "+# to strength", "min": 14}], min_matches=1)
    sim["methods"][0].update(units=["exalted"], complete=True)
    sim["goals"][0]["mod"]["lines"] = ["+4 to Level of all Trap Skills"]
    async def price(spec):
        assert spec["min_pdps"] == 111 and spec["rarity"] == "rare" and "min_matches" not in spec
        assert spec["required_stats"][0]["min"] == 14 and spec["stats"][0]["min"] == 4
        return dict(league="L", observations=[dict(base="Lead Trap", explicit_lines=2,
                    rolls={"+# to strength": 15, "+# to level of all trap skills": 4},
                    amount=1500, currency="exalted") for _ in range(3)])
    monkeypatch.setattr(craft_profit, "price_check", price)
    asyncio.run(craft_profit.search_target(item, sale, sim))
    craft_simulator.finish(sim, dict(price="1 exalted"), item, sale, ("", {}))
    assert sim["preferred"]["ev"] == pytest.approx(1)


def test_two_required_alchemy_mods_are_not_a_single_hit():
    item, sale, sim = setup_case()
    sale["_basis"][1]["alch"] = 1
    sim["methods"] = [dict(units=["alch"], complete=True, destructive=False)]
    sim["goals"][0]["paths"] = [[0, .1]]
    offers = asks(True)
    for row in offers:
        row["rolls"].update({"#% increased cast speed": 33, "+# to strength": 10})
        row["explicit_lines"] = 4
    sale["_craft_peers"] = {"rare": dict(league="L", observations=offers)}
    craft_simulator.finish(sim, dict(price="1 exalted"), item, sale, ("", {}))
    assert "preferred" not in sim
