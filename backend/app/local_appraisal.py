"""On-device nearest-neighbour regression. Never sends a query or guesses a sale from an ask."""
from contextlib import closing
import json
import math
import re
import sqlite3
from statistics import median
import time

from app import craft_cache, functional_peers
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
    # Total resistance includes implicits and runes. Matching one element again
    # would penalise equivalent items with a different distribution.
    if totals.get("elemental_res"):
        rolls = {k:v for k,v in rolls.items() if not re.fullmatch(
            r"[+]?#[%] to (?:(?:fire|cold|lightning)(?: and (?:fire|cold|lightning))?|all elemental) resistances?", k, re.I)}
    values = _features({k: v for k, (_, v) in rolls.items()}, totals, range_rolls(lines))
    return values, labels


def _weight(key):
    if key in _DPS.values() or "level of all" in key or key == "attacks_per_second":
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


def receipt_reference(league, item, parsed, records, now):
    """Reference only. No asking prices, external training rows or uncertain FX."""
    from app.item_profile import overlay_profile
    identity = overlay_profile(item, parsed)
    own = identity["rolls"]
    if not league or not identity["base"] or not own or identity["rarity"] not in ("rare","magic","normal"):
        return
    tags = functional_peers.signature(item, parsed)
    matches = []
    for row in records:
        if (row.get("league") != league or row.get("imported") or not row.get("sold")
                or not 0 <= now-row.get("at",0) <= 14*DAY):
            continue
        p = row.get("profile") or {}
        if any(p.get(k) != identity[k] for k in ("base","rarity","corrupted","unique")):
            continue
        rolls = p.get("rolls") or {}
        if not functional_peers.receipt_matches(tags,p) or not functional_peers.close_enough(own,rolls):
            continue
        if identity["rarity"] == "normal":
            if not identity.get("level") or abs(identity["level"]-(p.get("level") or 0))>3:
                continue
        elif len(own.keys() & rolls.keys())<2:
            continue
        if (any(rolls.get(k,0)<v for k,v in own.items() if k=="sockets" or "level of all" in k or "(implicit)" in k)
                or similarity(own,rolls)<.75):
            continue
        price = row.get("sale_ex") or (row.get("amount") if row.get("currency")=="exalted" else None)
        if price and price>0:
            matches.append((price, row["at"]))
    if matches:
        prices, stamps = zip(*matches)
        return dict(league=league, receipts_only=True, count=len(matches), low=min(prices), high=max(prices),
                    median=median(prices), effects=[], confidence="low", age=int(now-max(stamps)))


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
    tags = functional_peers.signature(item, parsed)
    sold, outcomes = [], []
    now = time.time()
    for row in records:
        profile = row["profile"]
        if not functional_peers.receipt_matches(tags, profile):
            continue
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


def offer_has_space(offer, empty):
    return not empty or offer.get("empty_sockets",0)>=empty


def nearest(raw, spec, item, parsed):
    """Re-price a subset of deduplicated sellers, leaving the full cache intact."""
    offers = raw.get("observations") or []
    flags = raw.get("reliability") or {}
    if (spec.get("rarity") not in ("rare", "magic") or not offers or raw.get("error")):
        return raw
    tags = functional_peers.signature(item, parsed)
    base = (item or {}).get("base_name") or parsed.get("base_type")
    own, _ = target(item, parsed, spec)
    eligible, features = [], []
    rejected = {}
    empty = parsed.get("empty_sockets") or 0
    for offer in offers:
        if not functional_peers.compatible(tags, offer.get("traits"), bool(base and base == offer.get("base")),
                                           spec.get("required_stats") or []):
            rejected["excluded_traits"] = rejected.get("excluded_traits",0)+1
            continue
        if empty and offer.get("empty_sockets",empty)<empty:
            rejected["excluded_slots"] = rejected.get("excluded_slots",0)+1
            continue
        other = _features(offer.get("rolls"), offer.get("equipment"), offer.get("ranges"))
        if functional_peers.close_enough(own, other, allow_missing=True):
            eligible.append(offer)
            features.append(other)
    if rejected:
        raw = {**raw, **rejected}
    if not eligible:
        return {**raw, "observations": [], "price": None, "targets": None, "quick_sale": None,
                "cheapest_price": None, "cheapest": [], "roll_medians": {}, "similar": "fewer",
                "incompatible": len(offers)}
    comparable = [o for o, other in zip(eligible, features) if functional_peers.close_enough(own, other)]
    if empty:
        comparable = [o for o in comparable if o.get("empty_sockets",0)>=empty]
    if len(eligible) == len(offers) and (len(own) < 2 or len(offers) < MIN_PEERS
            or flags.get("partial") or flags.get("sellers") != len(offers)
            or raw.get("similar") or "saved_age" in raw) and (len(comparable)==len(offers) or not comparable and not empty):
        return raw
    scores = [similarity(own, other) for other in features]
    best = max(scores)
    cutoff = max(.5, best - .22)
    peers = [o for o, score, other in zip(eligible, scores, features)
             if score >= cutoff and offer_has_space(o, empty) and functional_peers.close_enough(own, other)]
    if len(peers) < MIN_PEERS:
        peers = comparable or eligible
        if not comparable:
            raw = {**raw, "similar": "range"}
    if len(peers) == len(offers):
        return raw
    amounts, rolls = {}, {}
    for row in peers:
        amounts.setdefault(row["currency"], []).append(row["amount"])
        rolls.setdefault(row["currency"], []).append(row.get("rolls") or {})
    first = peers[0]
    total = raw.get("total", len(offers))
    named = len(peers) if flags.get("sellers") == len(offers) else 0
    subset = _summarize_sample(peers, total, bool(flags.get("partial")), amounts, rolls,
                                (first["amount"], first["currency"]), [], named, flags.get("duplicates", 0), str(total))
    return {**raw, **subset, "screened": len(offers), "incompatible": len(offers)-len(eligible),
            "peer_bases": len({o.get("base") for o in peers if o.get("base")})}


def archived_quote(league, item, parsed, spec):
    """Fast fallback for exact searches, including bases with no explicit rolls."""
    if not spec or not league or spec.get("rarity") == "unique":
        return
    raw = craft_cache.lookup(spec, league, {})
    if not raw.get("price"):
        return
    result = nearest(raw, spec, item, parsed)
    rates = {**(raw.get("rates") or {}), "exalted": 1}
    prices = sorted(o["amount"] * rates[o["currency"]] for o in result.get("observations", [])
                    if rates.get(o["currency"]))
    if len(prices) < 3 or len(prices) != len(result.get("observations", [])):
        return
    low, high = prices[len(prices)//5], prices[-1-len(prices)//5]
    if not 0 < low <= high <= low*8:
        return
    sellers = (result.get("reliability") or {}).get("sellers", 0)
    return dict(league=league, count=len(prices), low=low, median=median(prices), high=high,
                age=raw["saved_age"], confidence="medium" if sellers>=8 and high<=2*low else "low",
                effects=[], exact_cache=True)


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
    rarity = spec.get("rarity")
    fixed = rarity in ("normal", "unique")
    if not base or (not own and not fixed) or rarity not in ("rare", "magic", "normal", "unique"):
        return None
    now = now or time.time()
    tags = functional_peers.signature(item, parsed)
    controls = []
    premium = "Immune to Curses (implicit)"
    required = set(spec.get("required_stats") or [])
    rows, seen, ranked = [], set(), []
    from app import training_data
    def candidates():
        if not fixed:
            yield from training_data.samples(league, now, category, spec["rarity"], base)
        if not path.exists():
            return
        with closing(sqlite3.connect(path, timeout=.05)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='samples'").fetchone():
                return
            yield from db.execute("SELECT base,query,at,rows FROM samples WHERE league=? AND rarity=? "
                            "AND at BETWEEN ? AND ? AND (base=? OR json_extract(query,'$.category')=?) "
                            "ORDER BY at DESC LIMIT 200", (league, spec["rarity"], now-30*DAY, now, base, category))
    for peer, query, stamp, batch in sorted(candidates(), key=lambda c: -c[2]):
        q = json.loads(query)
        if q.get("corrupted") is not False or not now-30*DAY <= stamp <= now:
            continue
        if fixed and (base != peer or (rarity == "unique" and
                (not spec.get("item_name") or spec["item_name"] != q.get("item_name")))):
            continue
        if category and q.get("category") and q["category"] != category:
            continue
        filters = q.get("required_stats") or []
        if not (required - {premium}).issubset(filters):
            continue
        for row in json.loads(batch):
            other = _features(row.get("rolls"), row.get("equipment"), row.get("ranges"))
            if not fixed and not functional_peers.close_enough(own, other, allow_missing=True):
                continue
            traits = row.get("traits")
            immune = traits is not None and "curse_immunity" in traits
            if premium in required and premium not in filters and not immune and traits is None:
                continue
            identity = (peer, tuple(sorted(other.items())), row.get("item_level"), tuple(traits or []))
            if (not other and not fixed) or identity in seen or not 0 < row.get("ex", 0) < 1e12:
                continue
            if rarity == "normal" and (not row.get("item_level") or
                    abs(row["item_level"] - (parsed.get("item_level") or 0)) > 4):
                continue
            if other.get("sockets", 0) < own.get("sockets", 0):
                continue
            if any(other.get(k, 0) < v * .75 for k, v in own.items() if k in _DPS.values() or "level of all" in k):
                continue
            weight = (.5 ** ((now-stamp)/(2*DAY))) * (1 if peer == base else .8)
            score = similarity(own, other) if own and rarity != "normal" else 1
            if rarity == "unique" and (not own or score < .75):
                continue
            if not functional_peers.compatible(tags, traits, peer == base, filters):
                if (tags == ["curse_immunity"] and traits == [] and score >= .6
                        and functional_peers.close_enough(own, other)):
                    controls.append((row["ex"], weight * score**3))
                    seen.add(identity)
                continue
            seen.add(identity)
            rows.append((other, row["ex"], weight))
            if score >= .5 and (fixed or sum(k in other for k in own) >= 2 or any(k in own for k in _DPS.values())):
                close = rarity == "normal" or functional_peers.close_enough(own, other)
                ranked.append((score**3 * weight * (1 if close else .35), row["ex"], score, stamp, close, peer))
    exact = [r for r in ranked if r[4]]
    if len(exact) >= MIN_PEERS:
        ranked = exact
    best = sorted(ranked, reverse=True)[:25]
    if len(best) < MIN_PEERS and (len(best) < 2 or any(r[2] < .75 or not r[4] for r in best)):
        return None
    peers = [(r[1], r[0]) for r in best]
    lo, middle, hi = (_quantile(peers, f) for f in (.2, .5, .8))
    if lo < .001 or hi > lo * 8:
        return None
    effects = [] if fixed else _effects(rows[:400], own, labels)
    if "curse_immunity" in tags and min(len(controls),len(exact)) >= 5:
        effects.insert(0, dict(stat="Immune to Curses", delta=round(middle-_quantile(controls, .5), 3),
                               count=min(len(controls), len(exact))))
    assessed = {e["stat"] for e in effects}
    unknown = [line for line in (item or {}).get("explicits") or [] if line not in assessed]
    if "curse_immunity" in tags and "Immune to Curses" not in assessed:
        unknown.append("Immune to Curses")
    age = int(now - _quantile([(r[3], r[0]) for r in best], .5))
    prediction = dict(league=league, _features=own, count=len(peers), low=round(lo, 3), median=round(middle, 3),
                age=age, bases=len({r[5] for r in best}), relaxed=any(not r[4] for r in best),
                high=round(hi, 3), confidence="medium" if len(best) >= 12 and hi <= lo*2 and age <= 2*DAY
                and all(r[4] for r in best) and sum(r[2] for r in best)/len(best) >= .7 else "low",
                effects=effects, unknown=unknown)
    if required or fixed or tags or len(best) < MIN_PEERS:
        return prediction
    from app.price_training import adjust
    return adjust(prediction, category, spec["rarity"], base, now)
