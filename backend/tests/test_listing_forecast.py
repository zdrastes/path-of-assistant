import time

from app import listing_forecast as lf, merchant, resale, price_training

P = dict(base="ring", rarity="rare", corrupted=False, unique="", rolls={"life":50})
NOW = int(time.time())
O = dict(league="A", indexed=NOW-30, seen=NOW, profile=P, currency="exalted", amount=2)
R = dict(league="A", at=NOW-200, profile=P, sale_ex=5, currency="exalted", amount=2, sold=True, outcome=True)


def test_local_price_independent_of_ask_and_excludes_future():
    records = [R, dict(R, at=NOW, sale_ex=80), dict(R, league="B", sale_ex=20)]
    for ask in (1, 3):
        f = lf.estimate(dict(O, amount=ask), records, [], {"exalted":1}, NOW)
        assert f["price"] == 5 and f["early"] and 0 < f["chance"] < 1
        assert f["observations"] == 1
    assert lf.estimate(O, [], [(NOW, P, 20)]*5, {}, NOW) is None


def test_audit_outcome_and_time_guards():
    f = lf.estimate(O, [R], [], {"exalted":1}, NOW)
    sale = dict(O, auto_forecast=f, sold=NOW+1)
    def audit(row):
        return lf.audit([row], "A", NOW-100, NOW+lf.DAY)
    assert audit(sale)["prices"] == audit(sale)["demand"] == 1
    assert audit(sale)["median_error"] == 1.5
    assert audit(dict(O, auto_forecast=f, seen=O["indexed"]+lf.DAY))["demand"] == 1
    for changes in (dict(sold=NOW), dict(amount=3), dict(gap=True), dict(changed=True),
                    dict(auto_forecast=dict(f, early=False)), dict(visible=True)):
        result = audit(dict(sale, **changes))
        assert not result["prices"] and not result["demand"]
    late = lf.estimate(dict(O, indexed=NOW-1000), [dict(R, at=NOW-2000)], [], {}, NOW)
    assert not late["early"]


def test_sync_freezes_first_forecast_until_receipt(tmp_path, monkeypatch):
    book = merchant.MerchantStore(tmp_path/"ledger.json")
    book.write(dict(paired=True, link=merchant.digest("test")))
    item = dict(id="item_one", name="Test", base="Ring", amount=2, currency="exalted")
    def sync(sold=False):
        batch = merchant.Batch(account="a"*64, league="A",
            listings=[] if sold else [dict(item, indexed=NOW-30)],
            sales=[dict(item, sold=NOW+5)] if sold else [])
        book.sync("test", batch)
    sync()
    monkeypatch.setattr(price_training, "collect", lambda *args: {})
    monkeypatch.setattr(merchant.overlay_hub.sale_history, "evidence", lambda: [])
    monkeypatch.setattr(resale, "build", lambda data,*args: (
        {k:dict(action="review",auto_forecast=f) for k in data["offers"]}, []))
    f = dict(at=NOW, price=3, provisional=True)
    book.capture("A")
    assert "auto_forecast" not in next(iter(book.load()["offers"].values()))
    f["provisional"] = False
    book.capture("A")
    sync()
    f["price"] = 9
    book.capture("A")
    sync(True)
    assert next(iter(book.load()["sales"].values()))["auto_forecast"]["price"] == 3
