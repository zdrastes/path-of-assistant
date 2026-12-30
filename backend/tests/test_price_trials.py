"""Stages 11–15. Synthetic receipts and clocks; no trade or model calls."""
import copy
import threading
import time
from types import SimpleNamespace

import pytest

from app import forecast_journal, model_registry as registry
from app.sale_history import SaleHistory
from app.sale_outcome import classify
from app.sale_demand import reconcile
from app.sale_market import estimate, RateBook

DAY = 86400
NOW = 20 * DAY


@pytest.mark.parametrize("delay,expected", [(23*3600,True),(DAY,True),(DAY+1,False)])
def test_exact_and_uncertain_endpoints(delay,expected):
    row = dict(indexed=NOW-delay,sold=NOW)
    assert classify(row,NOW)[0] is expected
    for flag in ("gap","changed"):
        assert classify(dict(row, **{flag:True}),NOW)[0] is None
    assert classify(dict(sold=NOW, approximate_elapsed=delay),NOW)[0] is None


def test_bracket_or_disappearance():
    row = dict(sold=NOW,start_min=NOW-DAY-1,first_seen=NOW-DAY)
    assert classify(row,NOW)==(None,"interval")
    assert classify(dict(row,start_min=NOW-DAY),NOW)[0] is True
    assert classify(dict(row,first_seen=NOW-DAY-1),NOW)[0] is False
    assert classify(dict(indexed=NOW-DAY,seen=NOW-1,missing=True),NOW)[0] is None
    assert classify(dict(indexed=NOW-DAY,seen=NOW),NOW)[0] is False


def test_real_whole_currency_and_frozen_time():
    rates = RateBook(dict(regal=.5,exalted=1),dict(regal=NOW))
    raw = dict(price=dict(currency="exalted",median=3.5),league="L",
               targets=dict(currency="exalted",quick=3,market=3.5,patient=4),
               observations=[dict(amount=x,currency="exalted") for x in (3,3,3,4,4,4)])
    market = estimate(raw,rates)
    assert market["quote_basis"]["originals"]==[[3,"exalted",3],[4,"exalted",3]]
    assert market["plans"]["market"]["amount"] == 7
    assert market["plans"]["market"]["currency"] == "regal"
    event = forecast_journal.snapshot("id",1,2,dict(rolls={},base="x"),dict(market=market),rates)
    rates.timestamps["regal"] += 1
    assert event["sale"]["market"]["quote_basis"]["times"]==dict(regal=NOW)
    assert len(event["sale"]["market"]["plans"])==3
    for unit in ("exalted","regal"):
        fixed = dict(raw,targets=dict(currency=unit,quick=1,market=1,patient=1),
                     price=dict(currency=unit,median=1),observations=[dict(amount=1,currency=unit)]*20)
        assert estimate(fixed,rates)["plans"] == dict(market=dict(currency=unit,amount=1))


def test_demand_chances_are_ordered_and_small_samples_are_qualitative():
    keys = ("quick","market","patient")
    plans = {k:dict(currency="exalted",amount=i+1) for i,k in enumerate(keys)}
    for n in (1,3,5):
        sale = dict(market=dict(league="L",plans=plans),decision="list")
        signals = dict(unit="exalted",rates={},sample=10,compared=10,behind=0,ahead=0,old=1,dated=10,
                       group=["ring","rare","",False,[]], profile={}, personal=dict(demand=dict(quick=.99)),
                       tiers={k:dict(price=i+1,cheaper=i,stronger=0,at_or_below=4+i) for i,k in enumerate(keys)},
                       horizons={k:{"24":dict(n=n if i==0 else 6,wins=0 if i==0 else 6)} for i,k in enumerate(keys)})
        reconcile(sale,signals,[])
        tiers = sale["outlook"]["tiers"]
        ranks = [("low","medium","high").index(tiers[k]["chance"]) for k in keys]
        assert ranks == sorted(ranks,reverse=True)
        if n<5:
            assert "probability" not in tiers["quick"]
        else:
            expected = round(100 * (.6 / 7 + .4 * .99))
            assert [tiers[k]["probability"] for k in keys]==[expected]*3


def dataset(n, start=0, bad=False):
    return [dict(predicted=start+i*2+1,at=start+i*2+2,ms=.1,
                 values=dict(v1=1.3,v2=1.8 if bad else 1.01,simple=1.4),outcome=True) for i in range(n)]


def test_time_split_and_coverage():
    for n in (1,12,19):
        assert registry.evaluate("price",dataset(n),{},50)["active"]=="v1"
    rows = dataset(24)
    for r in rows:
        r["predicted"]=1
    assert registry.evaluate("price",rows,{},50)["validated"]==0
    for field in ("missing","slow","tail","simple"):
        rows=dataset(24)
        if field=="missing":
            rows[-1]["values"]["v2"]=None
        if field=="slow":
            rows[-1]["ms"]=10
        if field=="tail":
            rows[-1]["values"]["v2"]=2
        if field=="simple":
            for row in rows:
                row["values"]["simple"]=1
        check=registry.evaluate("price",rows,{},50)
        assert check["active"]=="v1"
        assert check["paired"]==24-(field=="missing")


def test_independent_tasks_persistence_and_rollback(tmp_path):
    price=registry.evaluate("price",dataset(20),{},50)
    assert price["active"]=="v2" and price["previous"]=="v1" and price["validated"]==8
    rows=dataset(20)
    for row in rows:
        row["values"]=dict(v1=.8,v2=.5,simple=.75)
    demand=registry.evaluate("demand",rows,{},50)
    assert demand["active"]=="v1" and demand["bins"][0]["wins"]==20
    assert demand["scores"]["v2"]["error"]==.25
    path=tmp_path/"models.json"
    by_group={registry.key("A",task,"ring"):state for task,state in (("price",price),("demand",demand))}
    registry.save(path,by_group)
    assert registry.read(path)==by_group
    first=dataset(20)+dataset(4,51,True)
    check=registry.evaluate("price",first,price,61)
    assert registry.evaluate("price",first,check,62)["active"]=="v2"
    assert registry.evaluate("price",[],check,63)["reason"]=="expired"
    rolled=registry.evaluate("price",first+dataset(4,63,True),check,75)
    assert (rolled["active"],rolled["previous"],rolled["reason"])==("v1","v2","rollback")
    assert registry.evaluate("price",dataset(20),rolled,80)["active"]=="v1"


def test_corrupt_registry_cannot_activate(tmp_path,monkeypatch):
    book=SaleHistory(tmp_path/"history.json")
    merchant=SimpleNamespace(lock=threading.Lock(),load=lambda:dict(paired=True))
    for k,v in (("_state",{}),("_error",False),("_counts",{})):
        monkeypatch.setattr(registry,k,v)
    book.path.with_suffix(".models.json").write_text("{}",encoding="utf-8")
    registry.refresh(book,merchant)
    assert registry.report("A")["fallback"]
    assert registry.active("A","price","ring")=="v1"


def test_record_before_sale_exact_quote_and_ambiguous_relisting(tmp_path):
    now=int(time.time())
    profile=dict(base="ring",rarity="rare",rolls={"life":50})
    q=dict(amount=2,currency="regal")
    trial=dict(group="Ring",versions=list(registry.VERSIONS),price=dict.fromkeys(registry.VERSIONS,q),
               demand=[dict(**q,predictions=dict(v1=.5,v2=.4,simple=.6))],ms=0)
    card=dict(market=dict(league="A",plans=dict(market=q)),outlook=dict(trial=trial))
    event=forecast_journal.snapshot("run",now-100,now-90,profile,card,dict(regal=.6))
    event["sequence"]=2
    book=SaleHistory(tmp_path/"history.json")
    book.publish(event)
    changed=copy.deepcopy(event)
    changed["trial"]["price"]["v1"]["amount"]=4
    book.publish(changed)
    assert book.evidence()==[event]
    sold=dict(league="A",profile=profile,indexed=now-80,sold=now-20,**q)
    data=dict(sales={"id:1":sold})
    groups,counts=registry.samples(data,book.evidence(),now)
    assert groups[registry.key("A","price","Ring")][0]["values"]["v1"]==1
    assert groups[registry.key("A","demand","Ring")][0]["values"]["v2"]==.4
    sold["amount"]=3
    groups, counts = registry.samples(data, book.evidence(), now)
    assert not groups[registry.key("A","demand","Ring")][0]["values"]
    assert counts["A", "demand"]["linked"] == 0
    assert counts["A", "price"]["linked"] == 1
    data["offers"]={"id:2":dict(league="A",profile=profile,indexed=now-10,seen=now,**q)}
    assert not registry.samples(data,book.evidence(),now)[0]
    assert book.evidence()==[event]
