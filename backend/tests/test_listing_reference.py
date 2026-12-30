import json
import sqlite3

from app import listing_reference as ref, listing_forecast as lf, resale

NOW = 2_000_000_000
P = dict(base="example", unique="", rarity="magic", corrupted=False, rolls={"a": 5, "b": 10})
O = dict(league="A", indexed=NOW-500, seen=NOW, profile=P, currency="exalted", amount=10)


def test_current_reference_separate_from_frozen_forecast(monkeypatch):
    frozen = dict(price=None, chance=.2)
    row = dict(O, auto_forecast=frozen)
    ledger = dict(stash=dict(at=NOW, periods=["id:1"]), offers={"id:1":row})
    records = [dict(league="A", at=NOW-10, sale_ex=3, profile=P)]
    from app import model_observations
    monkeypatch.setattr(model_observations, "training", lambda *args: (records, {}))
    monkeypatch.setattr(ref, "special_cache", lambda *args: {})
    monkeypatch.setattr(resale.market_sources, "cached", lambda *args: {})
    monkeypatch.setattr(resale.market_journal, "recipes", lambda *args: [])
    monkeypatch.setattr(resale.market_journal, "craft_steps", lambda *args: [])
    for ask in (1, 200):
        row["amount"] = ask
        review = resale.build(ledger, "A", {}, NOW)[0]["id:1"]
        assert review["reference"]["price"] == 3
        assert review["auto_forecast"] == {"price": None, "chance": .2}
        assert "market" not in review and "reference" not in row


def test_special_requires_identity_and_excludes_future_and_other_league(tmp_path, monkeypatch):
    path = tmp_path/"prices.db"
    monkeypatch.setattr(ref.craft_cache, "_path", lambda:path)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE samples(league,rarity,base,query,at,rows)")
        for league, stamp, price in (("A",NOW-600,2),("B",NOW-510,200),("A",NOW+1,300)):
            db.execute("INSERT INTO samples VALUES(?,?,?,?,?,?)",
                       (league,"unique","Example",json.dumps(dict(corrupted=False,item_name="One")),stamp,
                        json.dumps([{"ex":price}])))
    db.close()
    index = ref.Index("A", NOW, [], {})
    p = dict(P, rarity="unique", unique="one")
    assert index.lookup(dict(O, profile=p))["price"] == 2
    assert index.lookup(dict(O, profile=dict(p, unique="two"))) is None
    assert index.lookup(dict(O, profile=dict(p, corrupted=True))) is None


def test_rarity_only_is_labelled_and_time_bounded(monkeypatch):
    monkeypatch.setattr(ref, "special_cache", lambda *args: {})
    records = [dict(league="A", at=NOW-20, sale_ex=v, profile=dict(P, base="other")) for v in (1,2,9)]
    records += [dict(records[0], league="B"), dict(records[0], at=NOW+1), dict(records[0], at=NOW-31*lf.DAY)]
    result = ref.Index("A", NOW, records, {}).lookup(O)
    assert (result["source"], result["price"], result["n"]) == ("rarity", 2, 3)
    assert ref.Index("A", NOW, [], {}).lookup(O) is None


def test_long_limit_keeps_price_without_fresh_demand():
    row = dict(O, anchor=dict(at=NOW-600, ex=3, source="archive"))
    f = lf.estimate(row, [], [], {}, NOW+7*3600)
    assert f["provisional"] and f["price"] == 3 and f["chance"] is None
