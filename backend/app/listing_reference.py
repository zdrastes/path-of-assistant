"""Display-only offline prices. Never feed these back as forecasts or realized trades."""
from collections import defaultdict
from contextlib import closing
import json
import sqlite3
from statistics import median

from app import craft_cache, poe2brain, receipt_model as rm
from app.local_appraisal import similarity
from app.market_sources import DAY


def special_cache(league, now):
    """Read each local table once, including old quotes omitted by the live 24h search."""
    result = {}
    path = craft_cache._path()
    for dbfile, scout in ((path, False), (path.with_suffix(".training.sqlite3"), True)):
        if not dbfile.exists():
            continue
        try:
            with closing(sqlite3.connect(dbfile.resolve().as_uri()+"?mode=ro", uri=True, timeout=.05)) as db:
                if scout:
                    for base, name, at, ex in db.execute(
                        # SQLite returns bare columns from the row containing the sole MAX.
                        "SELECT base,name,MAX(at),ex FROM external_prices WHERE league=? AND source='unique' "
                        "AND at BETWEEN ? AND ? AND ex>0 GROUP BY base,name", (league, now-30*DAY, now)):
                        key = ("unique", base.casefold(), name.casefold())
                        if key not in result or result[key][0] < at:
                            result[key] = (at, "scout", [ex])
                    continue
                for rarity, base, query, at, batch in db.execute(
                    "SELECT rarity,base,query,at,rows FROM samples WHERE league=? AND rarity IN ('normal','unique') "
                    "AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 1000", (league, now-30*DAY, now)):
                    spec = json.loads(query)
                    name = (spec.get("item_name") or "").casefold()
                    key = (rarity, base.casefold(), name)
                    if key in result or spec.get("corrupted") is not False or (rarity == "unique" and not name):
                        continue
                    prices = [v["ex"] for v in json.loads(batch) if 0 < (v.get("ex") or 0) < 1e12]
                    if prices:
                        result[key] = (at, "archive", prices)
        except (sqlite3.Error, OSError, TypeError, ValueError, AttributeError):
            continue
    return result


def category(base):
    return poe2brain.item_classes().get(base) or rm.category(base)


def group(base):
    kind = category(base)
    if kind in ("One Hand Sword", "Two Hand Sword", "Dagger"):
        return "melee"
    if kind in ("Sceptre", "Staff", "Wand", "Focus"):
        return "caster"
    if kind in ("Body Armour", "Boots", "Helmet", "Gloves", "Buckler", "Crest Shield", "Tower Shield", "Targe"):
        return "armour"
    if base in ("ruby", "emerald", "sapphire", "diamond"):
        return "jewels"
    if base.endswith(" tablet"):
        return "tablets"
    return rm.family(rm.category(base))


def reference(source, pool):
    prices = sorted(v for _, v in pool)
    n = len(prices)
    return dict(source=source, price=median(prices), n=n, observed=max(at for at, _ in pool),
                low=prices[n//4], high=prices[3*n//4])


class Index:
    def __init__(self, league, now, records, samples):
        self.special = special_cache(league, now)
        from app import market_library
        self.extra = defaultdict(list)
        for at, p, ex in market_library.read(league, now):
            self.extra[p["rarity"], category(p["base"])].append((at,p,ex))
        self.sales = defaultdict(list)
        self.peers = defaultdict(list)
        for row in records:
            if row["league"] != league or not row.get("sale_ex") or not 0 <= now-row["at"] <= 30*DAY:
                continue
            p = row["profile"]
            self.sales[p["rarity"], p["corrupted"]].append((row["at"], p, row["sale_ex"]))
        for batch in samples.values():
            for at, p, ex in batch:
                if ex > 0 and 0 <= now-at <= 30*DAY:
                    self.peers[p["rarity"], group(p["base"])].append((at, p, ex))

    def lookup(self, offer):
        p = offer.get("profile")
        if not p:
            return None
        base, rarity = p["base"], p["rarity"]
        unique = p.get("unique") or ""
        cached = self.special.get((rarity, base, unique))
        if cached and not p["corrupted"]:
            at, src, prices = cached
            # A post-listing sample can include our own offer. Require a robust pool.
            if src == "scout" or at < offer["indexed"] or len(prices) >= 5:
                return reference(src, [(at, v) for v in prices])
        sales = self.sales[rarity, p["corrupted"]]
        exact = [(at,v) for at,q,v in sales if q["base"] == base and (q.get("unique") or "") == unique]
        if exact and (rarity != "unique" or unique):
            return reference("sold_base", exact)
        if rarity != "unique":
            family = group(base)
            pool = [(at,v) for at,q,v in sales if group(q["base"]) == family]
            if not p["corrupted"]:
                matches, base_pool = [], []
                for at,q,v in self.extra[rarity, category(base)]:
                    if q["base"] != base:
                        continue
                    if rarity == "normal":
                        if not p.get("level") or not q["level"] or abs(q["level"]-p["level"]) > 4:
                            continue
                        if q["rolls"].get("sockets", 0) != p["rolls"].get("sockets", 0):
                            continue
                    else:
                        base_pool.append((at,v))
                        if len(p["rolls"]) < 2 or similarity(rm.utility(p["rolls"]), rm.utility(q["rolls"])) < .5:
                            continue
                    matches.append((at,v))
                if len(matches) >= 3:
                    return reference("similar", matches)
                if len(base_pool) >= 5:
                    return reference("archive", base_pool)
            if not p["corrupted"] and rarity in ("rare", "magic"):
                own = rm.utility(p.get("rolls") or {})
                candidates, same_class = [], []
                for at,q,v in self.peers[rarity, family]:
                    if category(q["base"]) != category(base):
                        continue
                    if at >= offer["indexed"] and q["base"] == base and q["rolls"] == p["rolls"]:
                        continue
                    same_class.append((at, v))
                    score = similarity(own, rm.utility(q["rolls"]))
                    if score >= .5 and len(own) >= 2:
                        candidates.append((score, at, v))
                if len(candidates) >= 3:
                    return reference("similar", [(at,v) for _,at,v in sorted(candidates, reverse=True)[:12]])
                if len(same_class) >= 5:
                    return reference("class_archive", same_class)
            same_class = [(at,v) for at,q,v in sales if category(q["base"]) == category(base)]
            if same_class:
                return reference("sold_class", same_class)
            if pool:
                return reference("sold_family", pool)
        # A seller's baseline is not an appraisal of this unique or its modifiers.
        if len(sales) >= 3:
            return reference("rarity", [(at,v) for at,_,v in sales])
        return None
