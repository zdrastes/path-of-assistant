import time

import pytest
from fastapi.testclient import TestClient

from app import budget, market_journal, market_watch, price_desk, route_tree
from app.craft_odds import Pool
from app.main import app


def test_branch_prices_all_rolls_and_pays_only_when_continuing():
    rolls = (("p","A",1,"a",1,2),("s","B",1,"b",1,2),("s","miss",2,"x",1,2))
    pool = Pool(rolls,0,frozenset(),0,0)
    tiers = {i:r[:3] for i,r in enumerate(rolls)}
    prices = {("magic",(0,1)):(24,4), ("magic",(1,)):(40,4)}
    plan = route_tree.solve(pool,"normal",tiers,prices,{"transmute":1,"aug":1},3)
    # A hits in 1/4 of cases, then B in 1/3. A first-roll B sells immediately.
    assert plan["cost"] == 1.25
    assert plan["revenue"] == 12
    assert plan["ev"] == 7.75
    assert plan["coverage"] == pytest.approx(1/3)
    assert plan["steps"][0]["goal"] == 1
    del prices["magic",(1,)]
    plan = route_tree.solve(pool,"normal",tiers,prices,{"transmute":1,"aug":1},3)
    assert [s["unit"] for s in plan["steps"]] == ["transmute","aug"]
    assert plan["ev"] == pytest.approx(8-1.5-3)
    assert not route_tree.solve(pool,"normal",tiers,prices,{"transmute":1},3)


def test_same_family_cannot_be_rolled_again_and_missing_weights_block_profit():
    rolls = (("p","a",1,"a",1,2),("s","a",1,"b",1,2))
    args = ("normal",{i:r[:3] for i,r in enumerate(rolls)},{("magic",(0,1)):(50,4)},{"transmute":1,"aug":1},1)
    assert not route_tree.solve(Pool(rolls,0,frozenset(),0,0),*args)
    assert not route_tree.solve(Pool(rolls,1,frozenset(),0,0),*args)


def test_four_step_route_and_rarity_limits():
    rolls=tuple((s,str(i),1,str(i),1,2) for i,s in enumerate("psps"))
    pool=Pool(rolls,0,frozenset(),0,0)
    rates=dict(transmute=1,aug=1,regal=2,exalted=1)
    args=(pool,"normal",{i:r[:3] for i,r in enumerate(rolls)},{("rare",(0,1,2,3)):(30,5)},rates,1)
    result=route_tree.solve(*args)
    assert len(result["steps"])==4 and result["coverage"] == pytest.approx(1)
    assert result["ev"]==pytest.approx(24)
    assert not route_tree.solve(*args, limited=True)


def test_only_full_windows_change_market_counts():
    link = {"url":"test:window","league":"L"}
    def item(uid, n):
        return dict(item=dict(id=uid, frameType=2, baseType="Ring"),listing=dict(price=dict(currency="regal",amount=n)))
    market_watch.capture(link,[item("a",2),item("b",3)],2,False,100)
    market_watch.capture(link,[item("b",3)],1,True,200)
    market_watch.capture(link,[item("a",1),item("c",2)],30,False,300)
    raw=dict(**link,observed_at=300)
    assert market_watch.describe(raw)==dict(added=1,gone=1,changed=1,cheaper=1,seconds=200,sampled=True)
    assert "id" not in market_watch.trials(raw)[0]["item"]
    assert not market_watch.trials(dict(raw,observed_at=200))
    market_watch.capture(link,[],0,False,400)
    assert market_watch.describe(dict(raw,observed_at=400))["gone"]==2


def test_follow_is_local_scoped_and_explicit(monkeypatch):
    client=TestClient(app,base_url="http://127.0.0.1:8766")
    monkeypatch.setattr(market_watch,"_watches",{})
    monkeypatch.setattr(market_watch.trade_price,"price_check_enabled",lambda:True)
    monkeypatch.setitem(price_desk._sessions,"mock",(time.monotonic(),dict(watch=({"league":"L"},"test:window"))))
    req={"enable":True,"token":"mock"}
    url="/api/overlay/watch"
    assert client.post(url,json=req,headers={"origin":"https://other.invalid"}).status_code==403
    assert client.post(url,json=req).json()["ok"]
    assert len(market_watch.status("L"))==1 and not market_watch.status("B")
    assert client.post(url,json=dict(req,enable=False)).json()["ok"]
    assert not market_watch.status("L")
    assert client.post("/api/item-upgrade/budget",json=dict(session_id="test",slot="body",cap=-1,goal="ehp")).status_code==422


def test_budget_filters_price_and_requirements(monkeypatch):
    def trial(*args,**kwargs):
        n=int(kwargs["base"])
        return dict(results=[dict(slot="Ring 1",dps_pct=n,ehp_pct=10-n,attributes_short=n==5)])
    monkeypatch.setattr(budget,"try_item",trial)
    rows=[dict(currency="regal",amount=n,item=dict(baseType=str(n),explicitMods=["+10 to Strength"])) for n in range(1,7)]
    a=budget.evaluate("",None,"Ring 1",rows,{"regal":2},10,"dps")
    assert a["checked"]==5 and a["upgrades"][0]["gain"]==4
    b=budget.evaluate("",None,"Ring 1",rows,{"regal":2},10,"ehp")
    assert b["upgrades"][0]["gain"]==9


def test_daily_includes_only_known_income_and_confirmed_costs():
    now=1800000000
    sale=dict(league="L",base="Ring",amount=3,currency="regal",sold=now,elapsed=600)
    result=market_journal.summary("L",[sale,dict(sale,currency="unknown",elapsed=None)],[],{"regal":.5},
                                  [(now,"Ring",.25,"aug")],1,now)
    assert result["daily"][0]["income"]==1.5 and result["daily"][0]["unknown"]==1
    assert result["materials"]==[("aug",.25)] and result["net"]==1.25
    assert result["within_day"]==1 and result["median"]==600
