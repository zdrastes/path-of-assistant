import csv
import io
import json
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import craft_cache, local_appraisal, main, market_sources, merchant_learning, price_training
from app import training_api, training_data

NOW = int(time.time()) - 10
ROW = dict(league="Test", base="Iron Ring", category="Rings", rarity="rare", corrupted=False,
           ex=2, at=NOW, rolls={"+# to maximum life":90,"+# to strength":25}, kind="ask")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(craft_cache, "_path", lambda: tmp_path/"samples.db")
    monkeypatch.setattr(training_api, "cached_league", lambda:"Test")


def test_csv_json_atomic_isolated_learning():
    rows = [dict(ROW, rolls={**ROW["rolls"],"+# to strength":25+i}) for i in range(6)]
    assert training_data.ingest(json.dumps(rows).encode(), "Source", "Test")["added"] == 6
    f = io.StringIO()
    writer = csv.DictWriter(f, fieldnames=ROW)
    writer.writeheader()
    writer.writerow(dict(ROW,corrupted="false",rolls=json.dumps(ROW["rolls"])))
    assert training_data.ingest(f.getvalue().encode(), "Test", "Test")["duplicates"] == 1
    item = dict(base_name="Iron Ring",explicits=["+90 to maximum Life","+25 to Strength"])
    result = local_appraisal.predict("Test", item, {}, dict(category="Rings",rarity="rare"))
    assert result["median"] == 2 and result["count"] == 6
    assert not local_appraisal.predict("Other",item,{},dict(category="Rings",rarity="rare"))
    assert not local_appraisal.predict("Test",item,{},dict(category="Rings",rarity="rare",required_stats=["special"]))


@pytest.mark.parametrize("change", [dict(league="Other"),dict(at=NOW-31*86400),dict(ex=-2),
    dict(kind="unsold",hours=3),dict(token="unsupported"),dict(rolls={"x":float("inf")}),dict(corrupted=True)])
def test_bad_row_aborts_whole_batch(change):
    assert training_data.ingest(json.dumps([ROW,dict(ROW,**change)]).encode(),"Sample","Test")=={"invalid":2}
    assert not training_data.imported("Test", NOW)


def test_confirm_import_origin_and_horizons():
    client = TestClient(main.app)
    packet = dict(league="Test",source="Export",text=json.dumps([dict(ROW,kind="sold",hours=27),
        dict(ROW,kind="unsold",hours=50)]))
    url = "/api/training/import"
    assert client.post(url,json=packet).status_code==422
    packet["confirmed"]=True
    assert client.post(url,json=packet,headers={"origin":"https://other.invalid"}).status_code==403
    assert client.post(url,json=packet).json()["added"]==2
    data = training_data.feedback(training_data.imported("Test",NOW),"Test")
    assert {r["sold"]:r["horizons"] for r in data} == {
        True:{"24":False,"48":True,"72":True},False:{"24":False,"48":False}}


def test_only_observed_unrepriced_periods_count():
    offer = dict(profile={"base":"x"}, currency="regal",amount=1,league="Test",indexed=NOW-74*3600,seen=NOW)
    def outcomes(row):
        return merchant_learning.examples(dict(offers={"one":row}),NOW)
    assert outcomes(offer)[0]["horizons"]=={"24":False,"48":False,"72":False}
    assert outcomes(dict(offer,seen=NOW-25*3600))[0]["horizons"]=={"24":False,"48":False}
    assert not outcomes(dict(offer,changed=True))
    assert not outcomes(dict(offer,seen=NOW-73*3600))


def test_feeds_use_right_league_unit_hour_and_exact_base():
    volumes = {"Metadata/Items/Currency/CurrencyAddModToRare":100,"Metadata/Items/Currency/CurrencyModValues":20}
    data = dict(next_change_id=NOW,markets=[dict(league="Test",volume_traded=volumes)])
    assert not market_sources.exchange_rows(data,"Other",NOW-3600)
    assert not market_sources.exchange_rows(data,"Test",NOW)
    market_sources.save(market_sources.exchange_rows(data,"Test",NOW-3600))
    assert market_sources.cached("Test")=={"divine":5}
    unique = dict(Name="One",Type="Two",PriceLogs=[None,{"Price":1,"Time":"invalid"}],CurrentPrice=4)
    market_sources.save(market_sources.scout_rows({"Items":[unique]},"Test",NOW,False))
    assert market_sources.cached("Test","one","two")["ex"]==4
    assert not market_sources.cached("Test","one","other")
    assert not market_sources.cached("Else","one","two")


def test_no_challenger_on_small_or_same_snapshot():
    assert price_training.fit([],NOW,None)["count"] == 0
    assert not price_training.fit([(NOW,"A",{"DPS":v},1) for v in range(100)],NOW,None)["tested"]


def test_numeric_tree_safe_inference_and_expiry():
    report = dict(model=dict(keys=["DPS","base:A"],trees=[[[[0,100]],[0,1]]],scale=1,bias=0))
    with closing(market_sources.connect()) as db,db:
        db.execute("CREATE TABLE models(league,category,rarity,at,data)")
        db.execute("INSERT INTO models VALUES ('Test','C','rare',?,?)",(NOW,json.dumps(report)))
    prediction = dict(league="Test",_features={"DPS":120},median=2,low=1,high=3)
    assert price_training.adjust(prediction,"C","rare","A",NOW)["median"]==2.718
    assert price_training.adjust(prediction,"C","rare","A",NOW+86401)==prediction
    assert price_training.adjust(prediction,"C","rare","B",NOW)==prediction
