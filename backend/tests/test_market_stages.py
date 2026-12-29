"""Stages 7–10, offline fixtures. No game, CLI, user archive or trade access."""
import asyncio
import sqlite3
import time
from unittest.mock import AsyncMock

import pytest

from app import craft_cache, local_appraisal, main, market_journal, trade_queue, training_data
from app.item_sale import sale_snapshot
from app.overlay_state import OverlayHub
from app.tools import trade_price as trade

SPEC = dict(category="Body Armours", rarity="rare", corrupted=False, required_stats=["Immune to Curses (implicit)"])
ITEM = dict(base_name="Venerated Vestments", explicits=[])
PARSED = dict(base_type=ITEM["base_name"], rarity="Rare", defences=dict(armour=360, energy_shield=120),
              implicits=["Immune to Curses"])


def armour(n, immune=True, price=12):
    return [dict(listing=dict(account=dict(name=f"seller-{i}-{immune}"), price=dict(currency="exalted",amount=price)),
                 item=dict(baseType="Other Armour" if i%2 else ITEM["base_name"], ilvl=65,
                           implicitMods=["Immune to Curses"] if immune else [],
                           extended=dict(ar=350+i, es=115+i))) for i in range(n)]


@pytest.fixture
def archive(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    monkeypatch.setattr(craft_cache, "_path", lambda: path)
    monkeypatch.setattr(training_data, "samples", lambda *_: [])
    monkeypatch.setattr(training_data, "imported", lambda *_: [])
    monkeypatch.setattr(main, "cached_league", lambda: "Test")
    monkeypatch.setattr(main, "sale_search", lambda *_: SPEC)
    monkeypatch.setattr(main, "price_check_enabled", lambda: False)
    monkeypatch.setattr(main, "price_check", AsyncMock(side_effect=AssertionError("network")))
    monkeypatch.setattr(main, "_sale_advice", AsyncMock(return_value={}))
    monkeypatch.setattr(main.merchant.store, "feedback", lambda: [])
    monkeypatch.setattr(main, "overlay_hub", OverlayHub(tmp_path / "prefs.json"))
    return path


def seed(path, control=6):
    now = time.time()
    with sqlite3.connect(path) as db:
        for i in (0, 1):
            for immune, n, amount in [(True, 8, 12), (False, control, 5)]:
                raw = trade.summarize_listings(armour(n, immune, amount), n)
                market_journal.archive(db, "Test", SPEC if immune else dict(SPEC, required_stats=[]),
                                       now-120-i, raw["observations"], {})


@pytest.mark.parametrize("filled", [True, False])
def test_local_card_works_even_with_network_disabled(archive, filled):
    if filled:
        seed(archive)
    hub = main.overlay_hub
    hub.record_comparison("example", {"sale":{"pending":True}})
    asyncio.run(main._appraise_sale("example",hub.latest_comparison_meta["comparison_id"],PARSED,
                                     ITEM,None,{"craft":{}, "ai":False},{},time.time()))
    result = hub.latest_comparison["sale"]
    main.price_check.assert_not_awaited()
    assert result["market"]["error"] == "price_check_disabled"
    if filled:
        p = result["prediction"]
        assert p["median"] == 12 and p["count"] == 8 and p["age"] >= 120 and p["bases"] == 2
        assert p["effects"] == [dict(stat="Immune to Curses", delta=7, count=6)]
        assert result["price_reason"]["local"]
    else:
        assert result["archive_status"] == "empty" and not result.get("prediction")


def test_unknown_premium_is_not_inferred_from_one_control(archive):
    seed(archive, 1)
    result = local_appraisal.predict("Test",ITEM,PARSED,SPEC)
    assert not result["effects"] and "Immune to Curses" in result["unknown"]
    assert not local_appraisal.predict("Other",ITEM,PARSED,SPEC)


def test_plain_receipts_cannot_shift_an_immune_item(archive):
    seed(archive)
    prediction = local_appraisal.predict("Test",ITEM,PARSED,SPEC)
    plain = dict(profile=dict(base=ITEM["base_name"].casefold(),rarity="rare",corrupted=False,
                 rolls=prediction["_features"],groups={"implicit":[]}),league="Test",
                 amount=1,currency="exalted",sold=True,outcome=True)
    assert local_appraisal.personalize(prediction,[plain]*6,ITEM,PARSED) == prediction


def test_dismiss_is_independent_of_timing_database(archive, monkeypatch):
    from fastapi.testclient import TestClient
    events = []
    monkeypatch.setattr(main.app.state,"dismiss_appraisal",events.append)
    monkeypatch.setattr(main.appraisal_timings,"DB",archive.parent)
    req = dict(key="alt_e",started_ms=1,cache="cold",id="a"*32)
    url = "/api/overlay/timings/dismiss"
    client = TestClient(main.app, base_url="http://127.0.0.1:8765", client=("127.0.0.1",50000))
    assert client.post(url, json=req, headers={"Origin":"https://other.invalid"}).status_code == 403
    assert client.post(url, json=req).is_success and events == [req["id"]]


def test_cancelled_second_fetch_never_caches_partial(monkeypatch):
    guard = trade.RateGuard()
    link = dict(url="test",league="Test",warnings=[],query={})
    batch = {"result":[{"listing":{"price":{"amount":1,"currency":"exalted"}}}]*10}
    request = AsyncMock(side_effect=[({"result":[str(i) for i in range(20)]},None),
                                     (batch,None),(None,{"error":"cancelled"})])
    monkeypatch.setattr(trade, "_request", request)
    result = asyncio.run(trade._locked_price_check(link,["test"],object(),guard))
    assert result["error"] == "cancelled" and not guard.cache


def test_live_cohort_filters_unrelated_bases_before_requesting_more(archive,monkeypatch):
    raw = dict(trade.summarize_listings(armour(8) + armour(8,False,5), 5000),league="Test")
    monkeypatch.setattr(main, "price_check_enabled", lambda: True)
    monkeypatch.setattr(main, "price_check", AsyncMock(return_value=raw))
    monkeypatch.setattr(main, "_sale_rates", AsyncMock(return_value=("Test",{})))
    result = asyncio.run(main._sale_market_lookup(ITEM,PARSED,None,lambda _: None))["market"]
    assert main.price_check.await_count == 1
    assert result["peer_bases"] == 2 and result["incompatible"] == 8
    assert result["price"]["median"] == 12 and len(raw["observations"]) == 16


def test_weapon_function_uses_granted_skill_dps_and_speed():
    parsed = dict(granted_skills=["Grants Skill: Level 13 Fireball"], dps=dict(physical_dps=180),
                  properties=dict(attacks_per_second=1.5))
    offers = []
    for i in range(15):
        offers.append(dict(listing=dict(account=dict(name=str(i)),price=dict(currency="exalted",amount=2 if i<10 else 12)),
                           item=dict(extended=dict(pdps=180+i),grantedSkills=[dict(name="Spark" if i<5 else "Fireball")],
                                     properties=[dict(name="Attacks per Second",values=[["1.0" if 5<=i<10 else "1.5",0]])])))
    spec = dict(rarity="rare",min_pdps=160)
    raw = trade.summarize_listings(offers, 15)
    result = local_appraisal.nearest(raw,spec,{},parsed)
    assert result["price"]["median"] == 12 and result["price"]["listings"] == 5
    assert result["incompatible"] == 10
    thin = local_appraisal.nearest(trade.summarize_listings(offers[8:11],3),spec,{},parsed)
    assert thin["price"]["listings"] == 1 and thin["price"]["median"] == 12
    assert not local_appraisal.nearest(trade.summarize_listings(offers[:5],5),spec,{},parsed)["price"]


def test_price_change_and_ai_independence():
    market = dict(league="Test",price=dict(listings=8,median=12,currency="exalted"),
                  plans={"market":dict(amount=12,currency="exalted")}, reliability=dict(sellers=8))
    data = dict(_first_price={"ex":5}, decision="list", market=market,
                _prediction=dict(league="Test",median=5,count=12,confidence="medium"))
    result = sale_snapshot(data,pending=True)
    assert result["price_reason"]["previous_ex"] == 5 and result["price_reason"]["ex"] == 12
    final = sale_snapshot(dict(data,ai=True,_vote="skip"),pending=False)
    assert result["market"] == final["market"] and result["price_reason"] == final["price_reason"]
    single = dict(market,price=dict(listings=1,median=99,currency="exalted"),plans={},reliability=dict(sellers=1))
    assert sale_snapshot(dict(data,market=single),pending=False)["price_reason"]["local"]
    stale = dict(data["_prediction"], age=2*86400)
    assert not sale_snapshot(dict(data,market=single,_prediction=stale),pending=False)["price_reason"]["local"]


def test_priority_cancel_and_shared_filter_results(monkeypatch):
    async def run():
        sent = []
        gate = asyncio.Event()
        async def search(spec,*_):
            sent.append(spec["league"])
            await gate.wait()
            return {"observations":[{"amount":3}]}
        monkeypatch.setattr(trade, "price_check_enabled", lambda:True)
        monkeypatch.setattr(trade, "_search", search)
        def request(name,stats=None):
            return asyncio.create_task(trade.price_check(dict(league=name,stats=stats or [])))
        first = request("first")
        await asyncio.sleep(.01)
        token = trade_queue.background.set(True)
        bg = request("background")
        trade_queue.background.reset(token)
        gone = request("gone")
        a,b,c = request("new",["a","b"]),request("new",["b","a"]),request("new",["a","b"])
        await asyncio.sleep(0)
        gone.cancel()
        c.cancel()
        gate.set()
        x,y,*_ = await asyncio.gather(a,b,first,bg)
        assert sent == ["first","new","background"]
        x["observations"].clear()
        assert y["observations"] and not trade_queue._queues
    asyncio.run(run())


def test_no_search_during_cooldown(monkeypatch):
    guard = trade.RateGuard(state_path=None)
    guard.block(60)
    monkeypatch.setattr(trade, "price_check_enabled", lambda:True)
    monkeypatch.setattr(trade, "_memory_trade_data",lambda:None)
    load = AsyncMock(side_effect=AssertionError("should be offline"))
    monkeypatch.setattr(trade, "load_trade_data", load)
    result = asyncio.run(trade.price_check(SPEC,guard=guard))
    assert result["error"] == "rate_limited"
    load.assert_not_awaited()


def test_dismissal_and_new_card_reject_late_response(archive, monkeypatch):
    async def run():
        hub = main.overlay_hub
        ready = asyncio.Event()
        async def delayed(*_):
            ready.set()
            await asyncio.sleep(30)
        monkeypatch.setattr(main, "_sale_market", delayed)
        hub.record_comparison("shield",{"sale":{"pending":True}})
        old = hub.latest_comparison_meta["comparison_id"]
        task = asyncio.create_task(main._appraise_sale("shield",old,PARSED,ITEM,None,{"craft":{}},{},time.time()))
        monkeypatch.setattr(main,"_appraisals",{task:"old"})
        await ready.wait()
        main._dismiss_appraisal("other")
        assert not task.cancelling()
        hub.record_comparison("ring",{"name":"ring"})
        main._dismiss_appraisal("old")
        await asyncio.gather(task,return_exceptions=True)
        assert task.cancelled() and hub.latest_comparison == {"name":"ring"}
        await main.overlay_clear_comparison_endpoint()
        assert not hub.update_sale(old,{"pending":False}) and hub.latest_comparison is None
    asyncio.run(run())
