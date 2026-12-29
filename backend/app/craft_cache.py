"""Bounded local snapshots for resale calculations during a trade cooldown."""
import asyncio
from contextlib import closing
import json
import math
import sqlite3
import time

from app.tools import trade_price

TTL = 6 * 3600
MAX_SAMPLES = 256


def _path():
    return trade_price.STATE_PATH.with_suffix(".craft.sqlite3")


def _key(spec):
    query = {k: v for k, v in spec.items() if k != "league"}
    if query.get("stats"):
        query["stats"] = sorted(query["stats"], key=lambda s: json.dumps(s, sort_keys=True))
    return json.dumps(query, sort_keys=True, separators=(",", ":"))


def remember(spec, raw, rates):
    """Only store actual observations. Re-reading a fresh cache hit cannot renew its timestamp."""
    at, league = raw.get("observed_at"), raw.get("league")
    now = time.time()
    if (not league or not isinstance(at, (int, float)) or not 0 <= now - at < TTL
            or raw.get("error") or (raw.get("reliability") or {}).get("partial")
            or spec.get("rarity") not in {"normal", "magic", "rare", "unique"}
            or (spec["rarity"] == "unique" and not spec.get("item_name"))):
        return
    try:
        # Keep a real empty result too: a newer search with zero offers supersedes old prices.
        snapshot = {k: raw[k] for k in ("price", "targets", "total", "observations", "reliability") if k in raw}
        if not snapshot.get("observations") and snapshot.get("total") != 0:
            return
        snapshot["rate_times"] = getattr(rates, "timestamps", {})
        snapshot["rates"] = {k: v for k, v in rates.items() if isinstance(v, (int, float)) and 0 < v < 1e12}
        encoded = json.dumps(snapshot, allow_nan=False, separators=(",", ":"))
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=.1)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS quotes (league TEXT, query TEXT, at REAL, data TEXT,"
                       " PRIMARY KEY(league,query))")
            db.execute("INSERT INTO quotes VALUES (?,?,?,?) ON CONFLICT(league,query) DO UPDATE SET "
                       "at=excluded.at, data=excluded.data WHERE excluded.at > quotes.at",
                       (league, _key(spec), at, encoded))
            db.execute("DELETE FROM quotes WHERE at<=? OR at>? OR rowid IN "
                       "(SELECT rowid FROM quotes ORDER BY at DESC LIMIT -1 OFFSET ?)", (now - TTL, now + 60, MAX_SAMPLES))
            from app.market_journal import archive
            archive(db, league, spec, at, snapshot.get("observations"), snapshot["rates"])
    except (OSError, sqlite3.Error, TypeError, ValueError):
        pass  # The current live quote remains usable even on a read-only install.


def _compatible(wanted, stored, rows):
    """Reuse a slightly wider numeric search only if every offer meets the requested minima."""
    wanted, stored = dict(wanted), dict(stored)
    a, b = wanted.pop("stats", []), stored.pop("stats", [])
    level, old_level = wanted.pop("min_item_level", None), stored.pop("min_item_level", None)
    if wanted != stored or not rows:
        return False
    if level != old_level and not (level and old_level and 0 < level - old_level <= 2
                                  and all((r.get("item_level") or 0) >= level for r in rows)):
        return False
    if a == b:
        return True
    if "min_matches" in wanted or not a or len(a) != len(b) or not all(isinstance(s, str) for s in a + b):
        return False
    target, old = trade_price._rolls(a, {}), trade_price._rolls(b, {})
    if len(target) != len(a) or target.keys() != old.keys():
        return False
    for key, (_, minimum) in target.items():
        if minimum <= 0 or not minimum * .9 <= old[key][1] <= minimum:
            return False
        if not all(r.get("rolls", {}).get(key, -math.inf) >= minimum for r in rows):
            return False
    return True


def limited(result):
    return result.get("error") == "rate_limited" or result.get("partial_limit")


def recover(spec, limit):
    """Use one sample, never concatenate overlapping searches or assume the league."""
    league = limit.get("league") or spec.get("league")
    if not limited(limit):
        return limit
    return lookup(spec, league, limit)


def lookup(spec, league, limit):
    if not league or (spec.get("league") or league) != league:
        return limit
    try:
        path = _path()
        if not path.is_file():
            return limit
        now, key = time.time(), _key(spec)
        wanted = json.loads(key)
        with closing(sqlite3.connect(path, timeout=.1)) as db:
            for query, at, encoded in db.execute(
                "SELECT query,at,data FROM quotes WHERE league=? AND at>? AND at<=? "
                "ORDER BY (query=?) DESC, at DESC", (league, now - TTL, now, key)
            ):
                if query != key and wanted.get("rarity") == "unique":
                    continue
                stored = json.loads(query)
                if query != key and any(stored.get(k) != wanted.get(k) for k in ("rarity", "base_type", "category")):
                    continue
                data = json.loads(encoded)
                rows = data.get("observations") or []
                if query != key and not _compatible(wanted, stored, rows):
                    continue
                if (not data.get("price") or len(rows) < 3 or data["reliability"]["partial"]
                        or not all(0 < r["amount"] < 1e12 and r["currency"] for r in rows)):
                    return limit
                return dict(data, league=league, cached=True, saved_age=int(now - at),
                            retry_after_seconds=limit.get("retry_after_seconds", 0))
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, AttributeError):
        pass
    return limit


async def peer_price(spec, sale, fetch):
    """When the base was already limited, look up the outcome locally without another request."""
    market = sale.get("market") or {}
    if "saved_age" in market:
        result = dict(error="rate_limited", league=spec["league"],
                      retry_after_seconds=market.get("retry_after_seconds", 0))
    else:
        result = await fetch(spec)
    if limited(result):
        sale["_retry"] = max(sale.get("_retry", 0), result.get("retry_after_seconds") or 0)
        result = await asyncio.to_thread(recover, spec, result)
    elif result.get("observed_at"):
        await asyncio.to_thread(remember, spec, result, (sale.get("_basis") or (None, {}))[1])
    if "saved_age" in result:
        sale["_peer_age"] = max(result["saved_age"], sale.get("_peer_age", 0))
    return result


def annotate(card, sale):
    market = sale.get("market") or {}
    card["retry"] = max(card.get("retry", 0), sale.get("_retry", 0))
    if "saved_age" in market or "_peer_age" in sale:
        card["saved_age"] = max(market.get("saved_age", 0), sale.get("_peer_age", 0))
        card["saved_rates"] = bool(market.get("saved_rates"))
