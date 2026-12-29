from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import main
from app.item_sale import sale_snapshot
from app.sale_demand import evidence
from app.sale_history import SaleHistory
from app.sale_market import estimate
from app.tools.trade_price import summarize_listings


def appraisal(prices, *, own=224, other=266, age=4, total=10000, rates=None, history=(), mods=None, quick=None):
    offers = [{"listing": {"price": {"currency": "exalted", "amount": n},
                           "indexed": (datetime.now(timezone.utc) - timedelta(hours=age)).isoformat()},
               "item": {"extended": {"dps": other}, "explicitMods": mods or []}} for n in prices]
    raw = {**summarize_listings(offers, total), "league": "Test"}
    if quick:
        raw["targets"]["quick"] = quick
    market = estimate(raw, rates or {})
    signals = evidence(raw, market, rates or {}, {"explicits": []},
                       {"item_class": "Crossbows", "rarity": "Rare", "dps": {"total_dps": own}},
                       {"min_dps": 200})
    return sale_snapshot({"market": market, "ai": True, "decision": "list",
                          "_signals": signals, "_history": history}, pending=False)


def test_dominated_at_market_but_not_at_one_regal():
    sale = appraisal([1] * 20, quick=.83, rates={"exalted": 1, "regal": .83})
    assert sale["decision"] == "list"
    assert sale["outlook"]["tiers"]["market"]["stronger"] == 20
    assert sale["outlook"]["tiers"]["quick"]["stronger"] == 0
    assert sale["outlook"]["tiers"]["quick"]["chance"] == "medium"
    assert sale["outlook"]["pick"] == "quick" and sale["outlook"]["reason"] == "trial"
    assert sale["market"]["plans"]["quick"]["currency"] == "regal"
    assert "_signals" not in sale and "_history" not in sale


def test_floor_and_missing_evidence_are_distinct():
    cheap = appraisal([1] * 20, own=330, rates={"exalted": 1, "regal": 1.1})
    assert cheap["decision"] == "skip" and cheap["outlook"]["reason"] == "floor"
    assert appraisal([1] * 20)["decision"] == "skip"  # No competitive discount available.
    for market in ({"error": "rate_limited"}, {"reference_count": 8}, {}):
        sale = sale_snapshot({"ai": True, "decision": "skip", "market": market}, pending=False)
        assert sale["decision"] == "check"


def test_weak_ai_and_old_higher_offers_do_not_veto_a_competitive_trial():
    sale = appraisal([1] * 20, age=96, quick=.91, rates={"exalted": 1, "regal": .91})
    snap = sale_snapshot({"ai": True, "decision": "skip", "buyer_fit": "weak",
                          "market": sale["market"], "_signals": sale["outlook"]}, pending=False)
    assert snap["decision"] == "list" and snap["outlook"]["pick"] == "quick"
    assert snap["outlook"]["tiers"]["market"]["chance"] == "low"


def test_three_currencies_are_ordered_by_value_and_low_competition_has_an_edge():
    sale = appraisal([3] * 11 + [4] * 9, own=330, total=26, rates={"exalted": 1, "alch": 1.177})
    d = sale["outlook"]
    assert sale["decision"] == "list" and d["pick"] == "market"
    assert [d["tiers"][k]["cheaper"] for k in ("quick", "market", "patient")] == [0, 11, 11]
    assert d["tiers"]["quick"]["chance"] == "high"
    assert d["after"] == "quick"


def test_identical_cheap_listings_alone_do_not_prove_no_demand():
    sale = appraisal([1] * 20, own=0, other=0)
    assert sale["decision"] == "check"
    assert sale["outlook"]["tiers"]["market"]["chance"] == "unknown"
    assert not appraisal([2, 3]).get("outlook")


def test_stale_competitors_and_no_meaningful_advantage():
    sale = appraisal([1] * 20, own=265, age=96)
    assert sale["decision"] == "skip" and sale["outlook"]["old"] == 20


def test_history_feedback_scope_and_24h_boundary():
    first = appraisal([4] * 10, own=270, total=21)
    def row(status="sold", hours=20, price=4, league="Test"):
        return {"sale": {**first, "market": {**first["market"], "league": league}},
                "outcome": {"status": status, "hours": hours, "amount": price, "currency": "exalted"}}
    ignored = [row("removed"), row("unsold", 23), row(price=30), row(league="Other")]
    sale = appraisal([4] * 10, own=270, total=21, history=ignored + [row("unsold", 24)] * 3)
    tier = sale["outlook"]["tiers"]["market"]
    assert tier["trials"] == 3 and tier["wins"] == 0 and tier["chance"] == "low"
    positive = appraisal([4] * 10, own=270, total=21, history=[row(hours=24)] * 3)
    assert positive["outlook"]["tiers"]["market"]["wins"] == 3
    assert positive["outlook"]["tiers"]["market"]["chance"] == "high"


@pytest.mark.parametrize("filter_key,stat,trade", [
    ("min_pdps", "physical_dps", "pdps"), ("min_edps", "elemental_dps", "edps"),
])
def test_only_the_selected_dps_can_beat_the_item(filter_key, stat, trade):
    raw = summarize_listings([{"listing": {"price": {"currency": "exalted", "amount": 1}},
                               "item": {"extended": {"dps": 800, trade: 170}}}] * 8, 8)
    stats = evidence(raw, estimate(raw, {}), {}, {}, {"dps": {"total_dps": 300, stat: 220}}, {filter_key: 195})
    assert stats["ahead"] == 8 and stats["behind"] == 0


def test_armour_outcomes_need_matching_stats_and_strength():
    def chest(res, life=100):
        lines = [f"+{life} to maximum Life", f"+24% to {res} Resistance"]
        rows = [{"listing": {"price": {"currency": "exalted", "amount": 4}},
                 "item": {"explicitMods": lines}}] * 8
        raw = {**summarize_listings(rows, 20), "league": "Test"}
        market = estimate(raw, {})
        signals = evidence(raw, market, {}, {"explicits": lines}, {"item_class": "Body Armours", "rarity": "Rare"},
                           {"stats": lines, "min_armour": 1100})
        history = [{"outcome": {"status": "sold", "amount": 4, "currency": "exalted", "hours": 3},
                    "sale": {"market": market, "outlook": reference}}] * 3 if reference else []
        return sale_snapshot({"market": market, "decision": "list", "ai": True,
                              "_signals": signals, "_history": history}, pending=False)["outlook"]

    reference = None
    reference = chest("Fire")
    assert reference["compared"] == 8
    assert chest("Fire", 110)["tiers"]["market"]["wins"] == 3
    assert not chest("Cold")["tiers"]["market"]["trials"]
    assert not chest("Fire", 170)["tiers"]["market"]["trials"]


def test_outcome_endpoint_persists_edits_validates_and_clears(tmp_path, monkeypatch):
    hist = SaleHistory(tmp_path / "history.json")
    monkeypatch.setattr(main.overlay_hub, "sale_history", hist)
    hist.append(10.5, {}, None, appraisal([3] * 8))
    client = TestClient(main.app)
    url = "/api/overlay/sale-history/outcome"
    data = {"at": 10.5, "status": "sold", "amount": 3, "currency": "exalted", "hours": 5}
    assert client.put(url, json=data, headers={"Origin": "https://evil.example"}).status_code == 403
    for patch in ({"amount": 0}, {"amount": 1.5}, {"hours": -1}, {"currency": "bad"}, {"status": "other"}):
        assert client.put(url, json={**data, **patch}).status_code == 422
    assert client.put(url, json=data).status_code == 200
    assert SaleHistory(tmp_path / "history.json").read()[0]["outcome"]["amount"] == 3
    assert client.put(url, json={**data, "status": "unsold", "hours": 30}).status_code == 200
    assert hist.read()[0]["outcome"]["hours"] == 30
    assert client.put(url, json={"at": 10.5, "status": "removed"}).status_code == 200
    assert hist.read()[0]["outcome"] == {"status": "removed"}
    assert client.put(url, json={"at": 10.5, "status": "reset"}).status_code == 200
    assert "outcome" not in hist.read()[0]
    hist.clear()
    assert client.put(url, json=data).status_code == 404
