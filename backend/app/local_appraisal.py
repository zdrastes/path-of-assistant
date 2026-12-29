"""On-device nearest-neighbour regression. Never sends a query or guesses a sale from an ask."""
from contextlib import closing
import json
import math
import re
import sqlite3
from statistics import median
import time

from app import craft_cache
from app.item_equipment import measures
from app.item_value import _loosened
from app.tools import trade_price
from app.tools.trade_price import _DPS, _rolls, _summarize_sample, range_rolls

DAY = 86400
BROAD = 1000
MIN_PEERS = 5
_PRIORITY = re.compile(r"level of all .*skills?|level of all .*gems|attack speed|critical hit chance|"
                       r"critical damage bonus|cast speed|elemental damage with attacks|"
                       r"maximum life|movement speed|rarity of items found|spell damage", re.I)


def important(item, spec):
    existing = _rolls([*spec.get("required_stats", []), *spec.get("stats", [])], {})
    candidates = []
    for key, (line, value) in _rolls((item or {}).get("explicits") or [], {}).items():
        if (key in existing or value <= 0 or not _PRIORITY.search(key)
                or re.search(r"reduced|less |cost|taken|lose|duration|while | if | per ", key)):
            continue
        priority = 0 if "level of" in key else 1 if "speed" in key or "critical" in key else 2
        candidates.append((priority, _loosened(line)))
    return [s for _, s in sorted(candidates)]


def weapon_search(spec, item):
    if (spec.get("rarity") != "rare" or spec.get("category") == "Traps"
            or not any(spec.get("min_" + key.lower()) for key in _DPS.values())):
        return spec
    lines = important(item, spec)[:2]
    return {**spec, "stats": [*spec.get("stats", []), *lines]} if lines else spec


def tighten(spec, item, parsed):
    if spec.get("rarity") not in ("rare", "magic") or spec.get("min_matches"):
        return None
    result = dict(spec)
    lines = important(item, spec)
    if lines and len(spec.get("stats", [])) < 5:
        result["stats"] = [*spec.get("stats", []), lines[0]]
    for key, label in _DPS.items():
        field = "min_" + label.lower()
        if spec.get(field):
            result[field] = max(spec[field], math.floor((parsed.get("dps") or {}).get(key, 0) * .98))
    if result == spec and not spec.get("base_type") and parsed.get("base_type") and spec.get("rarity") == "rare":
        result["base_type"] = parsed["base_type"]
    return result if result != spec else None


def spare_query():
    """Reserve the last search for the next item. price_check still enforces all server limits."""
    guard = trade_price.GUARD
    now = guard.clock()
    used = sum(now - stamp < trade_price.CHECK_WINDOW_SECONDS for stamp in guard.checks)
    return used < trade_price.MAX_CHECKS_PER_MINUTE - 1


def _features(rolls, equipment, ranges):
    values = {**(rolls or {}), **(equipment or {})}
    for key, pair in (ranges or {}).items():
        values[key] = sum(pair) / 2
    return {k: v for k, v in values.items() if isinstance(v, (int, float)) and 0 < v < 1e9}


def target(item, parsed, spec):
    lines = (item or {}).get("explicits") or []
    rolls = _rolls(lines, {})
    totals = measures(parsed)
    from app.item_profile import local_defence
    rolls = {k: pair for k, pair in rolls.items() if not local_defence(pair[0], totals)}
    if "total_dps" in totals and any(spec.get("min_" + label.lower()) for label in _DPS.values()):
        # Local physical modifiers already feed weapon DPS. Give the final value priority.
        rolls = {k: v for k, v in rolls.items() if k != "#% increased physical damage"}
    labels = {k: line for k, (line, _) in rolls.items()}
    for line in lines:
        for key in range_rolls([line]):
            labels[key] = line
    for key, label in _DPS.items():
        value = totals.pop(key, None)
        if value and spec.get("min_" + label.lower()):
            totals[label] = value
    values = _features({k: v for k, (_, v) in rolls.items()}, totals, range_rolls(lines))
    return values, labels


def _weight(key):
    if key in _DPS.values() or "level of all" in key:
        return 4
    if key in ("armour", "energy_shield", "evasion_rating", "elemental_res", "chaos_res", "sockets") or _PRIORITY.search(key):
        return 2
    if "per enemy" in key or "per kill" in key or "accuracy rating" in key:
        return .5
    return 1


def similarity(own, other):
    if not own:
        return 0
    score = weight = 0
    for key, value in own.items():
        w = _weight(key)
        weight += w
        peer = other.get(key, 0)
        if peer > 0:
            score += w * (min(peer, value) / max(peer, value)) ** 2
    return score / weight


def _quantile(peers, fraction):
    limit = sum(w for _, w in peers) * fraction
    for price, weight in sorted(peers):
        limit -= weight
        if limit <= 0:
            return price
    return max(price for price, _ in peers)


def personalize(prediction, records, item, parsed):
    """Apply the same historical receipt conversion and safeguards to archive estimates."""
    from app import receipt_model as rm
    base = (item or {}).get("base_name") or parsed.get("base_type")
    if not base or not records or not prediction:
        return prediction
    own = prediction.get("_features") or {}
    if len(own) < 2:
        return prediction
    identity = dict(base=base.casefold(), rarity=parsed.get("rarity","").lower(),
                    unique="", corrupted=False, rolls=own)
    center = prediction["median"]
    sold, outcomes = [], []
    now = time.time()
    for row in records:
        profile = row["profile"]
        if (row["league"] != prediction["league"] or profile["corrupted"]
                or profile["rarity"] != identity["rarity"] or profile.get("unique")):
            continue
        rolls = profile["rolls"]
        if profile["base"] == identity["base"] and similarity(own,rolls) >= .75 and sum(k in rolls for k in own) >= 2:
            if any(rolls.get(k,0)<v for k,v in own.items() if k=="sockets" or "level of all" in k or "(implicit)" in k):
                continue
            score = 1
        else:
            score = rm.similarity(profile,identity,own)
        if not score:
            continue
        weight = score * .5**(max(0,now-row.get("at",now))/(14*DAY))
        price = rm.amount(row,"exalted",{},"sale_ex")
        ask = rm.amount(row,"exalted",{},"ask_ex")
        if row["sold"] and price:
            sold.append((price,weight,row))
        if row["outcome"] is not None and ask and .85 <= ask/center <= 1.15:
            outcomes.append((row["outcome"],weight,row))
    factor,_,used = rm.factor(center,sold,outcomes)
    from app.sale_ensemble import blend
    identity.update(level=parsed.get("item_level"),runes=len(parsed.get("rune_mods") or []))
    value,_ = blend(prediction["league"],identity,center)
    if not used and not outcomes and not value:
        return prediction
    if value:
        factor = max(.8,min(1.2,factor+value-1))
    return {**prediction, "sales":sum(not r.get("imported") for _,_,r in used), "trials":len(outcomes),
            **{k: round(prediction[k]*factor, 3) for k in ("low","median","high")}}


def nearest(raw, spec, item, parsed):
    """Re-price a subset of deduplicated sellers, leaving the full cache intact."""
    offers = raw.get("observations") or []
    flags = raw.get("reliability") or {}
    if (spec.get("rarity") not in ("rare", "magic") or len(offers) < 8
            or flags.get("partial") or flags.get("sellers") != len(offers)
            or raw.get("error") or raw.get("similar") or "saved_age" in raw):
        return raw
    own, _ = target(item, parsed, spec)
    if len(own) < 2:
        return raw
    scores = [similarity(own, _features(o.get("rolls"), o.get("equipment"), o.get("ranges"))) for o in offers]
    best = max(scores)
    cutoff = max(.5, best - .22)
    peers = [o for o, score in zip(offers, scores) if score >= cutoff]
    if len(peers) < MIN_PEERS or len(peers) == len(offers):
        return raw
    amounts, rolls = {}, {}
    for row in peers:
        amounts.setdefault(row["currency"], []).append(row["amount"])
        rolls.setdefault(row["currency"], []).append(row.get("rolls") or {})
    first = peers[0]
    total = raw["total"]
    subset = _summarize_sample(peers, total, False, amounts, rolls, (first["amount"], first["currency"]),
                                [], len(peers), flags.get("duplicates", 0), str(total))
    return {**raw, **subset, "screened": len(offers)}


def _effects(rows, own, labels):
    # Compare like gear with and without a comparable roll. Not a causal premium.
    effects = []
    for key, value in own.items():
        rest = {k: v for k, v in own.items() if k != key}
        if not rest:
            continue
        high, low = [], []
        for other, price, recency in rows:
            distance = similarity(rest, other)
            if distance < .52:
                continue
            ratio = other.get(key, 0) / value
            if .8 <= ratio <= 1.25:
                high.append((price, recency * distance ** 3))
            elif ratio <= .55:
                low.append((price, recency * distance ** 3))
        if min(len(high), len(low)) >= 4:
            delta = round(_quantile(high, .5) - _quantile(low, .5), 3)
            effects.append(dict(stat=labels.get(key, key), delta=delta, count=min(len(high), len(low))))
    return sorted(effects, key=lambda x: -abs(x["delta"]))


def predict(league, item, parsed, spec, now=None):
    """Fit on demand from thirty days of private snapshots. No seller or player IDs."""
    path = craft_cache._path()
    if not league or not spec or spec.get("corrupted"):
        return None
    base = (item or {}).get("base_name") or parsed.get("base_type") or spec.get("base_type")
    category = spec.get("category")
    own, labels = target(item, parsed, spec)
    if not base or not own or spec.get("rarity") not in ("rare", "magic"):
        return None
    now = now or time.time()
    required = set(spec.get("required_stats") or [])
    rows, seen, ranked = [], set(), []
    from app import training_data
    def candidates():
        yield from training_data.samples(league, now, category, spec["rarity"], base)
        if not path.exists():
            return
        with closing(sqlite3.connect(path, timeout=.05)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='samples'").fetchone():
                return
            yield from db.execute("SELECT base,query,at,rows FROM samples WHERE league=? AND rarity=? "
                            "AND at BETWEEN ? AND ? AND (base=? OR json_extract(query,'$.category')=?) "
                            "ORDER BY at DESC LIMIT 200", (league, spec["rarity"], now-30*DAY, now, base, category))
    for peer, query, stamp, batch in candidates():
        q = json.loads(query)
        if q.get("corrupted") is not False or not required.issubset(q.get("required_stats") or []):
            continue
        for row in json.loads(batch):
            other = _features(row.get("rolls"), row.get("equipment"), row.get("ranges"))
            identity = (peer, tuple(sorted(other.items())), row.get("item_level"))
            if not other or identity in seen or not 0 < row.get("ex", 0) < 1e12:
                continue
            seen.add(identity)
            if other.get("sockets", 0) < own.get("sockets", 0):
                continue
            if any(other.get(k, 0) < v * .75 for k, v in own.items() if k in _DPS.values() or "level of all" in k):
                continue
            weight = (.5 ** ((now-stamp)/(2*DAY))) * (1 if peer == base else .8)
            score = similarity(own, other)
            rows.append((other, row["ex"], weight))
            if score >= .5 and (sum(k in other for k in own) >= 2 or any(k in own for k in _DPS.values())):
                ranked.append((score**3 * weight, row["ex"], score))
    best = sorted(ranked, reverse=True)[:25]
    if len(best) < MIN_PEERS:
        return None
    peers = [(price, w) for w, price, _ in best]
    lo, middle, hi = (_quantile(peers, f) for f in (.2, .5, .8))
    if lo < .001 or hi > lo * 8:
        return None
    effects = _effects(rows[:400], own, labels)
    assessed = {e["stat"] for e in effects}
    unknown = [line for line in (item or {}).get("explicits") or [] if line not in assessed]
    prediction = dict(league=league, _features=own, count=len(peers), low=round(lo, 3), median=round(middle, 3),
                high=round(hi, 3), confidence="medium" if len(best) >= 12 and hi <= lo*2
                and sum(score for _, _, score in best)/len(best) >= .7 else "low",
                effects=effects, unknown=unknown)
    if required:
        return prediction
    from app.price_training import adjust
    return adjust(prediction, category, spec["rarity"], base, now)
