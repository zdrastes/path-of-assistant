import asyncio

import pytest

from app import craft_profit as cp
from app.item_sale import craft_potential, sale_search
from app.pob_engine import PobEngine


@pytest.mark.parametrize("line,template,removed", [
    ("Purifies on Killing Blow", "Purifies on Killing Blow", True),
    ("+18 to all Attributes", "+(16-24) to all Attributes", True),
    ("+25 to all Attributes", "+(16-24) to all Attributes", False),
    ("Unexpected modifier", "Purifies on Killing Blow", False),
])
def test_normal_only_discards_verified_base_implicit(monkeypatch, line, template, removed):
    engine = PobEngine()
    result = dict(ok=True, rarity="NORMAL", base_name="Regalia Longsword", base_implicit=template,
                  explicits=[line], mods=[{}])
    monkeypatch.setattr(engine, "available", lambda: True)
    monkeypatch.setattr(engine, "_ensure_started", lambda: None)
    monkeypatch.setattr(engine, "_request", lambda *_: result.copy())
    item = engine.item_mods("Rarity: Normal\nRegalia Longsword высокого качества")
    parsed = dict(base_type="Regalia Longsword высокого качества", rarity="Normal", item_level=59)
    assert sale_search(item, parsed)["base_type"] == "Regalia Longsword"
    assert (craft_potential(item, parsed, None)["status"] == "base") == removed
    result["rarity"] = "MAGIC"
    assert engine.item_mods("Rarity: Magic\nRegalia Longsword")["explicits"] == [line]


def test_magic_mace_queries_reachable_rolls_and_compares_before_sample(monkeypatch):
    item = dict(rarity="MAGIC", weapon=True, base_name="Precise Greathammer",
                explicits=["Gain 6 Life per enemy killed"], mods=[
                    dict(group="damage", level=46, type="Prefix", lines=["(85-109)% increased Physical Damage"]),
                    dict(group="speed", level=47, type="Suffix", lines=["(17-19)% increased Attack Speed"]),
                    dict(group="damage", level=80, type="Prefix", lines=["(155-180)% increased Physical Damage"])])
    raw = dict(league="Test", observations=[dict(currency="regal", amount=1, rolls={"pDPS": 108})] * 6)
    plan = dict(currency="regal", amount=1)
    rates = dict(regal=.898089, aug=.2, exalted=1)
    original = dict(category="Two Hand Maces", rarity="magic", min_pdps=98, corrupted=False)
    sale = dict(market=dict(plans=dict(market=plan)), _basis=(raw, rates, item, {}, original))
    calls = []

    async def lookup(spec):
        calls.append(spec)
        assert spec["base_type"] == "Precise Greathammer"
        assert spec["league"] == "Test" and spec["min_pdps"] == 98
        assert spec["min_matches"] == 1 and all(s["min"] < 155 for s in spec["stats"])
        lines = 6 if spec["rarity"] == "rare" else 2
        return dict(league="Test", observations=[dict(currency="exalted", amount=4, explicit_lines=lines,
                                                     rolls={"#% increased physical damage": 90})] * 4)

    monkeypatch.setattr(cp, "price_check", lookup)
    base, routes = asyncio.run(cp.estimate_routes(item, {"item_level": 59}, dict(prefixes=1, suffixes=0), sale))
    assert len(calls) == 2 and "stats" not in original
    assert {q["rarity"]: len(q["stats"]) for q in calls} == {"magic": 1, "rare": 2}
    assert [r["unit"] for r in routes] == ["aug"]
    assert routes[0]["control"] == 6 and routes[0]["net"] == pytest.approx(4 - .898089 - .2)
    assert "1 regal (≈ 0.898 ex)" in cp.report(base, [], True, plan=plan)
    assert "1 regal (≈ 0.898 ex)" in cp.report(base, routes, True, plan=plan)
