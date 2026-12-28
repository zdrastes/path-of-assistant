import asyncio

import pytest

from app import craft_profit as cp, craft_simulator as sim
from app.craft_plan import CraftSpec
from app.pob_engine import PobEngine


def mod(key, side="Prefix", level=1):
    return dict(id=key, type=side, group=key, level=level, affix=key, lines=[f"+(10-20) to {key}"])


def test_weighted_draws_share_groups_and_respect_stage_limits():
    entries = [(mod("A"), "A", 2), (mod("B"), "A", 1), (mod("C", "Suffix"), "C", 1)]
    roll = sim.draw(entries, 0, 0, [(1, "")])
    assert roll == pytest.approx({"A": .5, "B": .25, "C": .25})
    pair = sim.draw(entries, 0, 0, [(1, ""), (1, "")])
    assert pair == pytest.approx({"A": 2/3, "B": 1/3, "C": 1})
    assert sim.draw(entries, 0, 0, [(3, "s")])["C"] == 1
    assert not any(sim.draw(entries, 3, 0, [(3, "p")]).values())


def test_alchemy_distribution_all_tiers_count_once():
    entries = [(mod(str(i), "Prefix" if i < 4 else "Suffix"), str(i), i + 1) for i in range(8)]
    all_hits = sim.draw(entries, 0, 0, [(3, "")] * 4)
    assert sum(all_hits.values()) == pytest.approx(4)
    assert all(0 < chance < 1 for chance in all_hits.values())


def test_charm_text_no_rare_methods_no_fake_weights(monkeypatch):
    raw = "Класс предмета: Обереги\nРедкость: Обычный\nОберег с сапфиром\n--------\nДлится 4 секунды\nУровень предмета: 60\nОсквернено"
    assert "Длится" not in cp._charm_copy(raw)
    assert "Осквернено" in cp._charm_copy(raw)
    item = dict(ok=True, rarity="NORMAL", type="Charm", base_name="Test Charm",
                explicits=[], mods=[mod("Life"), mod("Mana", "Suffix"), mod("Special", level=80)])
    parsed = {"item_level": 60}
    monkeypatch.setattr(cp, "inspect_item", lambda _: (item, parsed, None, {"status": "base"}))

    async def run():
        return [e async for e in cp.profit_plan(CraftSpec(mode="profit", item=raw),
                                                  lambda *_: asyncio.sleep(0, result={}))]

    card = asyncio.run(run())[0]["craft_result"]
    result = card["simulator"]
    assert card["action"] == "hold" and len(result["goals"]) == 2
    assert [m["units"] for m in result["methods"]] == [["transmute"], ["transmute", "aug"]]
    assert all(p is None for g in result["goals"] for _, p in g["paths"])
    assert sim.simulate({**item, "craft_locked": True}, parsed, None, False) is None


def test_belt_plural_only_for_real_implicit(monkeypatch):
    engine = PobEngine()
    result = dict(ok=True, rarity="MAGIC", type="Belt", base_name="Heavy Belt", mods=[mod("Armour")],
                  base_implicit="Has (1-3) Charm Slot\n(20-30)% increased Stun Threshold",
                  explicits=["Has 2 Charm Slots", "30% increased Stun Threshold", "+86 to Armour", "+170 to Stun Threshold"])
    monkeypatch.setattr(engine, "available", lambda: True)
    monkeypatch.setattr(engine, "_ensure_started", lambda: None)
    monkeypatch.setattr(engine, "_request", lambda *_: result.copy())
    assert engine.item_mods("Rarity: Magic\nHeavy Belt")["explicits"] == ["+86 to Armour", "+170 to Stun Threshold"]
    result["base_implicit"] = None
    assert engine.item_mods("Rarity: Magic\nHeavy Belt")["explicits"] == result["explicits"]


def test_essence_is_deterministic_only_for_the_exact_tier(monkeypatch):
    life = dict(mod("Life"), essences=["Essence of the Body"])
    item = dict(rarity="MAGIC", type="Belt", mods=[life, mod("Dex", "Suffix")])
    monkeypatch.setattr(sim, "_pool", lambda *_: ([(life, "a", 1), (item["mods"][1], "b", 3)], 1, 1, True, False))
    result = sim.simulate(item, {"item_level": 60}, {}, False)
    method = next(i for i, m in enumerate(result["methods"]) if m["units"] == ["essence-of-the-body"])
    assert [method, 1.] in result["goals"][0]["paths"]
    assert method not in dict(result["goals"][1]["paths"])
    assert not any(m["units"] == ["aug"] for m in result["methods"])


def test_timed_sales_are_required_for_miss_scenario_and_same_base_quotes_for_profit():
    item = dict(base_name="A", explicits=[])
    def receipt(k, price):
        return dict(league="L", profile=dict(base="a", rarity="magic", rolls={k: 15}),
                    outcome=True, sold=True, amount=price, currency="regal")
    records = [receipt("+# to life", 10) for _ in range(3)] + [receipt("+# to mana", 2) for _ in range(3)]
    sale = {"_basis": ({"league": "L"}, {"regal": .5, "transmute": .1}),
            "market": {"league": "L", "plans": {"market": {"amount": 1, "currency": "exalted"}}},
            "_merchant": records}

    def calculate():
        result = dict(methods=[dict(units=["transmute"], complete=True, destructive=False)],
                      goals=[dict(mod=mod("Life"), paths=[[0, .1]])])
        sim.finish(result, {"price": "1 exalted"}, item, sale, ("", {}))
        return result

    assert calculate()["opportunity"]["ev"] == pytest.approx(.3)
    records[-1]["outcome"] = None
    assert "opportunity" not in calculate()
    peers = [dict(base="A", explicit_lines=1, rolls={"+# to life": 15}, amount=15, currency="exalted") for _ in range(3)]
    sale["_craft_peers"] = {"magic": {"league": "L", "observations": peers}}
    assert calculate()["preferred"]["ev"] == pytest.approx(.4)
    peers[0]["base"] = "B"
    assert "preferred" not in calculate()


def test_no_vendor_for_missing_demand_high_value_or_strong_rolls():
    tier = dict(chance="low", trials=4, wins=0, stronger=5)
    sale = dict(decision="skip", market={}, outlook=dict(tiers=dict(market=tier), sample=14, reason="past", rates=dict(regal=.5)))
    def action(amount, good=False, data=sale):
        card = {"action": "list", "simulator": {"base": amount}}
        sim.advice(card, data, dict(mods=[dict(good=good, tier=3)]))
        return card["action"]
    assert action(.5) == "vendor"
    assert action(.5, True) == "hold"
    assert action(5) == "hold"
    assert action(.5, data={}) != "vendor"
