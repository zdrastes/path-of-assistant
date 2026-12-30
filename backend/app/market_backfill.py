"""Opt-in gap filling through the ordinary price checker. One search per 15 min globally."""
import asyncio
import logging
from collections import Counter
from contextlib import closing
import sqlite3
import time

from app import craft_cache, hot_priority, listing_priority, market_library, market_sources, trade_queue
from app.tools import trade_price

INTERVAL = 900


def allowed(monitor, now):
    return bool(monitor and monitor.get("current") and monitor.get("status") in ("ok", "waiting", "page")
                and not monitor.get("listing_error") and not monitor.get("history_error")
                and (monitor.get("blocked") or 0) <= now and 0 <= now-monitor.get("received", 0) <= 150)


def gaps(data, analysis, now):
    stash = data.get("stash") or {}
    league = stash.get("league")
    if (not data.get("paired") or not league or stash.get("partial") or not 0 <= now-stash.get("at", 0) <= 900
            or analysis.get("league") != league or analysis.get("stamp") != stash["at"]):
        return Counter()
    needed = Counter()
    for key in listing_priority.current(data, stash.get("periods", []), league):
        review = analysis.get("reviews", {}).get(key)
        if (not review or review.get("market") or (review.get("auto_forecast") or {}).get("price")
                or (review.get("reference") or {}).get("source") not in (None, "rarity")):
            continue
        p = data["offers"][key].get("profile") or {}
        if p.get("base") and p.get("rarity") in ("normal", "magic", "rare") and p.get("corrupted") is False:
            needed[league, p["rarity"], p["base"]] += 1
    return needed


def reserve(path, needed, now):
    if not needed:
        return None
    with closing(sqlite3.connect(path, timeout=.05)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS backfill(
            league TEXT, rarity TEXT, base TEXT, at REAL, PRIMARY KEY(league,rarity,base))""")
        last = {(l,r,b):t for l,r,b,t in db.execute("SELECT league,rarity,base,at FROM backfill")}
        if last and now-max(last.values()) < INTERVAL:
            return None
        key = min(needed, key=lambda k: (last.get(k, 0), -needed[k], k))
        if key in last and now-last[key] < 86400:
            return None
        db.execute("INSERT OR REPLACE INTO backfill VALUES(?,?,?,?)", (*key,now))
        db.execute("DELETE FROM backfill WHERE at<?", (now-30*86400,))
        return dict(league=key[0], rarity=key[1], base_type=key[2], corrupted=False)


def prepare(store, now):
    with store.lock:
        if not allowed(store.monitor, now):
            return None
        data = store.load()
        analysis = store.analysis
    spec = reserve(craft_cache._path(), gaps(data, analysis, now), now)
    return (spec, data.get("link"), data.get("account")) if spec else None


def persist(store, scope, raw):
    spec, link, account = scope
    with store.lock:
        data = store.load()
    if (not data.get("paired") or data.get("link") != link or data.get("account") != account
            or (data.get("stash") or {}).get("league") != spec["league"]
            or (data.get("stash") or {}).get("partial")):
        return 0
    now = time.time()
    # Persist exactly the fresh in-memory, seller-deduplicated window, not a
    # cached summary lacking identity/exclusion evidence or a training quote.
    observation = (raw.get("url"), raw.get("observed_at"))
    if not observation[0] or not isinstance(observation[1],(int,float)) or not 0 <= now-observation[1] <= 900:
        return 0
    rates = {**market_sources.cached(spec["league"]), "exalted":1}
    return market_library.remember(data, spec["league"], now, rates, observation=observation)


def idle(store):
    return (allowed(store.monitor, time.time()) and hot_priority.idle_for(30)
            and trade_price.price_check_enabled() and not trade_price._lock.locked()
            and not trade_queue.busy() and store.path.with_name("market-backfill.enabled").is_file())


async def tick(store):
    if not idle(store):
        return
    guard = trade_price.GUARD
    # Keep one full interactive appraisal in reserve. The checker rechecks its disk state.
    if guard.state_error or guard.check_wait() or guard.wait_needed("search", 2) or guard.wait_needed("fetch", 4):
        return
    scope = await asyncio.to_thread(prepare, store, time.time())
    if not scope or not idle(store):
        return
    spec = scope[0]
    token = trade_queue.background.set(True)
    try:
        raw = await trade_price.price_check(spec)
    finally:
        trade_queue.background.reset(token)
    if (raw.get("error") or raw.get("partial_limit") or (raw.get("reliability") or {}).get("partial")
            or raw.get("league") != spec["league"]):
        return
    await hot_priority.wait_for_idle()
    # Do not let a failed or delayed model/merchant refresh discard a completed search.
    saved = await asyncio.to_thread(persist, store, scope, raw)
    if saved is None:
        logging.getLogger(__name__).warning("Market backfill reference write unavailable")
    else:
        logging.getLogger(__name__).info("Market backfill anonymous asks: %d", saved)
    await asyncio.to_thread(store.capture, spec["league"])
