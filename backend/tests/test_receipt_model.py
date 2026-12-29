import time
from app import receipt_model as rm
from app import merchant_learning as ml
from app import market_sources

NOW = int(time.time())
OWN = {"+# to maximum life": 100, "+#% to fire resistance": 30}
RING = dict(base="iron ring", rarity="rare", corrupted=False, unique="", rolls=OWN)


def test_group_and_combination():
    assert rm.similarity(dict(RING, base="gold ring", rolls={"+# to maximum life":95,"+#% to cold resistance":31}), RING, OWN) > 0
    assert not rm.similarity(dict(RING, base="gold amulet"), RING, OWN)
    assert not rm.similarity(dict(RING, unique="x"), RING, OWN)
    assert not rm.similarity(dict(RING, base="gold ring"), RING, {**OWN,"sockets":1})
    assert not rm.similarity(dict(RING, base="gold ring"), RING, {"+# to maximum life":100})
    assert not rm.similarity(dict(RING, base="gold ring"), RING, {**OWN,"Immune to Curses (implicit)":1})
    assert len(rm.features(RING)) > len(OWN)+2


def test_historical_rates_separate_listing_sale_and_league(tmp_path,monkeypatch):
    monkeypatch.setattr(market_sources.craft_cache,"_path",lambda:tmp_path/"test.sqlite3")
    market_sources.save([("L","scout","regal","",NOW-7200,2,None),("L","scout","regal","",NOW-1800,3,None),
                         ("Other","scout","regal","",NOW-60,4,None)])
    row = dict(profile=RING, league="L", at=NOW, listed=NOW-3600, currency="regal",amount=2,sold=True)
    records = rm.enrich([row,dict(row,at=NOW-8000),dict(row,at=NOW-3*86400)])
    assert records[0]["sale_ex"]==6 and records[0]["ask_ex"]==4
    assert not records[1].get("sale_ex") and not records[2].get("sale_ex")
    assert rm.amount(records[1],"exalted",{"regal":12},"sale_ex") is None


def test_outcome_training_separate_unobserved_and_failed():
    sale=dict(league="L", profile=RING, amount=1, currency="exalted", sold=NOW, elapsed=None)
    rows=ml.examples(dict(sales={"one":sale,"two":dict(sale,elapsed=100)},
                          offers={"three":dict(league="L",profile=RING,amount=1,currency="exalted",
                                              indexed=NOW-90000,seen=NOW)}),NOW)
    price, demand=rm.datasets(rm.enrich(rows),"L")
    assert len(price)==2 and len(demand)==2
    assert sorted(t[-1] for t in demand)==[0,1]
    assert all("ask" not in t[1] for t in price)
    assert all("ask" in t[1] for t in demand)


def test_model_never_leaks_across_league_or_unlink(monkeypatch):
    model=dict(keys=["ask"],trees=[([[0,1]],[.2,.7])],bias=0,scale=1)
    monkeypatch.setattr(rm,"current",dict(league="L",at=NOW,demand=dict(model=model,active=True,count=80)))
    assert rm.predict("L","demand",RING,2)==.7
    assert rm.predict("Other","demand",RING,2) is None
    rm.clear()
    assert rm.predict("L","demand",RING,2) is None
