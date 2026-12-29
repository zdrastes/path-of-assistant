import asyncio
import time

import pytest

from app import abyss_preview as abyss, price_desk as desk, reward_prices


def test_search_modes_keep_sockets_and_implicit():
    item = {"explicits": ["+100 to maximum Life"]}
    parsed = dict(defences={"armour":500}, resistances={"total_elemental_res":35}, sockets=2)
    spec = dict(category="Body Armours", rarity="rare", required_stats=["Immune to Curses (implicit)"],
                stats=["+90 to maximum Life","+31% total Elemental Resistance"], min_armour=450,
                min_total_augment_sockets=2)
    options = desk.controls(item, parsed, spec)
    ctx = dict(spec=spec, options=options, base="Test")

    def query(mode, selected=None):
        return desk.variant(ctx, desk.Refine(token="t", mode=mode, base=mode=="exact",
                            selected=list(range(len(options))) if selected is None else selected))

    assert query("quick") == spec
    exact = query("exact")
    assert exact["min_armour"] == 500 and exact["base_type"] == "Test"
    assert exact["stats"] == ["+100 to maximum Life", "+35% total Elemental Resistance"]
    wide = query("wide")
    assert wide["min_armour"] == 400 and wide["min_total_augment_sockets"] == 2
    assert wide["stats"] == ["+80 to maximum Life", "+28% total Elemental Resistance"]
    assert query("wide", [])["required_stats"] == spec["required_stats"]
    with pytest.raises(ValueError):
        query("wide", [-1])


def test_candidate_requires_fresh_comparable_offers():
    rows = [dict(base="Plate", listed=int(time.time()), amount=n, currency="exalted",
                 equipment={"armour":500}) for n in (10,12,11,13,6)]
    raw = dict(observations=rows, reliability={"sellers":5})

    def first(**overrides):
        return desk.compare({**raw, **overrides}, {}, {"own":{"armour":500}}, {"min_armour":450})[0]

    assert first()["reference"] == 10 and first()["peers"] == 4
    assert "reference" not in first(reliability={"sellers":5,"partial":True})
    assert "reference" not in first(saved_age=10)
    assert "reference" not in first(similar=True)
    rows[0]["equipment"]["armour"] = 200
    assert "reference" not in first()
    rows[0]["equipment"]["armour"] = 500
    rows[0]["listed"] -= 86401
    assert "reference" not in first()


def test_desecration_costs_and_locked_item(monkeypatch):
    item = dict(ok=True, rarity="RARE", type="Body Armour", base_name="Plate",
                explicits=["+28 to maximum Life","+25% to Fire Resistance (desecrated)"],
                mods=[dict(type="Prefix", affix="Healthy", group="Life", level=1, lines=["+(21-30) to maximum Life"])])
    parsed = dict(item_level=65)
    abyss.mark(item["explicits"][1], parsed)
    monkeypatch.setattr(abyss, "_tiers", lambda _: [
        ("Life","prefix",5,100,"Life",False), ("A","suffix",45,10,"target",True),
        ("B","prefix",5,20,"other",False), ("C","suffix",70,500,"too high",True)])
    rates = {"preserved-rib":1,"omen-of-light":2,"annul":3,"omen-of-abyssal-echoes":4}
    sale = {"market":{"league":"L"}}
    data = abyss.preview(item, parsed, sale, ("L",rates), False)
    assert data["reset"] == ["+25% to Fire Resistance"]
    assert len(data["mods"]) == len(data["goals"]) == 1
    assert [r["cost"] for r in data["routes"]] == [6,10,None,None]
    assert [r["weights"] for r in data["routes"]] == [30,30,10,10]
    assert abyss.preview(item, parsed, sale, ("Wrong", rates), False)["routes"][0]["cost"] is None
    parsed["properties"] = {"corrupted":True}
    assert abyss.preview(item, parsed, sale, ("L",rates), False) is None


def test_localised_listing_matches_english_archive(monkeypatch):
    from app import item_text_table, merchant_learning
    from types import SimpleNamespace
    table = SimpleNamespace(base_types={"кольцо":"Ring"},
                            mod_line=lambda line: {"+83 к броне":"+83 to Armour"}.get(line))
    monkeypatch.setattr(item_text_table, "load_table", lambda lang:table)
    merchant_learning.market_text.cache_clear()
    assert merchant_learning.market_text("Кольцо") == "Ring"
    assert merchant_learning.market_text("+83 к [Armour|броне]", True) == "+83 to Armour"
    merchant_learning.market_text.cache_clear()


def test_disabled_and_expired(monkeypatch):
    monkeypatch.setattr(reward_prices, "price_check_enabled", lambda:False)
    assert asyncio.run(reward_prices.rewards("L", True))["error"] == "disabled"
    req = desk.Refine(token="unknown", selected=[], mode="quick")
    assert asyncio.run(desk.refine(req)) == {"error":"expired"}
