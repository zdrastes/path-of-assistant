"""Public aggregate prices only. No account, item text or private data leaves the PC."""
import asyncio
from contextlib import closing
from datetime import datetime
import sqlite3
import time
from urllib.parse import quote

import httpx
from app import craft_cache

SCOUT = "https://api.poe2scout.com/poe2/Leagues/"
EXCHANGE = "https://web.poecdn.com/api/currency-exchange/poe2/"
DAY = 86400
CURRENCIES = {
    "CurrencyAddModToRare": "exalted", "CurrencyModValues": "divine",
    "CurrencyRerollRare": "chaos", "CurrencyCorrupt": "vaal",
    "CurrencyUpgradeToRare": "alch", "CurrencyUpgradeMagicToRare": "regal",
    "CurrencyAddModToMagic": "aug", "CurrencyUpgradeToMagic": "transmute",
}


def connect():
    path = craft_cache._path().with_suffix(".training.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path, timeout=.5)


def prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS external_prices(
       league TEXT, source TEXT, name TEXT, base TEXT, at INT, ex REAL, volume REAL,
       PRIMARY KEY(league,source,name,base,at))""")
    db.execute("CREATE INDEX IF NOT EXISTS feed_at ON external_prices(league,source,at DESC)")
    db.execute("""CREATE TABLE IF NOT EXISTS learning_rows(
        league TEXT, source TEXT, kind TEXT, category TEXT, base TEXT, rarity TEXT, at INT,
        rolls TEXT, ex REAL, hours REAL, PRIMARY KEY(league,kind,category,base,rarity,at,rolls))""")
    db.execute("CREATE INDEX IF NOT EXISTS import_at ON learning_rows(league,at DESC)")


def exchange_rows(data, league, hour):
    if data["next_change_id"] != hour + 3600:
        return []
    rows = []
    for market in data["markets"]:
        if market.get("league") != league:
            continue
        volume = {CURRENCIES.get(k.rsplit("/", 1)[-1]): v for k, v in market["volume_traded"].items()}
        if not volume.get("exalted") or None in volume or len(volume) != 2:
            continue
        unit = next(k for k in volume if k != "exalted")
        if volume[unit] > 0:
            rows.append((league, "ggg", unit, "", hour, volume["exalted"]/volume[unit], volume[unit]))
    return rows


def scout_rows(data, league, now, currency):
    rows = []
    for row in data["Items"]:
        name = row.get("ApiId" if currency else "Name")
        base = "" if currency else row.get("Type")
        if not name or base is None:
            continue
        for record in [*(row.get("PriceLogs") or []), {"Price": row.get("CurrentPrice")}]:
            if not isinstance(record, dict):
                continue
            value = record.get("Price")
            if type(value) not in (int, float) or not 0 < value < 1e12:
                continue
            try:
                at = int(datetime.fromisoformat(record["Time"]).timestamp()) if record.get("Time") else now
            except (TypeError, ValueError, OverflowError):
                continue
            if now - DAY*30 <= at <= now:
                kind = "scout" if currency else "unique"
                rows.append((league, kind, name.casefold(), base.casefold(), at, value, None))
    return rows


def save(rows):
    if not rows:
        return
    with closing(connect()) as db, db:
        prepare(db)
        db.executemany("INSERT OR REPLACE INTO external_prices VALUES (?,?,?,?,?,?,?)", rows)
        db.execute("DELETE FROM external_prices WHERE at<?", (time.time()-30*DAY,))


def cached(league, unique=None, base=None):
    if not league:
        return {}
    try:
        now = time.time()
        with closing(connect()) as db:
            if unique:
                rows = db.execute("""SELECT base,ex,at FROM external_prices WHERE league=? AND source='unique'
                    AND name=? AND at BETWEEN ? AND ? ORDER BY at DESC""",
                    (league, unique.casefold(), now-2*DAY, now)).fetchall()
                if not rows or (not base and len({r[0] for r in rows}) != 1):
                    return {}
                match = next((r for r in rows if not base or base.casefold() == r[0]), None)
                if not match:
                    return {}
                return dict(ex=round(match[1], 3), at=match[2], league=league)
            from app.sale_market import RateBook
            result = RateBook()
            for source, name, at, ex, volume in db.execute("""SELECT source,name,at,ex,volume FROM external_prices
                    WHERE league=? AND source IN ('ggg','scout') AND at BETWEEN ? AND ? ORDER BY at DESC""",
                    (league, now-6*3600, now)):
                if name in CURRENCIES.values() and (source == "scout" or volume >= 10):
                    result.setdefault(name, ex)
                    result.timestamps.setdefault(name, at)
            return result
    except (OSError, sqlite3.Error):
        return {}


async def fetch_feed(league, exchange, enabled):
    now = int(time.time())
    hour = (now//3600-1)*3600
    url = SCOUT + quote(league, safe="") + "/"
    async with httpx.AsyncClient(timeout=25, headers={"User-Agent": "PathOfAssistant/1.13.1 (github.com/zdrastes/path-of-assistant)"}) as client:
        async def get(link, **params):
            response = await client.get(link, params=params)
            response.raise_for_status()
            return await asyncio.to_thread(response.json)

        if exchange:
            data = await get(EXCHANGE + str(hour))
            await asyncio.to_thread(save, exchange_rows(data, league, hour))
            return
        for category in ("currency", "accessory", "armour", "weapon", "jewel", "flask", "map", "sanctum"):
            currency = category == "currency"
            for page in range(1, 16):
                if not enabled():
                    return
                try:
                    data = await get(url + ("Currencies" if currency else "Uniques") + "/ByCategory",
                                     category=category, page=page, perPage=50, referenceCurrency="exalted")
                except httpx.TimeoutException:
                    break  # Keep the last snapshot for this category and continue the other categories.
                if data["CurrentPage"] != page:
                    break
                await asyncio.to_thread(save, scout_rows(data, league, now, currency))
                await asyncio.sleep(.8)
                if page >= data["Pages"]:
                    break


async def watch(current_league, enabled, exchange):
    await asyncio.sleep(8 if exchange else 12)
    while True:
        wait = 300
        try:
            league = await asyncio.to_thread(current_league) if enabled() else ""
            if league:
                await fetch_feed(league, exchange, enabled)
                wait = 3650 - int(time.time()) % 3600 if exchange else 3*3600
        except httpx.HTTPStatusError as exc:
            retry = exc.response.headers.get("retry-after", "")
            wait = max(3600, int(retry) if retry.isdecimal() else 0)
        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error):
            wait = 1800
        await asyncio.sleep(wait)
