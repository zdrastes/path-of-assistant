import asyncio

import pytest

from app import equipment_preview as ep
from app.item_equipment import equipment_search, offer_measures
from app.item_parser import parse_single_item
from app.item_sale import sale_search, similar_searches


def chest():
    item = dict(ok=True, rarity="RARE", type="Body Armour", base_name="Revered Vestments",
                base_implicit="Immune to Curses")
    parsed = parse_single_item("""Item Class: Body Armours
Rarity: Rare
Test
Revered Vestments
--------
Armour: 487 (augmented)
Energy Shield: 140 (augmented)
--------
Sockets: S S
--------
Item Level: 65
--------
Immune to Curses
--------
+20% to Fire Resistance
+15% to Cold Resistance
+28 to maximum Life""")
    return item, parsed


def test_chest_requires_actual_performance_not_local_mods_or_name():
    item, parsed = chest()
    spec = equipment_search({"category":"Body Armours", "stats":[
        "27% increased Armour and Energy Shield", "+103 to Armour", "+31 to maximum Energy Shield",
        "+25 to maximum Life", "+18% to Fire Resistance"]}, item, parsed)
    assert "base_type" not in spec
    assert (spec["min_armour"], spec["min_energy_shield"], spec["min_total_augment_sockets"]) == (438, 126, 2)
    assert spec["stats"] == ["+31% total Elemental Resistance", "+25 to maximum Life"]
    assert spec["required_stats"] == ["Immune to Curses (implicit)"]
    assert all(v["stats"][0] == spec["stats"][0] and v["required_stats"] == spec["required_stats"]
               for v in similar_searches(spec))
    parsed["mods"].remove("Immune to Curses")
    assert "required_stats" not in sale_search(item, parsed, {"fits": [], "mods": []})


def test_totals_include_implicit_rune_and_fracture_but_not_conditional_or_chaos():
    assert offer_measures(dict(extended={"es":123}, sockets=[{}, {}],
                               implicitMods=["+10% to all Elemental Resistances"],
                               explicitMods=["+20% to Cold and Chaos Resistances"],
                               fracturedMods=["+7% to Lightning Resistance"],
                               runeMods=["+18% to Fire Resistance", "Bonded: +15% to Fire Resistance"])) == {
        "energy_shield":123, "sockets":2, "elemental_res":75, "chaos_res":20}


def test_weapon_total_dps_and_sockets_survive_search():
    spec = sale_search({"ok":True, "weapon":True, "rarity":"RARE"},
                       {"item_class":"Bows", "rarity":"Rare", "sockets":2,
                        "dps":{"physical_dps":100, "elemental_dps":200, "total_dps":300}})
    assert spec["min_dps"] == 270 and spec["min_total_augment_sockets"] == 2


def test_rune_margin_requires_three_matching_listings_and_live_quotes(monkeypatch):
    item, parsed = chest()
    spec = sale_search(item, parsed, {"fits": [], "mods": []})
    monkeypatch.setattr(ep, "_runes", lambda kind: [
        ("Greater Desert Rune", "+18% to Fire Resistance", 30),
        ("Greater Storm Rune", "+18% to Lightning Resistance", 30)])
    monkeypatch.setattr(ep, "_forge", lambda base: {"base":"Runeforged " + base, "changes":{"armour":[257,193]}})
    monkeypatch.setattr(ep, "_link", lambda spec, league: str(spec))
    market = {"plans":{"market":{"amount":2, "currency":"exalted"}}}
    rows = [dict(amount=n, currency="regal", base="Other", equipment=dict(armour=500, elemental_res=res))
            for n,res in [(2,35), (7,55), (8,53), (9,60)]]
    raw = {"observations":rows, "league":"Test"}
    sale = {"market":market, "_basis":(raw, {"regal":.5}, item, parsed, spec)}
    quotes = {"greater-storm-rune":("regal", 1), "greater-desert-rune":("exalted", 2)}
    view = ep.preview(item, parsed, sale, quotes)
    assert view["medians"]["armour"] == 500 and view["alternative"]["price"] == 1
    assert "min_armour" not in view["forge"]["url"]
    rune = view["rune"]
    assert "+53% total Elemental Resistance" in rune["url"] and "+31%" not in rune["url"]
    assert rune["name"] == "Greater Storm Rune" and rune["break_even"] == 2.5
    assert rune["margin"] == 1.5 and rune["count"] == 3
    assert "margin" not in ep.preview(item, parsed, sale, {})["rune"]
    for field in ("similar", "saved_age", "reference_count"):
        market[field] = 1
        assert "margin" not in ep.preview(item, parsed, sale, quotes)["rune"]
        del market[field]
    rows.pop()
    assert "margin" not in ep.preview(item, parsed, sale, quotes)["rune"]
    parsed["empty_sockets"] = 0
    assert "rune" not in ep.preview(item, parsed, sale, quotes)


@pytest.mark.parametrize("flag", ["corrupted", "mirrored", "unidentified"])
def test_locked_item_never_promises_upgrades(flag):
    item, parsed = chest()
    parsed["properties"] = {flag:True}
    result = ep.preview(item, parsed, {}, {})
    assert "rune" not in result and "forge" not in result


def test_optional_quotes_do_not_block_or_cross_leagues(monkeypatch):
    from app import main, craft_replace
    import threading
    started, release = threading.Event(), threading.Event()

    def prices(league, group):
        started.set()
        release.wait(2)
        return {"greater-storm-rune": ("exalted", 1)}

    async def lookup(*args, **kwargs):
        assert await asyncio.to_thread(started.wait, 1)
        return {"market":{"league":"Test"}}

    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "cached_league", lambda: "Other")
    monkeypatch.setattr(main, "_sale_market_lookup", lookup)
    monkeypatch.setattr(craft_replace, "_prices", prices)
    monkeypatch.setattr(ep, "preview", lambda item, parsed, sale, quotes: {"quotes":quotes})

    async def check():
        try:
            result = await asyncio.wait_for(main._sale_market(*chest(), None, None), 1)
            assert result["equipment"]["quotes"] == {}
        finally:
            release.set()
        result = await main._sale_market(*chest(), None, None)
        assert result["equipment"]["quotes"] == {}
    asyncio.run(check())
