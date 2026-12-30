"""Anonymous reference-only observations from completed searches, off the hotkey path."""
from contextlib import closing
import json
import sqlite3

from app import craft_cache, market_watch
from app.local_appraisal import _features
from app.market_sources import DAY


def remember(data, league, now, rates):
    windows = market_watch.recent(league, now)
    if not windows:
        return
    excluded = {k.partition(":")[0] for group in ("sales", "offers") for k in data.get(group, {})}
    batch = []
    for _, at, offers in windows:
        seen = set()
        for row in offers:
            if (row["ref"] in excluded or row["seller"] in seen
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
            batch.append((league, row["rarity"], row["base"].casefold(), row["level"] or 0,
                          json.dumps(rolls, sort_keys=True, allow_nan=False), at, ex))
    if not batch:
        return
    try:
        path = craft_cache._path()
        with closing(sqlite3.connect(path, timeout=.05)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS offline_peers(
                league TEXT, rarity TEXT, base TEXT, level INT, rolls TEXT, at REAL, ex REAL,
                PRIMARY KEY(league,rarity,base,level,rolls))""")
            db.execute("CREATE INDEX IF NOT EXISTS offline_recent ON offline_peers(league,at DESC)")
            db.executemany("""INSERT INTO offline_peers VALUES(?,?,?,?,?,?,?)
                ON CONFLICT DO UPDATE SET at=excluded.at,ex=excluded.ex WHERE excluded.at>offline_peers.at""", batch)
            db.execute("DELETE FROM offline_peers WHERE at<? OR rowid IN "
                       "(SELECT rowid FROM offline_peers ORDER BY at DESC LIMIT -1 OFFSET 20000)", (now-30*DAY,))
    except (sqlite3.Error, OSError):
        return


def read(league, now):
    path = craft_cache._path()
    if not path.exists():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.05)) as db:
            return [(at, dict(base=b, rarity=r, level=l, rolls=json.loads(rolls)), ex)
                    for b,r,l,rolls,at,ex in db.execute(
                        "SELECT base,rarity,level,rolls,at,ex FROM offline_peers WHERE league=? "
                        "AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 6000", (league,now-30*DAY,now))]
    except (sqlite3.Error, OSError, ValueError):
        return []
