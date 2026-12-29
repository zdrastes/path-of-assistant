import asyncio
import json
import time
from copy import deepcopy
from unittest.mock import AsyncMock, Mock

import pytest

from app import main, merchant
from app.item_sale import sale_snapshot
from app.merchant_learning import DAY
from app.sale_demand import evidence
from app.sale_market import estimate

NOW = int(time.time()) - 10


@pytest.fixture(autouse=True)
def refresh_receipt_time(monkeypatch):
    # A full suite may run longer than the 60-second allowance for clock skew.
    monkeypatch.setitem(globals(), "NOW", int(time.time()) - 10)


MODS = ["+100 to maximum Life", "+30% to Fire Resistance"]
DETAILS = dict(rarity="rare", corrupted=False, mods=MODS, stats={})
ITEM = dict(name="Test Item", base="Iron Ring", amount=10, currency="exalted", details=DETAILS)
BATCH = dict(account="f" * 64, league="Test", listings=[], sales=[])


@pytest.fixture
def ledger(tmp_path):
    store = merchant.MerchantStore(tmp_path / "test.json")
    store.write({"link": merchant.digest("test")})
    return store


def sync(store, **kw):
    return store.sync("test", merchant.Batch(**{**BATCH, **kw}))


def rows(**kw):
    return [dict(ITEM, id=str(i)) | kw for i in range(3)]


def appraisal(records, rates=None, spec=None, parsed=None):
    raw = {"league": "Test", "price": {"currency": "exalted", "median": 10},
           "targets": {"quick": 9, "market": 10, "patient": 12, "currency": "exalted"},
           "observations": [{"currency": "exalted", "amount": amount, "rolls": {}}
                            for amount in (8, 9, 9, 10, 10, 10, 11, 12, 12, 13)]}
    rates = rates or {}
    market = estimate(raw, rates)
    item = {"explicits": MODS}
    parsed = parsed or {"item_class": "Rings", "rarity": "Rare", "base_type": "Iron Ring"}
    spec = spec or {"stats": MODS, "rarity": "rare"}
    return dict(market=market, decision="list", ai=True, _merchant=records,
                _basis=(raw, rates, item, parsed, spec), _signals=evidence(raw, market, rates, item, parsed, spec))


def test_price_challenger_is_shadow_until_activated(monkeypatch):
    from app import model_registry as registry
    source = appraisal([])
    source["_signals"].update(behind=10, compared=10)
    original = sale_snapshot(source, pending=False)
    trial = original["outlook"]["trial"]
    assert trial["price"]["v1"]["amount"] == original["market"]["plans"]["market"]["amount"] == 10
    assert trial["price"]["v2"]["amount"] == 9
    monkeypatch.setattr(registry, "_state", {registry.key("Test","price",trial["group"]):dict(active="v2")})
    result = sale_snapshot(source, pending=False)
    assert result["market"]["plans"]["market"]["amount"] == 9
    assert result["outlook"]["trial"]["demand_version"] == "v1"
    assert original["market"]["plans"]["market"]["amount"] == 10


def test_missing_then_reappearing_does_not_infer_late_sale(ledger):
    sync(ledger, listings=rows(indexed=NOW-7200))
    sync(ledger, listings_checked=True, listing_total=0)
    sync(ledger, listings=rows(indexed=NOW-7200))
    sync(ledger, sales=rows(sold=NOW))
    assert len(ledger.feedback()) == 3
    assert all(r["outcome"] is None for r in ledger.feedback())


def test_probability_requires_observed_day_and_smooths_small_samples(ledger):
    offers = [dict(ITEM, id=str(i), indexed=NOW-90000) for i in range(5)]
    sync(ledger, listings=offers)
    tier = sale_snapshot(appraisal(ledger.feedback()), pending=False)["outlook"]["tiers"]["market"]
    assert tier["trials"] == 5 and tier["wins"] == 0 and tier["probability"] == 14


def test_quick_regal_receipts_are_scored_in_the_actual_currency(ledger):
    sync(ledger, listings=rows(indexed=NOW-7200, amount=1, currency="regal"))
    sync(ledger, sales=rows(sold=NOW, amount=1, currency="regal"))
    source = appraisal(ledger.feedback(), {"exalted": 1, "regal": .91})
    raw, rates, item, parsed, spec = source["_basis"]
    raw["targets"] = dict(quick=.91, market=1, patient=1, currency="exalted")
    raw["observations"] = [dict(currency="exalted", amount=1, rolls={})] * 10
    source["market"] = estimate(raw, rates)
    source["_signals"] = evidence(raw, source["market"], rates, item, parsed, spec)
    source.update(decision="skip", buyer_fit="weak")
    result = sale_snapshot(source, pending=False)
    tiers = result["outlook"]["tiers"]
    assert tiers["quick"]["wins"] == 3 and tiers["market"]["trials"] == 0
    assert result["outlook"]["pick"] == "quick"


def test_replay_enriches_old_sales_without_guessing_durations(ledger):
    sync(ledger, sales=rows(sold=NOW, details=None, amount=8))
    assert ledger.feedback() == []
    assert sync(ledger, sales=rows(sold=NOW, amount=8)) == {"added": 0}
    assert len(ledger.feedback()) == 3
    assert all(r["outcome"] is None for r in ledger.feedback())
    source = appraisal(ledger.feedback())
    original = deepcopy(source)
    result = sale_snapshot(source, pending=False)
    assert source == original
    assert result["market"]["price"]["median"] == 10
    assert result["market"]["plans"]["market"]["amount"] == 9
    assert result["outlook"]["tiers"]["market"]["cheaper"] == 1
    assert result["outlook"]["tiers"]["market"]["trials"] == 0
    assert result["outlook"]["tiers"]["market"]["chance"] == "unknown"
    assert "10 exalted → 9 exalted" in result["explanation"]
    assert sale_snapshot(source, pending=True)["market"] == result["market"]
    assert not any(key.startswith("_") for key in result)
    assert "Test Item" not in json.dumps(result) and "Iron Ring" not in json.dumps(result)


@pytest.mark.parametrize("delay,won", [(DAY, True), (DAY+1, False), (7200, True)])
def test_receipts_change_chance_and_never_count_listing_twice(ledger, delay, won):
    sync(ledger, listings=rows(indexed=NOW-delay))
    sync(ledger, sales=rows(sold=NOW, details=None))
    sync(ledger, sales=rows(sold=NOW))
    records = ledger.feedback()
    assert len(records) == 3
    result = sale_snapshot(appraisal(records), pending=False)
    tier = result["outlook"]["tiers"]["market"]
    assert tier["trials"] == 3 and tier["wins"] == (3 if won else 0)
    assert tier["chance"] == ("high" if won else "low")
    assert result["market"]["plans"]["market"]["amount"] == (10 if won else 9)


def test_disappearing_repriced_and_relisted(ledger):
    sync(ledger, listings=rows(indexed=NOW-3600))
    sync(ledger)
    assert ledger.feedback() == []
    sync(ledger, listings=rows(indexed=NOW-3600, amount=12))
    sync(ledger, listings=rows(indexed=NOW-3600))
    sync(ledger, sales=rows(sold=NOW))
    assert all(r["outcome"] is None for r in ledger.feedback())


def test_observed_at_24h_then_relisted(ledger):
    sync(ledger, listings=rows(indexed=NOW-DAY))
    sync(ledger, listings=rows(indexed=NOW-DAY))
    result = sale_snapshot(appraisal(ledger.feedback()), pending=False)
    assert result["market"]["plans"]["market"]["amount"] == 9
    assert result["outlook"]["tiers"]["market"]["trials"] == 3
    assert result["outlook"]["tiers"]["market"]["wins"] == 0
    sync(ledger, listings=rows(indexed=NOW-300))
    assert ledger.feedback() == []


@pytest.mark.parametrize("kw", [
    {"currency": "chaos"}, {"base": "Gold Amulet"}, {"details": dict(DETAILS, corrupted=True)},
    {"details": dict(DETAILS, rarity="magic")}, {"details": dict(DETAILS, mods=MODS[:1])},
    {"details": dict(DETAILS, mods=[MODS[0], "+10% to Fire Resistance"])}, {"sold": NOW-31*DAY},
])
def test_unrelated_sales_have_no_effect(ledger, kw):
    sync(ledger, sales=rows(**{"sold": NOW, "amount": 5, **kw}))
    assert sale_snapshot(appraisal(ledger.feedback()), pending=False) == sale_snapshot(appraisal([]), pending=False)


def test_other_ring_and_historical_fx_count_once_per_quote(ledger):
    sync(ledger, listings=rows(base="Gold Ring", indexed=NOW-7200, amount=4, currency="regal"))
    sync(ledger, sales=rows(base="Gold Ring", sold=NOW, amount=4, currency="regal"))
    records = [dict(r, sale_ex=8, ask_ex=9) for r in ledger.feedback()]
    result = sale_snapshot(appraisal(records),pending=False)
    report = result["outlook"]["personal"]
    assert report["sales"] == report["other_bases"] == report["converted"] == 3
    assert result["outlook"]["tiers"]["market"]["trials"] == 3
    assert result["market"]["plans"]["market"]["amount"] == 9
    assert sale_snapshot(appraisal(records[:1]),pending=False)["outlook"]["personal"]["weight"] < report["weight"]


def test_currency_rounding_caps_no_mixing_or_provisional_price(ledger):
    sync(ledger, sales=rows(sold=NOW, amount=1000))
    records = ledger.feedback()
    for data in (records[:2], [dict(r, league="Other") for r in records]):
        assert sale_snapshot(appraisal(data), pending=False)["market"]["plans"]["market"]["amount"] == 10
    source = appraisal(records, {"exalted": 1, "regal": .25})
    plans = sale_snapshot(source, pending=False)["market"]["plans"]
    values = [plans[k].get("equivalent", plans[k]["amount"]) for k in ("quick", "market", "patient")]
    assert values[0] < values[1] == 12 < values[2]
    assert all(type(p["amount"]) is int for p in plans.values())
    source["market"]["reference_count"] = 6
    result = sale_snapshot(source, pending=False)
    assert result["market"]["plans"]["market"]["amount"] == 10 and "outlook" not in result
    ledger.write({**ledger.load(), "paired": False})
    assert ledger.feedback() == []


def test_weapon_dps_and_unique_identity(ledger):
    sync(ledger, sales=rows(sold=NOW, amount=8, details=dict(DETAILS, stats={"pdps": 240})))
    source = appraisal(ledger.feedback(), spec={"min_pdps": 200, "rarity": "rare"},
                       parsed={"base_type": "Iron Ring", "dps": {"physical_dps": 235}})
    assert sale_snapshot(source, pending=False)["market"]["plans"]["market"]["amount"] == 9
    sync(ledger, sales=rows(sold=NOW+1, amount=8, details=dict(DETAILS, rarity="unique", mods=[])))
    for name, price in (("Test Item", 9), ("Other Item", 10)):
        source = appraisal(ledger.feedback(), spec={"rarity": "unique", "item_name": name})
        assert sale_snapshot(source, pending=False)["market"]["plans"]["market"]["amount"] == price


def test_parallel_appraisal_uses_ledger_and_only_publishes_aggregates(ledger, monkeypatch):
    sync(ledger, listings=rows(indexed=NOW-7200, amount=8))
    sync(ledger, sales=rows(sold=NOW, amount=8))
    raw, _, item, parsed, spec = appraisal([])["_basis"]
    hub = Mock(latest_comparison_meta={"comparison_id": 7})
    hub.sale_history.read.return_value = []
    monkeypatch.setattr(merchant, "store", ledger)
    monkeypatch.setattr(main, "overlay_hub", hub)
    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "sale_search", lambda *_: spec)
    monkeypatch.setattr(main, "price_check", AsyncMock(return_value=raw))
    monkeypatch.setattr(main, "_sale_rates", AsyncMock(return_value=("Test", {})))
    advisor = AsyncMock(return_value=dict(ai=True, decision="list"))
    monkeypatch.setattr(main, "_sale_advice", advisor)
    asyncio.run(main._appraise_sale("", 7, parsed, item, None, {"ai": False, "craft": {}}, {}, NOW))
    advisor.assert_awaited_once_with(item, parsed, None, {})
    saved = hub.sale_history.append.call_args.args[-1]
    assert saved == hub.update_sale.call_args.args[1] and not saved["pending"]
    assert saved["market"]["plans"]["market"]["amount"] == 9
    assert saved["outlook"]["tiers"]["market"]["wins"] == 3
    for call in hub.update_sale.call_args_list:
        assert not any(key.startswith("_") for key in call.args[1])
        assert "Test Item" not in json.dumps(call.args[1])
