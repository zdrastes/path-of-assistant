"""Sale targets, liquidity signals and local appraisal history."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app import sale_market as sm
from app.updater import is_protected_path
from app.sale_history import SaleHistory
from app.tools.trade_price import summarize_listings


def offers(prices, *, total=25, hours=3, partial=False):
    items = []
    for amount, currency in prices:
        listing = {"price": {"amount": amount, "currency": currency}}
        if hours is not None:
            listing["indexed"] = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        items.append({"listing": listing})
    return {**summarize_listings(items, total, partial), "league": "Test"}


RATES = {"exalted": 1, "divine": 300, "regal": 0.84, "chaos": 15, "aug": 0.26}


@pytest.mark.parametrize("low", [2, 3])
def test_whole_prices_without_a_close_alternative_round_halves_up(low):
    raw = offers([(low, "exalted")] * 11 + [(low + 1, "exalted")] * 9)
    for rates in ({}, {"exalted": 1, "chaos": 15}):
        result = sm.estimate(raw, rates)
        assert result["price"]["median"] == low + .5
        assert result["plans"] == {
            "quick": {"amount": low, "currency": "exalted"},
            "market": {"amount": low + 1, "currency": "exalted"},
        }
        assert result["quick_sale"] == result["plans"]["quick"]
        assert raw["targets"]["market"] == low + .5


def test_chest_keeps_three_whole_quotes_and_saves_the_original_exchange(tmp_path):
    raw = offers([(3, "exalted")] * 11 + [(4, "exalted")] * 9)
    market = sm.estimate(raw, {**RATES, "alch": 1.177})
    assert market["price"]["median"] == 3.5
    assert market["plans"] == {
        "quick": {"amount": 3, "currency": "exalted"},
        "market": {"amount": 3, "currency": "alch", "equivalent": 3.53},
        "patient": {"amount": 4, "currency": "exalted"},
    }
    assert market["exchange"] == {"amount": 1.18, "currency": "alch"}
    history = SaleHistory(tmp_path / "history.json")
    history.append(1, {}, None, {"decision": "list", "market": market})
    new = sm.estimate(raw, {**RATES, "alch": 1.7, "regal": .875})
    assert new["plans"]["market"] == {"amount": 4, "currency": "regal", "equivalent": 3.5}
    saved = history.read()[0]["sale"]["market"]
    assert saved["plans"] == market["plans"] and saved["exchange"] == market["exchange"]


def test_fractional_prices_from_conversion_are_whole_and_ordered():
    raw = offers([(3, "regal")] * 7 + [(4, "regal")] * 6 + [(5, "exalted")] * 7)
    result = sm.estimate(raw, RATES)
    assert result["price"]["median"] == 3.36
    assert result["plans"]["quick"] == {"amount": 3, "currency": "regal", "equivalent": 2.52}
    assert result["plans"]["market"] == {"amount": 4, "currency": "regal", "equivalent": 3.36}
    assert result["plans"]["patient"] == {"amount": 5, "currency": "exalted"}
    for quote in result["plans"].values():
        assert type(quote["amount"]) is int and quote["amount"] > 0
    assert result["plans"].get("quick") != result["plans"]["market"]


def test_fractional_divine_and_sub_exalted_can_use_smaller_units():
    expensive = offers([(1, "divine")] * 4 + [(2, "divine")] * 4)
    assert sm.estimate(expensive, RATES)["plans"] == {
        "quick": {"amount": 1, "currency": "divine"},
        "market": {"amount": 450, "currency": "exalted", "equivalent": 1.5},
        "patient": {"amount": 2, "currency": "divine"},
    }
    cheap = offers([(1, "aug")] * 8 + [(1, "regal")])
    assert sm.estimate(cheap, RATES)["plans"]["market"] == {"amount": 1, "currency": "aug", "equivalent": .26}


def test_fractional_sides_can_switch_independently_and_never_cross():
    plans = sm._plans({"quick": 2.52, "market": 3, "patient": 3.38, "currency": "exalted"}, RATES)
    assert plans["quick"] == {"currency": "regal", "amount": 3, "equivalent": 2.52}
    assert plans["market"] == {"currency": "exalted", "amount": 3}
    assert plans["patient"] == {"currency": "aug", "amount": 13, "equivalent": 3.38}
    narrow = sm._plans({"quick": 3, "market": 3.01, "patient": 3.02, "currency": "exalted"},
                       {"exalted": 1, "regal": .75})
    assert narrow == {"market": {"currency": "exalted", "amount": 3}}


def test_integer_prices_stay_in_the_listed_currency_even_with_identical_equivalents():
    raw = offers([(2, "exalted")] * 3 + [(3, "exalted")] * 3 + [(4, "exalted")] * 3)
    assert sm.estimate(raw, {**RATES, "regal": .5})["plans"] == {
        key: {"currency": "exalted", "amount": n}
        for key, n in (("quick", 2), ("market", 3), ("patient", 4))
    }


def test_old_fractional_history_is_displayed_in_whole_units_without_changing_the_file(tmp_path):
    path = tmp_path / "history.json"
    history = SaleHistory(path)
    plans = {key: {"amount": n, "currency": "exalted"}
             for key, n in (("quick", 3), ("market", 3.5), ("patient", 4))}
    history.append(1, {}, None, {"decision": "list", "market": {"plans": plans}})
    saved = path.read_bytes()
    assert history.read()[0]["sale"]["market"]["plans"] == {
        "quick": {"amount": 3, "currency": "exalted"},
        "market": {"amount": 4, "currency": "exalted"},
    }
    assert path.read_bytes() == saved


def test_price_floor_uses_a_labeled_whole_currency_discount_and_no_fake_premium():
    raw = offers([(1, "exalted")] * 19 + [(1, "regal")], total=8123)
    result = sm.estimate(raw, RATES)
    assert result["plans"] == {
        "quick": {"amount": 1, "currency": "regal", "discount": 16, "equivalent": 0.84},
        "market": {"amount": 1, "currency": "exalted"},
    }
    assert result["price"]["listings"] == 20
    assert result["exchange"] == {"amount": 0.84, "currency": "regal"}
    assert result["liquidity"]["level"] == "low"
    assert result["liquidity"]["reason"] == "competition"
    assert "observations" not in result and "plans" not in raw
    assert raw["price"]["listings"] == 19  # no cache mutation


def test_no_rate_or_too_cheap_conversion_never_manufactures_three_prices():
    raw = offers([(1, "exalted")] * 20)
    for rates in ({}, {"exalted": 1, "regal": 0.6}):
        result = sm.estimate(raw, rates)
        assert result["plans"] == {"market": {"amount": 1, "currency": "exalted"}}
    expensive = sm.estimate(offers([(1, "divine")] * 12), RATES)
    assert expensive["plans"] == {"market": {"amount": 1, "currency": "divine"}}
    assert expensive["quote_basis"]["merged"] == ["quick", "patient"]


def test_mixed_prices_compared_only_with_complete_rates_and_preserve_guards():
    raw = offers([(15, "exalted")] * 5 + [(1, "chaos")] * 5)
    assert not sm.estimate(raw, {})["plans"]
    mixed = sm.estimate(raw, RATES)
    assert mixed["price"]["median"] == 15 and mixed["price"]["listings"] == 10
    assert mixed["plans"]["market"]["currency"] == "exalted"
    for samples, partial in [([(1, "exalted")] * 4, False),
                             ([(1, "exalted")] * 10, True),
                             ([(1, "exalted")] * 5 + [(1, "divine")] * 5, False)]:
        result = sm.estimate(offers(samples, partial=partial), RATES)
        assert not result["plans"] and result["liquidity"]["level"] == "unknown"


@pytest.mark.parametrize("hours,level", [(3, "high"), (42, "medium"), (120, "low"), (None, "unknown")])
def test_liquidity_is_a_listing_signal_with_age_coverage(hours, level):
    market = sm.estimate(offers([(n, "exalted") for n in range(20, 30)], hours=hours), {})
    assert market["liquidity"]["level"] == level
    assert market["plans"]["quick"]["amount"] == 23
    assert market["plans"]["patient"]["amount"] == 27


def test_rates_finite_by_league_and_cached(monkeypatch):
    calls = []
    payload = {"lines": [{"id": "divine", "primaryValue": 1}, {"id": "exalted", "primaryValue": .005},
                         {"id": "bad", "primaryValue": float("inf")}, {"id": "negative", "primaryValue": -2}]}
    def fetch(league):
        calls.append(league)
        return payload
    monkeypatch.setattr(sm, "_fetch", fetch)
    monkeypatch.setattr(sm, "_cache", {})
    async def run():
        a, b = await asyncio.gather(sm.rates_for("A"), sm.rates_for("A"))
        assert a == b == {"exalted": 1, "divine": 200}
        await sm.rates_for("B")
    asyncio.run(run())
    assert sorted(calls) == ["A", "B"]


def test_history_is_excluded_from_release_updates():
    assert is_protected_path("backend/data/sale_history.json")
    assert is_protected_path("backend/data/sale_history.tmp")


def test_history_is_limited_sorted_persistent_and_only_keeps_appraisal_fields(tmp_path):
    path = tmp_path / "history.json"
    h = SaleHistory(path)
    for i in reversed(range(105)):
        h.append(i + 1, {"name": str(i), "base_type": "Ring", "raw": "private text"}, None,
                 {"pending": False, "decision": "list", "ai": True,
                  "market": {"league": "A", "cheapest": ["private seller"], "url": "private link"}})
    rows = SaleHistory(path).read()
    assert len(rows) == 100 and rows[0]["name"] == "104" and rows[-1]["name"] == "5"
    assert "private" not in path.read_text()
    h.clear()
    h.append(50, {"name": "old"}, None, {"decision": "list"})
    assert not h.read()
    path.write_text("malformed")
    assert not h.read()
