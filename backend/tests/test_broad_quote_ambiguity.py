"""Price ambiguity is not a forecast, even when the most common ask is expensive."""
import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app import forecast_journal, item_sale, main, sale_market
from app.sale_history import SaleHistory
from app.tools.trade_price import summarize_listings

RATES = {"exalted": 1, "chaos": 24.013389711064132, "divine": 352.3608174770966}
OBSERVED = [(50, "exalted"), (5, "chaos"), (10, "chaos")] + [(1, "divine")] * 5


def raw_offers(prices=OBSERVED, *, named=True, partial=False, broad=True):
    rows = [{"listing": {"price": {"amount": amount, "currency": currency},
                         **({"account": {"name": f"synthetic-{i}"}} if named else {})}}
            for i, (amount, currency) in enumerate(prices)]
    return {**summarize_listings(rows, 3168, partial), "league": "Fixture",
            "broad": broad, "screened": 20, "incompatible": 12, "peer_bases": 5}


def test_observed_case_has_evidence_but_no_misleading_listing_recommendation(tmp_path):
    raw = raw_offers()
    unchanged = deepcopy(raw)
    market = sale_market.estimate(raw, RATES, ordinary_gear=True)
    assert raw == unchanged
    assert market["price"] == {"currency": "exalted", "min": 50, "max": 352.36,
                               "median": 352.36, "listings": 8}
    assert market["reference_issue"] == "lower_quotes"
    assert market["lower_quotes"] == {"currency": "chaos", "min": 5, "max": 10, "count": 2}
    assert market["targets"] is None and not market["plans"] and market["quick_sale"] is None
    assert market["liquidity"]["level"] == "unknown"
    assert market["reliability"]["sellers"] == 8

    snap = item_sale.sale_snapshot({"decision": "list", "market": market,
                                    "_basis": (raw, RATES, {"base_name": "Plate Gauntlets"})},
                                   pending=False)
    assert snap["decision"] == "check"
    assert not snap.get("outlook")
    assert snap["price_reason"]["count"] == 8 and snap["price_reason"]["weak"]
    assert snap["price_reason"]["ex"] is None
    profile = {"base": "Plate Gauntlets", "rolls": {}, "rarity": "rare"}
    assert forecast_journal.snapshot("fixture", 100, 101, profile, snap, RATES) is None
    history = SaleHistory(tmp_path / "history.json")
    history.append(100, {}, None, snap)
    saved = history.read()[0]["sale"]["market"]
    assert saved["reference_issue"] == "lower_quotes" and saved["lower_quotes"] == market["lower_quotes"]


@pytest.mark.parametrize("rates", [{}, {"exalted": 1, "divine": RATES["divine"]},
                                   {**RATES, "chaos": 0}])
def test_broad_mixed_currency_never_promotes_dominant_currency_before_rates(rates):
    market = sale_market.estimate(raw_offers(), rates, ordinary_gear=True)
    assert market["reference_issue"] == "missing_rates"
    assert market["targets"] is None and not market["plans"] and market["quick_sale"] is None
    assert "lower_quotes" not in market and not market.get("converted")


@pytest.mark.parametrize("prices", [[(1, "divine")] * 8,
                                   [(50, "exalted")] + [(1, "divine")] * 7,
                                   [(1, "chaos"), (2, "chaos")] + [(1, "divine")] * 6])
def test_expensive_tight_market_or_at_most_two_cheap_outliers_is_not_discounted(prices):
    raw = raw_offers(prices)
    market = sale_market.estimate(raw, RATES, ordinary_gear=True)
    assert not market.get("reference_issue")
    assert market["plans"] == sale_market.estimate(raw, RATES)["plans"]
    if market["plans"]:
        assert market["plans"]["market"]["amount"] == 1
        assert market["plans"]["market"]["currency"] == "divine"


def test_repeated_upper_asks_do_not_override_supported_lower_reference():
    prices = [(1, "exalted")] + [(n, "exalted") for n in range(4, 13)] + [(30, "exalted")] * 10
    market = sale_market.estimate(raw_offers(prices), {}, ordinary_gear=True)
    assert market["reference_count"] >= 5
    assert market["plans"]["market"]["amount"] < 15
    assert not market.get("reference_issue")
    assert market["liquidity"]["level"] == "unknown"


def test_exact_craft_and_weak_source_guards_remain_unchanged():
    raw = raw_offers()
    old = sale_market.estimate(raw, RATES)
    assert old["plans"]["market"] == {"amount": 1, "currency": "divine", "equivalent": 352.36}
    exact = sale_market.estimate(raw_offers(broad=False), RATES, ordinary_gear=True)
    assert exact["plans"] == old["plans"] and not exact.get("reference_issue")
    for result in (sale_market.estimate(raw_offers(partial=True), RATES, ordinary_gear=True),
                   sale_market.estimate(raw_offers(OBSERVED[:4]), RATES, ordinary_gear=True)):
        assert not result["plans"] and "lower_quotes" not in result
    anonymous = sale_market.estimate(raw_offers(named=False), RATES, ordinary_gear=True)
    assert "lower_quotes" not in anonymous and anonymous["reference_issue"] == "weak_sellers" and not anonymous["plans"]


def test_duplicate_seller_cannot_supply_a_second_lower_observation():
    rows = [{"listing": {"price": {"amount": v, "currency": c},
                         "account": {"name": "same" if i < 3 else f"seller-{i}"}}}
            for i, (v, c) in enumerate(OBSERVED)]
    raw = {**summarize_listings(rows, 3168), "broad": True}
    market = sale_market.estimate(raw, RATES, ordinary_gear=True)
    assert raw["reliability"]["duplicates"] == 2
    assert "lower_quotes" not in market


def test_broad_lookup_uses_the_same_guard_without_extra_search(monkeypatch):
    raw = raw_offers()
    # Broad flag normally set by the actual lookup after functional screening.
    raw.pop("broad")
    spec = {"rarity": "rare", "category": "Gloves"}
    queries = AsyncMock(return_value=deepcopy(raw))
    previews = []
    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "sale_search", lambda *_: spec)
    monkeypatch.setattr(main.local_appraisal, "weapon_search", lambda s, _: s)
    monkeypatch.setattr(main.local_appraisal, "nearest", lambda *args: args[0])
    monkeypatch.setattr(main.local_appraisal, "tighten", lambda *_: None)
    monkeypatch.setattr(main, "price_check", queries)
    monkeypatch.setattr(main, "_sale_rates", AsyncMock(return_value=("Fixture", RATES)))
    monkeypatch.setattr(main, "compare_rolls", lambda *_: [])
    monkeypatch.setattr(main.craft_cache, "remember", lambda *_: None)
    result = asyncio.run(main._sale_market_lookup({}, {"rarity": "Rare"}, {}, previews.append))
    assert queries.await_count == 1
    assert result["market"]["reference_issue"] == "lower_quotes"
    assert result["_signals"] is None
    assert not result["market"]["plans"]


def test_disputed_sample_cannot_be_rebranded_as_same_live_model():
    raw = raw_offers()
    market = sale_market.estimate(raw, RATES, ordinary_gear=True)
    model = {"league": "Fixture", "median": 352.36, "count": 8, "confidence": "low",
             "from_live": True, "effects": []}
    snap = item_sale.sale_snapshot({"decision": "list", "market": market, "_prediction": model}, pending=False)
    assert "prediction" not in snap
    assert not snap["price_reason"]["local"]
    assert forecast_journal.snapshot("fixture", 100, 101, {"base": "Gloves", "rolls": {}}, snap, RATES) is None
    archived = dict(model, from_live=False)
    snap = item_sale.sale_snapshot({"decision":"check","market":market,"_prediction":archived},pending=False)
    assert snap["prediction"]["median"] == 352.36 and not snap["price_reason"]["local"]
    # A separately evidenced realized-sale reference is not suppressed.
    sales = dict(archived, receipts_only=True, count=3, median=200)
    snap = item_sale.sale_snapshot({"decision":"check","market":market,"_prediction":sales},pending=False)
    assert snap["price_reason"]["local"] and snap["price_reason"]["ex"] == 200
    event = forecast_journal.snapshot("fixture",100,101,{"base":"Gloves","rolls":{}},snap,RATES)
    assert event["source"] == "receipts" and event["predicted_ex"] == 200
