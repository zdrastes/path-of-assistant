import asyncio

import pytest

from app import craft_profit as cp
from app.craft_plan import CraftSpec


def test_resale_uses_reachable_rolls_material_cost_and_same_currency():
    pool = {"# life": [(21, 40, "Prefix")], "# mana": [(10, 20, "Prefix")]}
    rows = [{"amount": 5, "currency": "exalted", "rolls": {"# life": n}} for n in (22, 23, 24, 25)]
    controls = [{"amount": 4, "currency": "regal", "rolls": {"# armour": 5}}] * 3
    rates = {"regal": 0.5, "exalted": 1}
    options = cp.compare(pool, rows + controls, rates, 1, 1)
    assert len(options) == 1
    assert options[0]["roll"] == 23 and options[0]["net"] == 2
    assert options[0]["needed"] == pytest.approx(100 / 3)
    assert not cp.compare(pool, rows[:2] + controls, rates, 1, 1)
    assert not cp.compare(pool, rows + controls, {"exalted": 1}, 1, 1)
    assert options[0]["before"] == 2
    loss = cp.compare(pool, rows + controls, rates, 5, 1)[0]
    result = cp.report(5, [dict(loss, unit="exalted", alternatives=[])], True)
    assert "Не крафтить" in result and "используйте" not in result


@pytest.mark.parametrize("status", ["locked", "full", "unknown", "unique"])
def test_locked_item_never_spends_requests(monkeypatch, status):
    monkeypatch.setattr(cp, "inspect_item", lambda raw: (
        {"rarity": "RARE"}, {"item_level": 80}, None, {"status": status}))

    async def run():
        return [event async for event in cp.profit_plan(
            CraftSpec(mode="profit", language="ru", item="item"), lambda *_: pytest.fail("unexpected market"))]
    events = asyncio.run(run())
    assert "Обычное добавление" in events[0]["text"] and events[-1]["type"] == "done"


def test_ai_and_market_start_together_and_no_guessed_price(monkeypatch):
    monkeypatch.setattr(cp, "inspect_item", lambda raw: (
        {"rarity": "RARE"}, {"item_level": 80}, None, {"status": "check"}))

    async def run():
        ready = asyncio.Event()

        async def ai(*args):
            ready.set()
            return {"explanation": "Useful to casters"}

        async def market(*args):
            await asyncio.wait_for(ready.wait(), 2)
            return {}

        monkeypatch.setattr(cp, "ai_advice", ai)
        return [event async for event in cp.profit_plan(CraftSpec(mode="profit", item="item"), market)]
    events = asyncio.run(run())
    assert "No reliable" in events[0]["text"]
    assert "Useful to casters" in events[1]["text"]
    assert events[-1]["type"] == "done"
