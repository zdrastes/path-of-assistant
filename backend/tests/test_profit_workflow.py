import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from app import craft_cache, craft_market, craft_simulator, item_sale, loot, main, market_journal, merchant, sale_demand
from app.tools.trade_price import summarize_listings


def test_independent_sellers_no_account_names_in_output():
    def offer(seller, price):
        return {"listing": {"account": {"name": seller}, "price": {"currency": "exalted", "amount": price}}}
    rows = [offer("PrivateAlias", 1)] * 12 + [offer(f"other{i}", p) for i, p in enumerate([4,4,4,5,5,5,6,6])]
    result = summarize_listings(rows, 20)
    assert result["price"]["median"] == 5
    assert result["reliability"]["sellers"] == 9
    assert result["reliability"]["duplicates"] == 11
    assert "PrivateAlias" not in json.dumps(result)
    rows = [offer("A", 4), offer("a", 2), offer("", 7), offer("", 8)]
    result = summarize_listings(rows, 4)
    assert [r["amount"] for r in result["observations"]] == [2,7,8]


def test_similar_and_resistance_preserve_keys():
    spec = dict(rarity="rare", corrupted=False, category="Traps", stats=[
        "+4 to Level of all Trap Skills", "+110 to maximum Life", "13% increased Attack Speed", "+21 to Strength"])
    a,b = item_sale.similar_searches(spec)
    assert a["stats"][1].startswith("+99 ") and a["stats"][2].startswith("13%")
    assert b["stats"] == a["stats"][:-1] and b["corrupted"] is False
    assert item_sale.similar_searches(dict(spec,rarity="unique")) == []
    own = {"+#% to fire resistance":30,"+#% to cold resistance":15}
    assert sale_demand._compare(own,{"+#% to all elemental resistances": 15}) == 1
    assert sale_demand._compare(own,{"+#% to chaos resistance":45}) is None


def test_one_live_fallback_reference_only(monkeypatch, tmp_path):
    monkeypatch.setattr(craft_cache,"_path",lambda: tmp_path/"db")
    monkeypatch.setattr(main,"price_check_enabled",lambda:True)
    monkeypatch.setattr(main,"sale_search",lambda *_:dict(base_type="Ring",rarity="magic",corrupted=False,
        stats=["+22 to Strength","+33 to maximum Life","+24 to Intelligence"]))
    calls = []
    async def rates():
        return "League",{}
    async def price(spec):
        calls.append(spec)
        if len(calls)==1:
            return dict(total=0,league="League",observed_at=time.time())
        rows = [{"listing":{"price":{"currency":"exalted","amount":2}}}]*6
        return dict(summarize_listings(rows,6),league="League",observed_at=time.time())
    monkeypatch.setattr(main,"price_check",price)
    monkeypatch.setattr(main,"_sale_rates",rates)
    res=asyncio.run(main._sale_market({}, {}, None, lambda _:None))
    assert len(calls)==2 and len(calls[-1]["stats"])==2 and res["market"]["similar"]=="fewer"
    assert not res["_signals"]
    assert item_sale.sale_snapshot(dict(res,decision="list"),pending=False)["decision"]=="check"


def test_unique_visible_link_is_approximate_and_ambiguous_stays_unknown():
    offer = dict(name="Test",base="Ring",league="L",currency="regal",amount=1,indexed=100,seen=120)
    sale = dict(offer,name="Test Ring",base="",visible=True,sold=200,elapsed=None)
    data = dict(offers={"a":offer},sales={"b":sale})
    result = merchant.receipt_history(data)[0]
    assert result["approximate_elapsed"]==100 and result["elapsed"] is None
    assert "approximate_elapsed" not in sale and len(data["offers"])==1
    data["sales"]["c"]=dict(sale,sold=203)
    assert all("approximate_elapsed" not in r for r in merchant.receipt_history(data))
    del data["sales"]["c"]
    data["offers"]["d"]=offer
    assert "approximate_elapsed" not in merchant.receipt_history(data)[0]


def test_prices_change_only_on_actual_change():
    previous = dict(seen=10,amount=3,currency="regal")
    row = SimpleNamespace(amount=3,currency="regal")
    assert len(merchant.price_history(previous,row,12))==1
    row.amount=1
    assert [v["amount"] for v in merchant.price_history(previous,row,14)] == [3,1]


def priced_case():
    item = dict(rarity="NORMAL",base_name="Ring",explicits=[])
    sim = dict(item_level=65,methods=[dict(units=["transmute"],complete=True,destructive=False)],
               goals=[dict(level=l,mod=dict(lines=[f"+10 to {k}"],group=k),paths=[[0,p]],label=k)
                      for k,p,l in [("Life",.3,25),("Mana",.3,30),("Other",.4,40)]])
    offers = [dict(base="Ring",explicit_lines=1,rolls={"+# to "+k:10},ex=4) for k in ("mana","life") for _ in range(3)]
    batch=("magic",dict(corrupted=False),time.time(),offers)
    return item,sim,batch


def test_sum_of_distinct_rolls_beats_sale_and_guides_filter(tmp_path,monkeypatch):
    item,sim,batch=priced_case()
    odds=SimpleNamespace(missing=0,estimates=0)
    sale=dict(_basis=({"league":"L"},{"transmute":.5}),market=dict(league="L",
              plans={"market":dict(amount=1,currency="exalted")}),_samples=[batch,batch])
    card=dict(price="1 ex",league="L",source=dict(base="Ring",rarity="NORMAL",mods=[],level=65))
    craft_simulator.finish(sim,card,item,sale,("",{}),odds)
    assert card["action"]=="craft" and sim["preferred"]["ev"]==pytest.approx(.9)
    assert sim["preferred"]["profit_chance"]==pytest.approx(.6)
    assert len(sim["preferred"]["outcomes"])==2 and sim["window"]["high"]<40
    monkeypatch.setattr(craft_cache,"_path",lambda:tmp_path/"local.db")
    monkeypatch.setattr(loot.poe2brain,"bases",lambda:{"Ring":1})
    market_journal.remember_margin(card)
    groups=loot.highlights({},None,{},[],"L",time.time())
    assert groups["windows"]["Ring"]==sim["window"]
    assert not market_journal.recipes("Other",time.time())
    source=tmp_path/"sample.filter"
    source.write_bytes(b"Show\n")
    import hashlib
    monkeypatch.setattr(loot.neversink,"source",lambda _: (source,hashlib.sha256(source.read_bytes()).hexdigest()))
    payload=loot.render_filter(groups)
    assert b"ItemLevel >= 25" in payload and b"ItemLevel <=" in payload and payload.endswith(b"Show\n")


def test_four_draw_overlap_is_not_counted_twice():
    def offer(families):
        return dict(goal=0,other=1,probability=.2,price=5,peers=3,age=1,_families=families)
    result=craft_market.combine_outcomes([offer({"a":1,"b":1}),offer({"c":1,"d":1}),
        offer({"a":2,"b":1})],1,four=True)
    assert result["coverage"]==pytest.approx(.4)
    assert result["ev"]==pytest.approx(1)


def test_finishing_samples_are_local_recent_and_separate(monkeypatch,tmp_path):
    monkeypatch.setattr(craft_cache,"_path",lambda:tmp_path/"quotes.db")
    now=time.time()
    _,_,batch=priced_case()
    rows=[dict(r,amount=4,currency="exalted") for r in batch[-1]]
    craft_cache.remember(dict(rarity="magic",corrupted=False,base_type="Ring"),
                         dict(league="L",observed_at=now,observations=rows),{})
    assert len(market_journal.finishing_samples("L",now))==1
    assert market_journal.finishing_samples("L",now+21601)==[]
    assert market_journal.finishing_samples("Other",now)==[]
