import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import craft_cache, craft_market, main, market_journal as book
from app.build_guide import candidate_fit
from app.craft_odds import Pool
from app.tools.trade_price import range_rolls


def test_reverse_search_prices_only_a_reachable_pair():
    a, b = "+# to maximum life", "+# to strength"
    pool = Pool((("p","life",1,a,10,10), ("s","str",1,b,8,8), ("p","other",2,"other",1,1)),
                0, frozenset(), 0, 0)
    units = ["transmute", "aug"]
    p = craft_market.pair_chance(pool, (a,10,10), (b,8,8), units)
    assert p == pytest.approx(1/4 + 1/4/3)
    assert not craft_market.pair_chance(pool, (a,10,10), ("other",1,1), units)
    sim = dict(methods=[dict(units=units, complete=True, destructive=False)],
               goals=[dict(mod=dict(lines=[line]), paths=[(0,.5)])
                      for line in ("+10 to maximum Life", "+8 to Strength")])
    offers = [dict(rolls={a:10,b:8}, explicit_lines=2, ex=n) for n in (30,32,31)]
    rates = dict(transmute=.2, aug=.3)
    query = dict(corrupted=False,stats=[dict(text=a),dict(text=b)])
    def search(rows, age=0):
        return craft_market.market_routes(sim, {}, pool, [("magic",query,time.time()-age,rows)], rates, 1)
    result, = search(offers)
    assert result["other"] == 1 and result["probability"] == pytest.approx(p)
    assert result["ev"] == pytest.approx(8.5)
    assert not search(offers[:2]) and not search(offers, 22000)
    assert not search([*offers[:2], dict(offers[-1], rolls={a:10,b:9})])


def test_trap_both_ends_required():
    item = dict(explicits=["Adds 17 to 31 Physical Damage"])
    row = dict(rolls={"+# to strength":8}, explicit_lines=2,
               ranges=range_rolls(["Adds 17 to 30 Physical Damage"]))
    assert craft_market.retained(item,row) == row["rolls"]
    row["ranges"] = range_rolls(["Adds 17 to 15 Physical Damage"])
    assert craft_market.retained(item,row) is None


def test_archive_isolated_deduplicated_trends(tmp_path, monkeypatch):
    monkeypatch.setattr(craft_cache,"_path", lambda: tmp_path/"cache.db")
    now = time.time()
    spec = dict(base_type="Ring", rarity="magic", corrupted=False)
    for days in (0,1,3,6.9,8):
        for _ in range(2):
            monkeypatch.setattr(time,"time",lambda: now-days*book.DAY)
            craft_cache.remember(spec,dict(league="A",observed_at=time.time(),
                                          observations=[dict(amount=10 if days else 12, currency="exalted")]*3),{})
    samples = book.load("A","Ring",now)
    assert len(samples) == 4 and not book.load("B","Ring",now)
    assert book.trend(samples,spec)["changes"] == {"1":20,"3":20,"7":20}
    assert not book.trend(samples,dict(spec,rarity="rare"))


def test_confirmed_costs_and_matched_receipts(tmp_path,monkeypatch):
    monkeypatch.setattr(craft_cache,"_path", lambda: tmp_path/"cache.db")
    entry = SimpleNamespace(base="Ring",id="attempt-test",material="aug",ex=.2)
    for _ in range(2):
        costs = book.expenses("A",entry)
    assert len(costs) == 1 and not book.expenses("B")
    now = time.time()
    price = dict(amount=2,currency="regal")
    sale = dict(league="A",base="Ring",sold=now-20,elapsed=30,profile=dict(base="ring",rolls={"a":3}),**price)
    record = dict(base="Ring",at=now-100,roll_key={"a":3},sale=dict(
        market=dict(league="A",plans=dict(market=price)),outlook=dict(tiers=dict(market=dict(chance="high")))))
    result = book.summary("A",[sale,dict(sale,league="B")],[record,record],{"regal":.5},costs,1,now)
    assert result["net"] == .8 and result["timed"] == 1 and result["average"] == 30
    assert result["accuracy"] == dict(price_n=1,error=0,demand_n=1,correct=1)
    assert not book.accuracy([record],"A",0,{"regal":.5},[dict(sale,changed=True)])["price_n"]


def test_economy_local_only(tmp_path,monkeypatch):
    monkeypatch.setattr(craft_cache,"_path",lambda: tmp_path/"cache.db")
    client = TestClient(main.app)
    assert client.get("/api/economy?days=2").status_code == 422
    body = dict(base="Ring",id="attempt-test",league="A",material="regal",ex=1)
    assert client.post("/api/economy/cost",json=body,headers={"origin":"https://other.invalid"}).status_code == 403
    assert client.post("/api/economy/cost",json=body).status_code == 200
    assert client.post("/api/economy/cost",json=dict(body,ex=-1)).status_code == 422


def test_unpriced_step_uses_local_league_without_inventing_a_price(monkeypatch):
    import asyncio
    from app import craft_profit as cp
    from app.craft_plan import CraftSpec
    monkeypatch.setattr(cp, "inspect_item", lambda raw: (
        {"rarity": "RARE", "base_name": "Staff"}, {"item_level": 62}, None, {"status": "check"}))
    monkeypatch.setattr(cp, "ai_advice", lambda *_: asyncio.sleep(0))
    monkeypatch.setattr(main, "cached_league", lambda: "Test")
    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "sale_search", lambda *_: None)
    monkeypatch.setattr(main.overlay_hub.sale_history, "read", lambda: [])
    monkeypatch.setattr(main.merchant.store, "feedback", lambda: [])

    async def run():
        return [e["craft_result"] async for e in cp.profit_plan(
            CraftSpec(mode="profit", item="item"), main._craft_market) if "craft_result" in e]

    card, = asyncio.run(run())
    assert card["league"] == "Test" and not card.get("price")


def test_guide_slot_and_unknowns():
    guide = dict(name="Guide",stages=[dict(slots=dict(ring1=[dict(
        levels=[1,100], wants=["+30 to maximum Life", "+8 to Strength", "unknown example"])]))])
    fit = candidate_fit(guide,{}, "ring1",dict(mods=["+40 to maximum Life"]))
    assert fit["percent"] == 50 and fit["ignored"] == 1
    assert candidate_fit(guide,{}, "ring2",dict(mods=["+40 to maximum Life"])) is None
