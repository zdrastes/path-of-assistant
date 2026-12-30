import asyncio
from types import SimpleNamespace
import threading
import time

from app import market_backfill as b

NOW = 1_798_000_000


def test_persistent_global_spacing_and_rotation(tmp_path):
    path = tmp_path/"db"
    counts = {("L","magic","axe"):1, ("L","normal","boots"):2}
    assert b.reserve(path,counts,NOW)["base_type"] == "boots"
    assert b.reserve(path,{("B","magic","ring"):1},NOW+899) is None
    assert b.reserve(path,counts,NOW+900)["base_type"] == "axe"
    assert b.reserve(path,counts,NOW+1800) is None
    assert b.reserve(path,counts,NOW+86400)["base_type"] == "boots"


def test_skip_without_fresh_merchant_or_during_block():
    ok = dict(current=True, status="waiting", received=NOW)
    assert b.allowed(ok,NOW)
    assert b.allowed(dict(ok, status="page"), NOW)
    assert not b.allowed(dict(ok, status="page", listing_error="limit"), NOW)
    assert not b.allowed(dict(ok, status="page", blocked=NOW+300), NOW)
    for change in (dict(status="limit"),dict(blocked=NOW+1),dict(received=NOW-151),
                   dict(listing_error="limit"),dict(current=False)):
        assert not b.allowed(dict(ok,**change), NOW)


def test_background_only_when_idle_and_only_for_weak_bases(tmp_path, monkeypatch):
    now = int(time.time())
    profile = dict(base="ruby", rarity="rare", corrupted=False)
    offer = dict(league="L", indexed=now-50, profile=profile)
    data = dict(paired=True, stash=dict(at=now, league="L", periods=["x:1","y:1"]),
                offers={"x:1":offer, "y:1":dict(offer, profile=dict(profile,base="other"))})
    analysis = dict(stamp=now,league="L",reviews={"x:1":dict(reference=dict(source="rarity")),
                                             "y:1":dict(reference=dict(source="similar"))})
    done = []
    store = SimpleNamespace(lock=threading.Lock(),path=tmp_path/"ledger",
                            monitor=dict(current=True,status="ok",received=now),
                            analysis=analysis,load=lambda:data,capture=done.append)
    monkeypatch.setattr(b.trade_price,"price_check_enabled",lambda:True)
    monkeypatch.setattr(b.trade_price,"GUARD",b.trade_price.RateGuard())
    monkeypatch.setattr(b.craft_cache,"_path",lambda:tmp_path/"cache.db")
    monkeypatch.setattr(b.hot_priority,"_until",0)
    async def price(spec):
        assert b.trade_queue.background.get()
        assert spec == dict(league="L", rarity="rare", base_type="ruby", corrupted=False)
        done.append("search")
        return {"league":"L"}
    monkeypatch.setattr(b.trade_price,"price_check",price)
    async def run():
        await b.tick(store)
        (tmp_path/"market-backfill.enabled").touch()
        store.monitor["blocked"]=now+300
        await b.tick(store)
        store.monitor.clear()
        store.monitor.update(current=True,status="ok",received=now)
        b.hot_priority.foreground()
        await b.tick(store)
        b.hot_priority._until=0
        data["stash"]["partial"]=True
        await b.tick(store)
        data["stash"]["partial"]=False
        assert not done
        await b.tick(store)
        await b.tick(store)
        assert not b.trade_queue.background.get()
    asyncio.run(run())
    assert done == ["search","L"]
