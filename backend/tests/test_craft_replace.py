import asyncio

import pytest

from app import craft_profit as cp, craft_replace as cr
from app.craft_odds import Pool
from app.craft_plan import CraftSpec
from app.pob_engine import PobEngine


def test_base_implicit_not_an_unknown_affix_or_a_roll(monkeypatch):
    engine = PobEngine()
    line = "Gain 1 Reckoning when Hit by an Enemy"
    result = dict(ok=True, rarity="RARE", base_name="Execratus Hammer", base_implicit=line,
                  explicits=[line, "+148 to Accuracy Rating"], mods=[dict(lines=["+(100-160) to Accuracy Rating"])])
    monkeypatch.setattr(engine, "available", lambda: True)
    monkeypatch.setattr(engine, "_ensure_started", lambda: None)
    monkeypatch.setattr(engine, "_request", lambda *_: result.copy())
    assert engine.item_mods("Rarity: Rare\nExecratus Hammer")["explicits"] == ["+148 to Accuracy Rating"]
    assert engine.item_mods("Rarity: Rare\nExecratus Hammer\n(implicit)")["explicits"] == result["explicits"]
    result["mods"].append(dict(lines=[line]))
    assert engine.item_mods("Rarity: Rare\nExecratus Hammer")["explicits"] == result["explicits"]


def facts():
    mods = [dict(type=side, tier=t, tiers=8, good=t < 4, fits=True, lines=[line]) for side, t, line in [
        ("Prefix", 7, "+20 to Accuracy Rating"), ("Prefix", 2, "+90 to maximum Mana"),
        ("Prefix", 3, "+70 to Armour"), ("Suffix", 1, "+30 to Strength"),
        ("Suffix", 2, "+36% to Cold Resistance"), ("Suffix", 8, "+5 to Dexterity")]]
    item = dict(ok=True, rarity="RARE", base_name="Example", type="Body Armour",
                explicits=[m["lines"][0] for m in mods], mods=[])
    return item, {"item_level": 70}, {"mods": mods}, dict(status="full", prefixes=0, suffixes=0)


def test_full_rare_replacement_without_an_exalt_or_extra_trade_query(monkeypatch):
    item, parsed, value, space = facts()
    assert cr.eligible(item, parsed, value, space)
    for flag in ("special_affixes", "rune_mods"):
        assert not cr.eligible(item, {**parsed, flag: True}, value, space)
    assert not cr.eligible({**item, "craft_locked": True}, parsed, value, space)
    assert not cr.eligible({**item, "type": "Jewel"}, parsed, value, space)
    monkeypatch.setattr(cp, "inspect_item", lambda _: (item, parsed, value, space))
    rolls = (("p", "life", 100, "# to maximum life", 80, 90),
             ("p", "other", 100, "", 0, 0), ("s", "speed", 100, "#% increased movement speed", 20, 25))
    monkeypatch.setattr(cp, "craft_pool", lambda *_: Pool(rolls, 0, frozenset(), 3, 3))

    def pool(after, _):
        assert len(after["explicits"]) == 5
        prefix = "+20 to Accuracy Rating" not in after["explicits"]
        return Pool(rolls, 0, frozenset(), 2 if prefix else 3, 3 if prefix else 2)

    monkeypatch.setattr(cr, "craft_pool", pool)
    monkeypatch.setattr(cp, "targets", lambda *args: {"# to maximum life": [(80, 90, "Prefix")],
                                                      "#% increased movement speed": [(20, 25, "Suffix")]})
    rates = {"chaos": 2, "divine": 10, "omen-of-sinistral-erasure": 10}
    monkeypatch.setattr(cr, "materials", lambda: asyncio.sleep(0, result=("L", rates)))
    monkeypatch.setattr(cp, "ai_advice", lambda *_: asyncio.sleep(0))

    async def lookup(*args):
        return dict(market={"plans": {"market": dict(amount=2, currency="exalted")}},
                    _basis=({"league": "L"}, {}, item, parsed, {}))

    async def run():
        return [e async for e in cp.profit_plan(CraftSpec(mode="profit", item="x"), lookup)]

    card = asyncio.run(run())[0]["craft_result"]
    assert not card["routes"] and card["slots"] == dict(prefixes=0, suffixes=0)
    p, s = card["replacements"]
    assert p["remove"] == "+20 to Accuracy Rating" and p["count"] == 3
    assert p["chance"] == pytest.approx(1/6) and p["plain_chance"] == pytest.approx(1/12)
    assert p["cost"] == 12 and p["divines"] == 1.2 and p["minimum"] == "15 exalted / 2 div"
    assert s["chance"] == pytest.approx(1/3) and "cost" not in s and "ev" not in p
    assert "+30 to Strength" in s["risks"] and "keep" not in p


def test_price_requires_preserved_rolls_complete_weights_and_same_league():
    row = dict(key="# life", keep=["+10 Strength"], ranges=[(20, 30)], side="Suffix",
               chance=.2, plain_chance=.1, complete=True)
    offer = dict(base="A", explicit_lines=2, currency="exalted", amount=100, rolls={"# life": 25, "+# strength": 10})
    raw = dict(league="L", observations=[offer.copy() for _ in range(3)])
    sale = {"_basis": (raw, {"chaos": 2})}
    def priced(league="L", **changes):
        return cr.price_scenarios([{**row, **changes}], {"base_name": "A"}, sale, 5,
                                  (league, {"omen-of-dextral-erasure": 6}))[0]
    assert priced()["ev"] == pytest.approx(7)
    assert priced()["plain_ev"] == pytest.approx(3)
    assert "ev" not in priced("Other")
    assert "ev" not in priced(complete=False)
    raw["observations"][0]["base"] = "B"
    assert "ev" not in priced()
    raw["observations"][0] = dict(offer, rolls={"# life": 25})
    assert "ev" not in priced()


def test_omen_rates_convert_primary_and_cache_by_league(monkeypatch):
    calls = []
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"core": {"primary": "divine"}, "lines": [
                {"id": "omen-of-dextral-erasure", "primaryValue": 2.5},
                {"id": "omen-of-sinistral-erasure", "primaryValue": -1}]}

    monkeypatch.setattr(cr, "_cache", {})
    monkeypatch.setattr(cr, "price_check_enabled", lambda: True)
    monkeypatch.setattr(cr, "cached_league", lambda: "L")
    monkeypatch.setattr(cr, "rates_for", lambda _: asyncio.sleep(0, result={"divine": 100}))
    monkeypatch.setattr(cr.httpx, "get", lambda *_, **kw: calls.append(kw["params"]) or Response())
    for _ in range(2):
        assert asyncio.run(cr.materials()) == ("L", {"divine": 100, "omen-of-dextral-erasure": 250})
    assert calls == [{"type": "Ritual", "league": "L"}]
    monkeypatch.setattr(cr, "price_check_enabled", lambda: False)
    assert asyncio.run(cr.materials()) == ("", {})
