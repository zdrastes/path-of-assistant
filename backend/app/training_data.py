"""Strict, local-only import. The source label is supplied by the user, not independently verified."""
from contextlib import closing
import csv
from datetime import datetime
import io
import json
import sqlite3
import time

from app.market_sources import DAY, connect, prepare

MAX_BYTES = 4_000_000
FIELDS = {"league", "category", "base", "rarity", "kind", "at", "rolls", "ex", "hours", "corrupted"}


def _text(x, limit=120):
    if not isinstance(x, str) or not x.strip() or len(x) > limit or not x.isprintable():
        raise ValueError
    return x.strip()


def _validate(row, league, source, now):
    if not isinstance(row, dict) or set(row)-FIELDS or row["league"] != league:
        raise ValueError
    if row["rarity"] not in ("rare", "magic") or row["kind"] not in ("ask", "sold", "unsold"):
        raise ValueError
    if row.get("corrupted") not in (False, "false", "0"):
        raise ValueError
    stamp = row["at"]
    if isinstance(stamp, str) and not stamp.isdecimal():
        parsed = datetime.fromisoformat(stamp)
        if not parsed.tzinfo:
            raise ValueError
        stamp = parsed.timestamp()
    at, ex = int(stamp), float(row["ex"])
    if not now-30*DAY <= at <= now or not .001 <= ex < 1e9:
        raise ValueError
    hours = None if row.get("hours") in ("", None) else float(row["hours"])
    if hours is not None and (not 0 <= hours <= 720 or row["kind"] == "ask"):
        raise ValueError
    if row["kind"] == "unsold" and (hours is None or hours < 24):
        raise ValueError
    rolls = row["rolls"]
    if isinstance(rolls, str):
        rolls = json.loads(rolls)
    if not isinstance(rolls, dict) or not 1 <= len(rolls) <= 40:
        raise ValueError
    for key, value in rolls.items():
        _text(key, 180)
        if type(value) not in (int, float) or not 0 < value < 1e9:
            raise ValueError
    encoded = json.dumps({k: float(v) for k,v in rolls.items()}, sort_keys=True)
    return (league, source, row["kind"], _text(row["category"]), _text(row["base"]), row["rarity"],
            at, encoded, ex, hours)


def ingest(payload, source, league):
    if not league or len(payload) > MAX_BYTES or not _text(source, 80):
        raise ValueError
    data = payload.decode("utf-8-sig").strip()
    if data.startswith("["):
        records = json.loads(data)
    else:
        reader = csv.DictReader(io.StringIO(data))
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError
        records = reader
    rows = []
    now = int(time.time())
    for i, record in enumerate(records, 1):
        try:
            if i > 10000:
                raise ValueError
            rows.append(_validate(record, league, source.strip(), now))
        except (TypeError, KeyError, ValueError, OverflowError, RecursionError):
            return {"invalid": i}
    if not rows:
        raise ValueError
    with closing(connect()) as db, db:
        prepare(db)
        db.execute("DELETE FROM learning_rows WHERE at<?", (now-30*DAY,))
        before = db.total_changes
        db.executemany("INSERT OR IGNORE INTO learning_rows VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
        added = db.total_changes - before
        if db.execute("SELECT COUNT(*) FROM learning_rows").fetchone()[0] > 100000:
            raise ValueError
    return {"added": added, "duplicates": len(rows)-added}


def imported(league, now, category=None, rarity=None, base=None):
    if not league:
        return []
    sql = "SELECT kind,category,base,rarity,at,rolls,ex,hours FROM learning_rows WHERE league=? AND at BETWEEN ? AND ?"
    args = [league, now-30*DAY, now]
    if rarity:
        sql += " AND rarity=? AND (category=? OR base=?)"
        args.extend([rarity, category, base])
    try:
        with closing(connect()) as db:
            return db.execute(sql+" ORDER BY at DESC LIMIT "+("400" if rarity else "20000"), args).fetchall()
    except (sqlite3.Error, OSError):
        return []


def feedback(rows, league):
    records = []
    for kind, _, base, rarity, _, encoded, ex, hours in rows:
        if kind == "ask":
            continue
        sold = kind == "sold"
        horizons = {str(h): sold and hours <= h for h in (24,48,72)
                    if hours is not None and (sold or hours >= h)}
        records.append(dict(league=league, profile=dict(base=base.casefold(), rarity=rarity,
            unique="", corrupted=False, rolls=json.loads(encoded)), sold=sold, amount=ex, currency="exalted",
            outcome=horizons.get("24"), horizons=horizons, imported=True))
    return records


def samples(league, now, category, rarity, base):
    for kind, _, peer, _, at, rolls, ex, _ in imported(league, now, category, rarity, base):
        if kind == "ask":
            yield peer, '{"corrupted":false}', at, json.dumps([dict(rolls=json.loads(rolls), ex=ex)])
