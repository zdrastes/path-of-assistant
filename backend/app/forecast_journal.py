"""Local, append-only evidence published to the overlay. No clipboard or account IDs."""
from collections import Counter, defaultdict
from contextlib import closing
import json
import logging
import re
import sqlite3
import time

DAY = 86400
VERSION = 3
log = logging.getLogger(__name__)


def snapshot(run, started, observed, profile, sale, rates):
    market = sale.get("market") or {}
    outlook = sale.get("outlook") or {}
    pick = outlook.get("pick") or "market"
    model = sale.get("prediction") or {}
    scout = sale.get("scout") or {}
    if market.get("reference_issue") and (model.get("from_live") or not (sale.get("price_reason") or {}).get("local")):
        return
    price = {} if market.get("reference_issue") else market.get("price") or {}
    quote = (market.get("plans") or {}).get(pick)
    league = market.get("league") or model.get("league") or scout.get("league")
    source = "market"
    if (not quote and not price.get("median") or (sale.get("price_reason") or {}).get("local")) and model.get("median"):
        quote, source = dict(amount=model["median"], currency="exalted"), "prediction"
        if model.get("receipts_only"):
            source = "receipts"
        if model.get("exact_cache"):
            source = "saved"
    elif not quote and not price.get("median") and scout.get("ex"):
        quote, source = dict(amount=scout["ex"], currency="exalted"), "scout"
    elif not quote and price.get("median"):
        quote, source = dict(amount=price["median"], currency=price["currency"]), "reference"
    elif "saved_age" in market:
        source = "saved"
    elif any(market.get(k) for k in ("similar", "broad", "reference_count")):
        source = "reference"
    if not league or not quote or not quote.get("amount") or not quote.get("currency"):
        return
    frozen = {**(outlook.get("rates") or {}), **(rates or {}), "exalted": 1}
    unit = quote["currency"]
    ex = quote["amount"] * frozen[unit] if frozen.get(unit) else None
    tier = (outlook.get("tiers") or {}).get(pick) or {}
    return dict(journal_id=run, version=VERSION, at=started, observed_at=observed,
                phase="preview" if sale.get("pending") else "final", source=source,
                league=league, profile=profile, roll_key=profile["rolls"], roll_base=profile["base"],
                evidence={k:market[k] for k in ("observed_at","saved_age","screened","excluded_slots",
                          "excluded_traits","peer_bases","reliability","similar","total") if k in market},
                latency_ms=max(0,round((observed-started)*1000)),
                predicted_ex=ex, trial=outlook.get("trial"), sale=dict(
                    market=dict(league=league, price=price, plans={**(market.get("plans") or {}), pick:quote},
                                quote_basis=market.get("quote_basis")),
                    outlook=dict(pick=pick, rates=frozen, tiers=outlook.get("tiers") or {pick:{"chance":tier.get("chance")}})))


def store(path, events):
    if not events:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=2)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS forecasts(run TEXT, seq INTEGER, at REAL, body TEXT, PRIMARY KEY(run,seq))")
            db.execute("CREATE INDEX IF NOT EXISTS forecast_time ON forecasts(at)")
            db.executemany("INSERT OR IGNORE INTO forecasts VALUES (?,?,?,?)", [
                (e["journal_id"], e.get("sequence", i), e["observed_at"], json.dumps(e, allow_nan=False, ensure_ascii=False))
                for i,e in enumerate(events)])
            db.execute("DELETE FROM forecasts WHERE at < ?", (time.time()-90*DAY,))
    except (sqlite3.Error, OSError, TypeError, ValueError):
        log.warning("Could not save local forecast journal", exc_info=True)


def read(path, recent):
    # A card may have finished after the user switched items. Only the journal
    # proves publication for new runs, even if the database is unavailable.
    fallback = [r for r in recent if r.get("outcome")
                or (not r.get("journal_id") and r.get("observed_at"))]
    if not path.exists():
        return fallback
    try:
        with closing(sqlite3.connect(path, timeout=2)) as db:
            rows = [json.loads(body) for body, in db.execute(
                "SELECT body FROM forecasts WHERE at>=? ORDER BY at DESC, seq DESC", (time.time()-32*DAY,))]
    except (sqlite3.Error, OSError, ValueError):
        log.warning("Could not read forecast journal", exc_info=True)
        return fallback
    # Keep manual feedback on its original card, without duplicating its automated prediction.
    return rows + fallback


def _equipment_lines(profile):
    groups = profile.get("groups") or {}
    result = {}
    for key in ("explicit", "implicit", "rune", "skill"):
        lines = groups.get(key)
        if not isinstance(lines, list):
            return None
        if key == "rune" and profile.get("runes", len(lines)) != len(lines):
            return None
        flat, mods = Counter(), []
        for raw in lines:
            line = " ".join(raw.casefold().split())
            if key == "rune" and line.startswith(("связаны:", "bonded:")):
                continue
            match = re.fullmatch(r"\+(\d+) to (armour|evasion rating|maximum energy shield)", line)
            if key == "explicit" and match:
                flat[match[2]] += int(match[1])
            else:
                mods.append(line)
        result[key] = sorted(mods + [f"+{n} to {stat}" for stat, n in flat.items()])
    return result if len(result["explicit"]) >= 3 else None


def _same_equipment(q, p):
    """Trade can project quality and combine local defences. Never relax actual affixes."""
    if not q.get("level") or not q.get("base") or any(
        q.get(k) != p.get(k) for k in ("base", "level", "rarity", "unique", "corrupted")
    ):
        return False
    lines = _equipment_lines(q)
    if not lines or lines != _equipment_lines(p):
        return False
    a, b = dict(q["rolls"]), dict(p.get("rolls") or {})
    projected = False
    for stat in ("armour", "evasion_rating", "energy_shield", "pDPS"):
        if a.get(stat) == b.get(stat):
            continue
        x, y = a.pop(stat, None), b.pop(stat, None)
        if not (x and y and x > 0 and abs(y - 1.2*x) <= (0.02 if stat == "pDPS" else 1)):
            return False
        projected = True
        if stat == "pDPS":
            if "DPS" in a or "DPS" in b:
                if not a.get("DPS") or not b.get("DPS") or abs((b.pop("DPS")-y) - (a.pop("DPS")-x)) > .02:
                    return False
            if "attacks_per_second" not in b:
                a.pop("attacks_per_second", None)
    return projected and a == b


def _matches(entry, p):
    rolls = entry.get("roll_key")
    q = entry.get("profile")
    if not rolls:
        return False
    if rolls != p.get("rolls"):
        return bool(q and rolls == q.get("rolls") and _same_equipment(q, p))
    if q:
        if any(q.get(k) != p.get(k) for k in ("rarity","corrupted","unique")):
            return False
        if any(q.get(k) is not None and p.get(k) is not None and q[k]!=p[k] for k in ("level","runes")):
            return False
        for key in ("explicit","implicit","rune","skill"):
            a,b = [(v.get("groups") or {}).get(key) for v in (p,q)]
            if a is not None and b is not None and sorted(x.casefold() for x in a) != sorted(x.casefold() for x in b):
                return False
    group = (entry["sale"].get("outlook") or {}).get("group")
    if not q and group and len(group)>=4:
        if str(group[1]).lower()!=p.get("rarity") or bool(group[3])!=p.get("corrupted"):
            return False
    return bool(q or not p.get("unique") or (group and str(group[2]).casefold()==p["unique"]))


def links(history, offers):
    """Match both directions. Count every competing exposure, even outside the report period."""
    by_base = defaultdict(list)
    for entry in history:
        if entry.get("outcome"):
            continue
        league = (entry["sale"].get("market") or {}).get("league")
        base = (entry.get("roll_base") or entry.get("base") or "").casefold()
        stamp = max(entry["at"], entry.get("observed_at",0))
        by_base[league,base].append((stamp,entry))
    uses = Counter()
    candidates = []
    for row in offers:
        p = row.get("profile") or {}
        start = row.get("indexed")
        if not start and row.get("elapsed") is not None and row.get("sold"):
            start = row["sold"]-row["elapsed"]
        matches = {}
        if p and start:
            for stamp,entry in by_base[row.get("league"),p.get("base")]:
                if not 0 < start-stamp <= DAY or not _matches(entry,p):
                    continue
                run = entry.get("journal_id") or entry["at"]
                # Prefer the last published revision of the same appraisal before listing.
                if run not in matches or stamp > matches[run][0]:
                    matches[run] = (stamp,entry)
        uses.update(matches.keys())
        candidates.append((matches,start))
    for row,(matches,start) in zip(offers,candidates):
        if not start:
            yield None,"no_start"
        elif not row.get("profile"):
            yield None,"no_profile"
        elif not matches:
            yield None,"no_forecast"
        elif any(uses[k] != 1 for k in matches):
            yield None,"ambiguous"
        elif row.get("changed"):
            yield None,"repriced"
        else:
            latest = max(matches.values(),key=lambda m:m[0])[1]
            yield latest,"linked"


def legacy_candidates(recent, sales, league, since, now):
    """Diagnostic only. Old cards prove neither publication nor listing order."""
    def signature(base, rolls):
        mods = tuple(sorted((k, v) for k, v in (rolls or {}).items() if k not in ("elemental_res", "sockets")))
        if base and len(mods) >= 2:
            return base.casefold(), mods

    times = defaultdict(list)
    for row in recent:
        market = (row.get("sale") or {}).get("market") or {}
        if (row.get("journal_id") or row.get("observed_at") or row.get("outcome")
                or market.get("league") != league or not market.get("price")):
            continue
        key = signature(row.get("roll_base") or row.get("base"), row.get("roll_key"))
        if key and row.get("at"):
            times[key].append(row["at"])
    hits = Counter()
    for sale in sales:
        sold = sale.get("sold") or 0
        if (sale.get("league") != league or not since <= sold <= now
                or sale.get("indexed") or sale.get("elapsed") is not None):
            continue
        p = sale.get("profile") or {}
        key = signature(p.get("base"), p.get("rolls"))
        if any(0 < sold - stamp <= DAY for stamp in times.get(key, ())):
            hits[key] += 1
    return sum(count == 1 for count in hits.values())


def quality(league, since, sales, history, linked, now):
    from app.poe2brain import item_classes
    classes = Counter()
    lookup = item_classes()
    reasons, sources, currencies, categories = Counter(), Counter(), Counter(), Counter()
    total = timed = profiled = known = 0
    for s,(entry,reason) in zip(sales,linked):
        if s.get("league")!=league or not since<=s["sold"]<=now:
            continue
        total += 1
        reasons[reason] += 1
        profiled += bool(s.get("profile"))
        timed += s.get("elapsed") is not None
        known += bool(s.get("amount") and s.get("currency"))
        currencies[s["currency"]] += 1
        categories[s.get("base") or "—"] += 1
        base = (s.get("profile") or {}).get("base") or (s.get("base") or "").casefold()
        classes[lookup.get(base, "unknown_class")] += 1
        if entry:
            sources[entry.get("source","legacy")] += 1
    runs = {e["journal_id"] for e in history if e.get("journal_id") and e.get("league")==league
            and since<=e["observed_at"]<=now}
    return dict(total=total, priced=known, timed=timed, profiled=profiled, forecasts=len(runs),
                reasons=reasons, sources=sources, currencies=currencies, classes=classes, bases=categories.most_common(5))
