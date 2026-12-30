import asyncio
from types import SimpleNamespace

import pytest

from app import craft_review as review, craft_profit, craft_simulator, route_tree
from app.craft_plan import CraftSpec
from app.craft_odds import Pool
from app.sale_market import outcome_price


def test_control_ring_and_no_division_by_zero():
    # 3 ex input, 1 ex orb, 25% chance of an 8 ex output.
    r = review.scenarios(3, 1, .25*8, .25)
    assert r["required"] == pytest.approx(8/3)
    assert r["zero"] == -2 and r["retained"] == .25 and r["half"] == -.875
    assert "required" not in review.scenarios(3, 1, 8, 1)
    assert review.scenarios(3, 1, 2, .25, miss=3)["observed"] == .25
    assert review.scenarios(3, 1, 500, 1.5) is None


def test_actions_for_staff_magic_belt_and_rare_trap():
    for kind, rarity, first, excluded in (
        ("Staff", "NORMAL", "transmute", "aug"),
        ("Belt", "MAGIC", "regal", "transmute"),
        ("Trap", "RARE", "exalted", "regal"),
    ):
        item = dict(type=kind, rarity=rarity)
        sim = dict(methods=[dict(units=[first],cost=.2)])
        card = dict(simulator=sim)
        methods = review.methods(item,dict(item_level=64,empty_sockets=0),dict(status="check"),card,None)
        by_name = {m["name"]:m for m in methods}
        assert by_name[first]["state"]=="available" and by_name[first]["cost"]==.2
        assert by_name[excluded]["state"]=="blocked"
        assert by_name["rune"]["reason"]=="socket"
        assert by_name["forge"]["state"]=="unverified"
        assert by_name["vaal"]["irreversible"]


def test_corrupt_is_specific_and_never_asks_market(monkeypatch):
    facts = (dict(rarity="RARE",type="Trap"), dict(item_level=64,properties=dict(corrupted=True)),
             None, dict(status="locked"))
    monkeypatch.setattr(craft_profit,"inspect_item",lambda _:facts)
    async def run():
        return [r async for r in craft_profit.profit_plan(CraftSpec(mode="profit",item="test"),
                                                           lambda *_:pytest.fail("market"))]
    card = asyncio.run(run())[0]["craft_result"]
    assert card["action"]=="hold"
    assert all(m["reason"]=="corrupted" for m in card["review"]["methods"])


def test_single_draw_includes_one_hybrid_and_excludes_unknown():
    entries = [(dict(id="hybrid",type="Prefix",lines=["life","mana"]),"a",2),
               (dict(id="res",type="Suffix"),"b",1)]
    draws = craft_simulator.draw(entries,0,0,[(1,"")])
    assert draws==pytest.approx(dict(hybrid=2/3,res=1/3))
    sim = dict(goals=[dict(paths=[[0,p],[1,1.]]) for p in draws.values()],
               methods=[dict(units=["transmute"]),dict(units=["transmute","aug"])])
    parts = review.distribution(sim)
    assert len(parts)==1 and sum(p for _,p in parts[0]["top"])+parts[0]["rest"]==pytest.approx(1)
    card = dict(simulator=sim)
    review.annotate(card,dict(rarity="NORMAL"),dict(item_level=64),dict(status="base"),
                    Pool((("p","a",2,"life",1,2),),1,frozenset(),0,0))
    assert card["review"]["missing"]==1 and not card["review"]["distribution"]
    for g in sim["goals"]:
        g["paths"][0][1]=None
    assert not review.distribution(sim)


def test_policy_exposes_stop_and_continue_and_unknown_branches():
    rolls=(("p","a",1,"a",1,2),("s","b",1,"b",1,2),("s","c",2,"c",1,2))
    pool=Pool(rolls,0,frozenset(),0,0)
    tiers={i:r[:3] for i,r in enumerate(rolls)}
    prices={("magic",(0,1)):(24,4),("magic",(1,)):(40,4),("magic",(0,)):(3,4)}
    policy=route_tree.solve(pool,"normal",tiers,prices,dict(transmute=1,aug=1),3)
    assert policy["depth"]==4 and policy["max_cost"]==2
    assert policy["cost"]==1.25 and policy["ev"]==7.75
    choices={b["goal"]:b for b in policy["branches"]}
    assert choices[1]["unit"] is None and choices[1]["sell"]==40
    assert choices[0]["unit"]=="aug" and choices[0]["sell"]==3
    assert choices[0]["children"][0]["sell"]==24
    assert choices[0]["net"]==7
    assert policy["coverage"]==pytest.approx(1/3)


def test_archived_and_live_outcomes_share_trimmed_median():
    assert outcome_price([1,2,2,2,2,2,2,3,3,3])==2
    assert outcome_price([1,2,2,2,2,3,3,3,3,3])==3
    assert outcome_price([1,2,3])==1
    assert outcome_price([1,2,5]) is None
    assert outcome_price([1,1]) is None


def test_risky_but_positive_method_and_nonzero_failure_quote():
    row=dict(method=0,probability=.002,price=1500,ev=1)
    card=dict(simulator=dict(base=1,ranked=[row],methods=[dict(units=["transmute"],cost=1)]))
    review.annotate(card,dict(rarity="NORMAL"),dict(item_level=60),dict(status="base"))
    assert row["risk"]["risk"]=="high" and row["risk"]["zero"]==1
    assert row["risk"]["required"]==0 and row["risk"]["coverage"]==.002
    replace=dict(plain_chance=.1,price=20,plain_ev=-2,plain_cost=1)
    review.replacement_risks([replace],3)
    assert replace["plain_risk"]["required"]==pytest.approx(2/.9)


def test_no_vendor_based_on_competition_alone():
    card=dict(action="list",simulator=dict(base=.1))
    sale=dict(decision="skip",market={},outlook=dict(reason="stronger",rates=dict(regal=1),sample=14,
              tiers=dict(market=dict(chance="low",wins=0,trials=0,stronger=10))))
    craft_simulator.advice(card,sale,dict(mods=[dict(tier=6)]))
    assert card["action"]=="hold"
