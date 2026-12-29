"""Local status and validated price import. No file paths or external URLs from the client."""
import asyncio
from contextlib import closing
import json
import sqlite3
import time

from fastapi import APIRouter, HTTPException, Request

from app import merchant, market_sources, price_training, training_data, market_journal, receipt_model
from app.tools.trade import cached_league
from app.tools.trade_price import price_check_enabled

router = APIRouter(prefix="/api/training")


def status():
    with merchant.store.lock:
        snapshot = merchant.store.load()
    league = cached_league() or snapshot.get("league", "")
    now = int(time.time())
    cutoff = now - 30*86400
    sales = [s for s in snapshot.get("sales", {}).values() if s["league"] == league and s["sold"] >= cutoff]
    history = merchant.overlay_hub.sale_history.evidence()
    outcomes = [r for r in merchant.examples(snapshot, now) if r["league"] == league]
    with closing(market_sources.connect()) as db, db:
        market_sources.prepare(db)
        feeds = {src: dict(count=count, at=stamp) for src,count,stamp in db.execute(
            "SELECT source,count(DISTINCT name),max(at) FROM external_prices WHERE league=? AND at>=? GROUP BY source",
            (league,cutoff))}
        imports = [dict(source=s, kind=k, count=n) for s,k,n in db.execute(
            "SELECT source,kind,count(*) FROM learning_rows WHERE league=? AND at>=? GROUP BY source,kind LIMIT 50",
            (league,cutoff))]
        exchanges = [dict(unit=k, ex=ex, volume=v) for k,ex,v in db.execute(
            "SELECT name,ex,volume FROM external_prices WHERE league=? AND source='ggg' AND at=? ORDER BY volume DESC",
            (league,feeds.get("ggg",{}).get("at",0)))]
        models = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='models'").fetchone():
            for category, rarity, at, encoded in db.execute(
                    "SELECT category,rarity,at,data FROM models WHERE league=? AND at>=?", (league,cutoff)):
                report = json.loads(encoded)
                using = bool(report.pop("model", None)) and at >= now-86400
                models.append(dict(category=category,rarity=rarity,at=at,using=using,**report))
    horizons = {}
    for h in ("24","48","72"):
        results = [r["horizons"][h] for r in outcomes if h in r["horizons"]]
        horizons[h] = dict(wins=sum(results), missed=len(results)-sum(results))
    from app.forecast_journal import links
    all_sales = list(snapshot.get("sales",{}).values())
    matched = links(history, [*all_sales, *snapshot.get("offers",{}).values()])
    accuracy = market_journal.accuracy(history=history, league=league, since=cutoff,
                                       rates={"exalted":1}, sales=all_sales, matched=matched)
    return dict(league=league, enabled=price_check_enabled(), running=price_training.running,
                personal=receipt_model.report(league) if snapshot.get("paired") else None,
                crafts=merchant.store.analysis.get("crafts",[])[:40] if snapshot.get("paired")
                and merchant.store.analysis.get("league")==league else [],
                error=price_training.error, feeds=feeds, imports=imports, exchanges=exchanges,
                models=sorted(models,key=lambda m:-m["count"]), horizons=horizons, accuracy=accuracy,
                sales=len(sales), profiles=sum(bool(s.get("profile")) for s in sales),
                timed=sum(bool(s.get("profile")) and s.get("elapsed") is not None for s in sales))


@router.get("")
def training_status(request: Request):
    merchant.guard_local(request)
    return status()


@router.post("/import")
async def upload(request: Request):
    merchant.guard_local(request)
    if request.headers.get("content-type","").split(";")[0] != "application/json":
        raise HTTPException(415)
    payload = bytearray()
    async for part in request.stream():
        payload.extend(part)
        if len(payload) > training_data.MAX_BYTES:
            raise HTTPException(413)
    try:
        body = json.loads(payload)
        if not isinstance(body,dict) or body.get("confirmed") is not True:
            raise ValueError
        league = await asyncio.to_thread(cached_league)
        if not league or body.get("league") != league or not isinstance(body.get("text"),str):
            raise ValueError
        result = await asyncio.to_thread(training_data.ingest, body["text"].encode(), body["source"], league)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        raise HTTPException(422, "Invalid source, league or data")
    if result.get("added"):
        price_training.WAKE.set()
    return result
