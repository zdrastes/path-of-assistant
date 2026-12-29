import time

import pytest

from app import forecast_journal as journal, market_journal, sale_ensemble
from app.sale_history import SaleHistory

PROFILE = dict(base="ring", rarity="rare", corrupted=False, unique="", rolls={"life":50,"cold":23},
               level=60, groups={"explicit":["+50 life","+23 cold"],"rune":[], "skill":[], "implicit":[]})


def forecast(stamp, run="one", price=2, rate=.5, preview=False):
    card = dict(pending=preview, prediction={"league":"A","median":1.5} if preview else None,
                market={} if preview else dict(league="A",price=dict(median=price,currency="regal",listings=7),
                       plans=dict(market=dict(amount=price,currency="regal"))))
    return journal.snapshot(run,stamp-1,stamp,PROFILE,card,dict(regal=rate))


def sold(now, **kw):
    return {**dict(league="A",indexed=now-20,sold=now-5,elapsed=15,profile=PROFILE,
                   amount=1,currency="exalted",base="Ring"),**kw}


def test_published_revisions_never_leak_late_quote_or_future_rates(tmp_path):
    now = time.time()
    rows = [forecast(now-40,preview=True),forecast(now-30),forecast(now-10,price=8)]
    book = SaleHistory(tmp_path/"history.json")
    book.append(now-41, {"name":"Ring"}, None,dict(journal_id="one"),forecasts=rows)
    for i in range(101):
        book.append(now+i,{},None,dict(journal_id=str(i)))
    assert len(book.read())==100
    history = book.evidence()
    assert len(history)==3 and history[-1]["source"]=="prediction"
    assert history[1]["predicted_ex"]==1 and history[0]["predicted_ex"]==4
    s = sold(now)
    assert sale_ensemble.from_history(s,history)["ex"]==1
    assert market_journal.accuracy(history,"A",0,{"regal":100},[s])["error"]==0
    book.clear()
    book.append(now-41,{},None,{},forecasts=rows)
    assert not book.evidence() and not book.journal.exists()


def test_missing_or_unreadable_journal_never_infers_publication(tmp_path):
    db = tmp_path / "forecasts.db"
    recent = [{"journal_id":"cancelled"}, {"at":1}, {"journal_id":"manual","outcome":"sold"}, {"at":2,"observed_at":3}]
    assert journal.read(db, recent) == recent[2:]
    db.write_bytes(b"damaged database")
    assert journal.read(db, recent) == recent[2:]


def test_ambiguous_link_rejected_in_both_paths():
    now=time.time()
    history=[forecast(now-40)]
    rows=[sold(now),sold(now,indexed=now-15)]
    assert [r for _,r in journal.links(history,rows)]==["ambiguous","ambiguous"]
    sale_ensemble.capture(rows,history,"A",archive={})
    assert all(not row.get("anchor") for row in rows)
    assert market_journal.accuracy(history,"A",0,{},rows)["price_n"]==0


def test_repeated_checks_use_last_prelisting_revision():
    now=time.time()
    history=[forecast(now-40),forecast(now-30,"two",price=6),forecast(now-20,"late",price=1)]
    assert sale_ensemble.from_history(sold(now),history)["ex"]==3
    assert next(journal.links(history,[sold(now)]))[0]["journal_id"]=="two"


@pytest.mark.parametrize("changes,reason",[
    ({"league":"B"},"no_forecast"),({"profile":None},"no_profile"),
    ({"profile":dict(PROFILE,level=59)},"no_forecast"),
    ({"profile":dict(PROFILE,rolls={**PROFILE["rolls"],"fire":17})},"no_forecast"),
    ({"profile":dict(PROFILE,groups={"explicit":["new roll"]})},"no_forecast"),
    ({"profile":dict(PROFILE,groups={"implicit":["Immune to Curses"]})},"no_forecast"),
    ({"changed":True},"repriced"),({"indexed":None,"elapsed":None},"no_start")
])
def test_exclusions(changes,reason):
    now=time.time()
    assert next(journal.links([forecast(now-30)],[sold(now,**changes)]))==(None,reason)


def test_quality_totals_include_unknown_timing_and_cheap_sales():
    now=time.time()
    history=[forecast(now-40)]
    rows=[sold(now,amount=1,currency="regal"),sold(now,indexed=None,elapsed=None),sold(now,profile=None)]
    result=market_journal.summary("A",rows,history,{},[],1,now)
    q=result["quality"]
    assert sum(q["reasons"].values())==q["total"]==q["priced"]==3
    assert q["timed"]==q["profiled"]==2
    assert q["reasons"]=={"linked":1,"no_start":1,"no_profile":1}
    assert q["currencies"]["regal"]==1 and q["forecasts"]==1
    assert result["accuracy"]["price_n"]==1


def test_unknown_exchange_is_not_backfilled_with_todays_rate():
    now=time.time()
    row=forecast(now-40)
    row["sale"]["outlook"]["rates"]={}
    assert not market_journal.accuracy([row],"A",0,{"regal":1},[sold(now)])["price_n"]


def test_real_sale_overrides_manual_note_for_same_appraisal():
    now=time.time()
    row=forecast(now-40)
    manual=dict(row,outcome={"status":"sold","amount":7,"currency":"regal"})
    result=market_journal.accuracy([row,manual],"A",0,{},[sold(now)])
    assert result["price_n"]==1 and result["error"]==0


def test_economy_report_separates_usable_outcomes_and_partial_listings(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, poe2brain
    now = int(time.time())
    data = dict(league="A", synced=now, stash=dict(at=now-5, league="A", partial=True),
                sales={"a":sold(now), "b":sold(now, elapsed=None, indexed=None, currency="regal")},
                offers={"c":dict(league="A", profile=PROFILE, indexed=now-90000, seen=now-10,
                                 amount=1, currency="regal")})
    monkeypatch.setattr(main.merchant.store, "load", lambda: data)
    monkeypatch.setattr(main.overlay_hub.sale_history, "evidence", lambda: [forecast(now-40)])
    monkeypatch.setattr(main, "price_check_enabled", lambda: False)
    monkeypatch.setattr(market_journal, "expenses", lambda _: [])
    monkeypatch.setattr(poe2brain, "item_classes", lambda: {"ring":"Ring"})
    q=TestClient(main.app).get("/api/economy?days=1").json()["quality"]
    assert q["classes"] == {"Ring":2} and q["listings_partial"] and q["listings_at"]==now-5
    assert (q["price_samples"],q["demand_samples"],q["timed"]) == (2,1,1)
