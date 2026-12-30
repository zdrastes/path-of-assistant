"""Anonymous reference-only observations from completed searches, off the hotkey path."""
from collections import defaultdict
from contextlib import closing
import json
import logging
import sqlite3
from statistics import median

from app import craft_cache, market_watch
from app.local_appraisal import _features
from app.market_sources import DAY


def remember(data, league, now, rates, *, observation=None):
    windows = market_watch.recent(league, now)
    if observation is not None:
        windows = [w for w in windows if w[:2] == observation]
    excluded = {k.partition(":")[0] for group in ("sales", "offers") for k in data.get(group, {})}
    batch = []
    for _, at, offers in windows:
        seen, seen_refs, grouped = set(), set(), defaultdict(list)
        for row in offers:
            if (row["ref"] in excluded or row["ref"] in seen_refs or row["seller"] in seen
                    or (data.get("account") and row.get("account_tag") == data["account"])
                    or not isinstance(row.get("base"), str)
                    or not isinstance(row.get("level"), (int, type(None)))):
                continue
            if row["currency"] not in rates:
                continue
            ex = row["amount"] * rates.get(row["currency"], 0)
            if not 0 < ex < 1e9:
                continue
            rolls = _features(row["rolls"], row["equipment"], {})
            if row["sockets"]:
                rolls["sockets"] = row["sockets"]
            seen.add(row["seller"])
            seen_refs.add(row["ref"])
            key = (league, row["rarity"], row["base"].casefold(), row["level"] or 0,
                   json.dumps(rolls, sort_keys=True, allow_nan=False))
            grouped[key].append(ex)
        # Preserve the individual asks of distinct sellers in one window,
        # even when identical normal bases have identical numeric features.
        # A later overlapping window replaces, never adds to, that fingerprint.
        batch.extend((*key, at, median(asks), json.dumps(asks, allow_nan=False))
                     for key, asks in grouped.items())
    if not batch:
        return 0
    try:
        path = craft_cache._path()
        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS offline_peers(
                league TEXT, rarity TEXT, base TEXT, level INT, rolls TEXT, at REAL, ex REAL,
                PRIMARY KEY(league,rarity,base,level,rolls))""")
            # Additive table keeps the previous seven-column writer compatible
            # during rollback. Read its asks only for the exact same observation time.
            db.execute("""CREATE TABLE IF NOT EXISTS offline_peer_asks(
                league TEXT, rarity TEXT, base TEXT, level INT, rolls TEXT, at REAL, asks TEXT,
                PRIMARY KEY(league,rarity,base,level,rolls))""")
            db.execute("CREATE INDEX IF NOT EXISTS offline_recent ON offline_peers(league,at DESC)")
            db.executemany("""INSERT INTO offline_peers VALUES(?,?,?,?,?,?,?)
                ON CONFLICT DO UPDATE SET at=excluded.at,ex=excluded.ex WHERE excluded.at>offline_peers.at""",
                (row[:-1] for row in batch))
            db.executemany("""INSERT INTO offline_peer_asks VALUES(?,?,?,?,?,?,?)
                ON CONFLICT DO UPDATE SET at=excluded.at,asks=excluded.asks
                WHERE excluded.at>offline_peer_asks.at""",
                ((*row[:6],row[7]) for row in batch))
            db.execute("DELETE FROM offline_peers WHERE at<? OR rowid IN "
                       "(SELECT rowid FROM offline_peers ORDER BY at DESC LIMIT -1 OFFSET 20000)", (now-30*DAY,))
            db.execute("""DELETE FROM offline_peer_asks AS a WHERE NOT EXISTS(
                SELECT 1 FROM offline_peers AS p WHERE p.league=a.league AND p.rarity=a.rarity AND p.base=a.base
                AND p.level=a.level AND p.rolls=a.rolls AND p.at=a.at)""")
        return sum(len(json.loads(row[-1])) for row in batch)
    except (sqlite3.Error, OSError):
        logging.getLogger(__name__).warning("Anonymous market reference database write failed")
        return None


def read(league, now):
    path = craft_cache._path()
    if not path.exists():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.05)) as db:
            has_asks = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='offline_peer_asks'").fetchone()
            query = ("SELECT p.base,p.rarity,p.level,p.rolls,p.at,p.ex,a.asks FROM offline_peers AS p "
                     "LEFT JOIN offline_peer_asks AS a USING(league,rarity,base,level,rolls,at) " if has_asks else
                     "SELECT p.base,p.rarity,p.level,p.rolls,p.at,p.ex,NULL FROM offline_peers AS p ")
            result = []
            for b,r,l,rolls,at,ex,asks in db.execute(
                    query+"WHERE p.league=? AND p.at BETWEEN ? AND ? ORDER BY p.at DESC LIMIT 6000",
                    (league,now-30*DAY,now)):
                profile = dict(base=b, rarity=r, level=l, rolls=json.loads(rolls))
                for price in json.loads(asks) if asks is not None else [ex]:
                    if type(price) in (int,float) and 0 < price < 1e9:
                        result.append((at, profile, price))
                    if len(result) >= 6000:
                        return result
            return result
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return []
