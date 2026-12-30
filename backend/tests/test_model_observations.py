import threading
from types import SimpleNamespace
import pytest
from app import model_observations as obs, model_registry as registry
from app.sale_history import SaleHistory


NOW=100*86400
PROFILE=dict(base="ring",rarity="rare",rolls={"life":50},unique="",corrupted=False)


def sale(**changes):
    return {**dict(league="A",sold=NOW-1,elapsed=60,indexed=NOW-61,profile=PROFILE,
                   amount=2,currency="exalted"),**changes}


def offer(**changes):
    return {**dict(league="A",indexed=NOW-90000,seen=NOW,profile=PROFILE,amount=3,currency="exalted"),**changes}


def test_deduplicate_exposures_and_future_rates(tmp_path,monkeypatch):
    monkeypatch.setattr(obs.receipt_model.craft_cache,"_path",lambda:tmp_path/"test.sqlite3")
    data=dict(offers={"old:1":offer(),"unbought":offer(),"open":offer(indexed=NOW-5)},
              sales={"old:2":sale(),"future":sale(sold=NOW+1),"page":sale(visible=True),
                     "unknown":sale(profile=None),"other":sale(currency="regal"),"only":sale(elapsed=None,indexed=None)})
    history=[dict(league="A",at=NOW,journal_id="a"),dict(league="A",at=NOW,journal_id="a"),
             dict(league="A",at=NOW,outcome={"status":"sold"})]
    rows, audit=obs.training(data,NOW,history)
    assert len(rows)==4
    a=audit["A"]
    assert a["forecasts"]==a["manual"]==1
    assert a["price"]["total"]==9 and a["price"]["usable"]==2
    assert a["price"]["excluded"]==dict(duplicate=1,future=1,no_rate=1,no_profile=1,unsold=2,unconfirmed=1)
    assert a["demand"]["usable"]==2 and a["demand"]["wins"]==a["demand"]["misses"]==1
    for task in ("price","demand"):
        assert a[task]["usable"]+sum(a[task]["excluded"].values())==a[task]["total"]


def test_future_sales_never_hide_matured_unsold_and_leagues_are_independent():
    data=dict(offers={"one:1":offer()},sales={"one:2":sale(sold=NOW+1),"one:3":sale(league="B")})
    rows, audit=obs.training(data,NOW)
    assert len(rows)==2 and audit["A"]["demand"]["misses"]==audit["B"]["price"]["usable"]==1


def test_older_listing_still_competes_for_a_forecast():
    old=offer(indexed=NOW-31*86400)
    events,selected,_=obs.observations(dict(offers={"old":old},sales={"current":sale()}),NOW)
    assert events[0]==old and selected=={1}


def test_trial_excludes_future_rate_and_forecast():
    trial=dict(group="Ring",versions=list(registry.VERSIONS),
               price=dict.fromkeys(registry.VERSIONS,dict(currency="regal",amount=2)),ms=0)
    entry=dict(at=NOW-120,observed_at=NOW-120,trial=trial,roll_key=PROFILE["rolls"],roll_base="ring",profile=PROFILE,
               sale=dict(market=dict(league="A",quote_basis=dict(times=dict(regal=NOW-110))),outlook=dict(rates={"regal":1})))
    data=dict(sales={"one":sale()})
    assert not registry.samples(data,[entry],NOW)[0]
    entry["sale"]["market"]["quote_basis"]["times"]["regal"]=NOW-121
    assert registry.samples(data,[entry],NOW)[0]


def test_prospective_demand_and_calibration():
    rows=[dict(predicted=i*3+1,at=i*3+2,ms=.5,outcome=bool(i%2),
               values=dict(v1=.51,v2=.85 if i%2 else .15,simple=.5)) for i in range(20)]
    assert registry.evaluate("demand",rows,{},56)["active"]=="v1"
    result=registry.evaluate("demand",rows,{},60)
    assert result["active"]=="v2" and result["coverage"]==1 and result["p95_ms"]==.5
    assert result["actual"]==dict(wins=10,misses=10)
    assert result["scores"]["v2"]["calibration"]==pytest.approx(0)
    for r in rows:
        r["values"]["v2"]=.99 if r["outcome"] else .3
    assert registry.evaluate("demand",rows,{},60)["active"]=="v1"


def test_training_respects_decision_time_for_overlapping_listings():
    rows=[(t,{},1,t-5) for t in range(10,25)]
    rows[-1]=(24,{},1,None)
    checks=list(obs.receipt_model.prospective(rows))
    assert checks and all(max(r[0] for r in past)<cutoff for past,test,cutoff in checks)
    assert all(r[0]!=24 for past,test,cutoff in checks for r in test)


def test_registry_reports_and_forgets_audit(tmp_path,monkeypatch):
    book=SaleHistory(tmp_path/"history.json")
    merchant=SimpleNamespace(lock=threading.Lock(),load=lambda:dict(paired=True,sales={"one":sale()}))
    monkeypatch.setattr(registry.time,"time",lambda:NOW)
    for k in ("_counts","_audit","_state","_generation","_error"):
        monkeypatch.setattr(registry,k,getattr(registry,k))
    registry.refresh(book,merchant)
    assert registry.report("A")["audit"]["price"]["usable"]==1
    assert registry.report("B")["audit"] is None
    registry.reset(book)
    assert registry.report("A")["audit"] is None
