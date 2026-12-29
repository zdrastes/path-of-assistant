"""Regression cases for native attack skills and cheap currency walls."""
import pytest

from app.item_equipment import equipment_search, implicits
from app.item_sale import sale_search, sale_snapshot
from app.item_parser import parse_single_item
from app.sale_market import estimate
from app.tools.trade import split_mod_suffix
from app.tools.trade_price import summarize_listings


@pytest.mark.parametrize("category,base,skill", [
    ("Spears", "Striking Spear", "Spear Throw"),
    ("Tower Shields", "Phalanx Tower Shield", "Raise Shield"),
    ("Crest Shields", "Seer Crest Shield", "Raise Shield"),
])
def test_native_skill_keeps_gear_filters(category, base, skill):
    grant = "Grants Skill: " + skill
    weapon = category == "Spears"
    props = "Physical Damage: 70-110\nAttacks per Second: 1.50" if weapon else "Armour: 340\nBlock Chance: 24%"
    parsed = parse_single_item(f"""Item Class: {category}
Rarity: Rare
Test Item
{base}
--------
{props}
--------
Sockets: S
--------
Item Level: 66
--------
{grant}
--------
+72 to maximum Life""")
    item = dict(ok=True, rarity="RARE", base_implicit=grant, weapon=weapon)
    spec = sale_search(item, parsed)
    assert not spec.get("required_stats")
    assert spec["category"] == category and spec["min_total_augment_sockets"] == 1
    assert spec["min_pdps" if weapon else "min_armour"] == (121 if weapon else 306)
    assert not implicits(item, parsed)


def test_typed_skill_and_genuine_implicit_are_preserved():
    parsed = dict(item_class="Wands", rarity="Rare", implicits=[
        "Grants Skill: Level 13 Spark", "Immune to Curses", "Grants Skill if in off hand: Raise Shield"])
    spec = equipment_search({"category":"Wands"}, {}, parsed)
    assert [split_mod_suffix(s) for s in spec["required_stats"]] == [
        ("Grants Skill: Level 13 Spark", "skill"), ("Immune to Curses", "implicit")]


def _offers(prices, partial=False):
    return summarize_listings([{"listing":{"price":{"amount":n,"currency":u},
                                           "account":{"name":str(i)}}}
                               for i,(n,u) in enumerate(prices)], 10000, partial=partial)


def test_mixed_floor_requires_repeated_real_quotes_and_no_forecast():
    prices = [(1,"aug")]*2 + [(1,"transmute")]*4 + [(2,"transmute"),(3,"transmute")] + [(1,"regal")]*11
    rates = {"exalted":1, "aug":.27, "transmute":.28, "regal":.9}
    raw = _offers(prices)
    market = estimate(raw, rates)
    assert market["reference_count"] == 11
    assert {k:(q["amount"],q["currency"]) for k,q in market["plans"].items()} == {
        "quick":(1,"transmute"), "market":(1,"regal")}
    snap = sale_snapshot(dict(decision="list", market=market), pending=False)
    assert snap["decision"] == "check" and "outlook" not in snap
    assert market["liquidity"]["level"]=="unknown"
    assert not estimate(_offers(prices,True),rates)["plans"]
    assert not estimate(raw,{})["plans"]
    assert not estimate(raw,{**rates,"regal":100})["plans"]
