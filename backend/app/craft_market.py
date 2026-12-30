"""Reverse lookup from actual comparable offers to reachable outcomes."""
from collections import defaultdict
from itertools import combinations
import time

from app import market_journal
from app.tools.trade_price import _rolls, range_rolls


def retained(item, offer):
    lines = item.get("explicits") or []
    keep = _rolls(lines, {})
    pairs = range_rolls(lines)
    if len(keep) + len(pairs) != len(lines):
        return None
    rolls = {k: v for k, v in (offer.get("rolls") or {}).items() if "#" in k}
    slots = rolls.pop("has # charm slot", None)
    if item.get("belt_slots") and slots != int(item["belt_slots"].split()[1]):
        return None
    ranges = offer.get("ranges") or {}
    if (len(rolls) + len(ranges) != offer.get("explicit_lines") or
            not all(k in rolls and abs(rolls[k]-v) <= abs(v)*.1 for k, (_, v) in keep.items()) or
            not all(k in ranges and len(ranges[k]) == 2 and
                    all(abs(x-y) <= abs(y)*.1 for x, y in zip(ranges[k], pair)) for k, pair in pairs.items())):
        return None
    return {k: v for k, v in rolls.items() if k not in keep}


def pair_chance(pool, first, second, units):
    if not pool or pool.missing or first[0] == second[0]:
        return None
    goals = {k: [(lo, hi)] for k, lo, hi in (first, second)}
    if not all(pool.covers(k) for k in goals):
        return None
    if units == ["alch"]:
        return pool.chance(goals, "alch")
    if units not in (["transmute", "aug"], ["transmute", "regal"], ["aug", "regal"],
                     ["regal", "exalted"], ["exalted", "exalted"], ["omen-of-greater-exaltation", "exalted"]):
        return None
    # Draw without replacement, including the change in slot limits on upgrading to rare.
    p, s = pool.prefixes, pool.suffixes
    limit = 1 if units[0] in ("transmute", "aug") else 3
    end = 1 if units[-1] == "aug" else 3
    eligible = [r for r in pool.rolls if (p if r[0] == "p" else s) < limit]
    total = sum(r[2] for r in eligible)
    chance = 0.
    for side, group, weight, key, lo, hi in eligible:
        if key not in goals or (lo, hi) not in goals[key]:
            continue
        remaining = [r for r in pool.rolls if r[1] != group and
                     (p+(side == "p") if r[0] == "p" else s+(side == "s")) < end]
        hits = sum(w for _, _, w, k, a, b in remaining if k != key and (a, b) in goals.get(k, ()))
        if hits:
            chance += weight/total * hits/sum(r[2] for r in remaining)
    return chance or None


def combine_outcomes(options, investment, *, four=False):
    """Price disjoint outcomes once. For four draws a pair can overlap another
    pair, so keep only demonstrably incompatible pairs (different tiers of
    the same exclusive family). Unknown results contribute no revenue.
    """
    chosen = []
    for row in sorted(options, key=lambda r: r["price"] * r["probability"], reverse=True):
        if four and not all(any(k in old["_families"] and old["_families"][k] != v
                                for k, v in row["_families"].items()) for old in chosen):
            continue
        chosen.append(row)
    covered = sum(r["probability"] for r in chosen)
    if covered > 1 + 1e-8:
        # Inconsistent metadata cannot support aggregation.
        chosen, covered = chosen[:1], chosen[0]["probability"]
    revenue = sum(r["price"] * r["probability"] for r in chosen)
    profitable = sum(r["probability"] for r in chosen if r["price"] > investment)
    details = [{k: r[k] for k in ("goal", "other", "price", "probability", "peers")} for r in chosen]
    result = {k: v for k, v in chosen[0].items() if not k.startswith("_")}
    result.update(ev=revenue-investment, coverage=min(1., covered), profit_chance=min(1., profitable),
                  outcomes=details, investment=investment, age=max(r["age"] for r in chosen))
    return result


def market_routes(sim, item, odds, samples, rates, base, *, scouting=False):
    """One recent sample per search. Avoid counting repeated ads as independent evidence."""
    from app.craft_simulator import _line
    from app.sale_market import outcome_price
    if not sim or not samples or not odds or getattr(odds, "missing", 1) or not base:
        return []
    lines = [_line(g["mod"]) for g in sim["goals"]]
    lookup = defaultdict(list)
    for i, line in enumerate(lines):
        if line and line[1] > 0:
            lookup[line[0]].append((i, *line[1:]))
    methods = sim["methods"]
    outcomes, seen, probabilities, queries = defaultdict(list), set(), {}, set()
    for rarity, query, at, offers in samples:
        age = max(0, int(time.time()-at))
        if rarity not in ("magic", "rare") or age > (7*86400 if scouting else 21600):
            continue
        if query.get("corrupted") is not False or query.get("item_name"):
            continue
        from app.craft_cache import _key
        signature = _key(query)
        if signature in queries:
            continue
        queries.add(signature)
        filters = [f for f in query.get("stats") or [] if isinstance(f, dict)]
        groups = defaultdict(list)
        for row in offers:
            added = retained(item, row)
            if not added or not row.get("ex"):
                continue
            count = row["explicit_lines"]-len(item.get("explicits") or [])
            if count not in (1, 2, 4):
                continue
            possible = []
            for key, value in added.items():
                matches = [i for i, lo, hi in lookup.get(key, []) if lo <= value <= hi]
                if len(matches) == 1:
                    possible.append(matches[0])
            for goals in combinations(sorted(possible), 1 if count == 1 else 2):
                keys = {lines[i][0] for i in goals}
                required = int(query.get("min_matches") or len(filters))
                if filters and sum(f.get("text") in keys and
                                   f.get("min", 0) <= added[f["text"]] <= f.get("max", float("inf"))
                                   for f in filters) < required:
                    continue
                groups[count, goals].append(row["ex"])
        for (count, goals), asks in groups.items():
            ident = (rarity, count, goals)
            if ident in seen or len(asks) < 3:
                continue
            price = outcome_price(asks)
            if not price or price < rates.get("regal", 0):
                continue
            seen.add(ident)
            for index, probability in sim["goals"][goals[0]]["paths"]:
                method = methods[index]
                units = method["units"]
                if method["destructive"] or not probability or not all(rates.get(u) for u in units):
                    continue
                magic = units[-1] in ("aug", "transmute") or units[-1].endswith(("-orb-of-augmentation", "-orb-of-transmutation"))
                if magic != (rarity == "magic"):
                    continue
                size = 4 if "alch" in units else 2 if "omen-of-greater-exaltation" in units else sum(
                    not u.startswith("omen-") for u in units)
                if size != count:
                    continue
                if len(goals) == 2:
                    cache_key = (index, goals)
                    if cache_key not in probabilities:
                        probabilities[cache_key] = pair_chance(odds, lines[goals[0]], lines[goals[1]], units)
                    probability = probabilities[cache_key]
                    if not probability:
                        continue
                cost = sum(rates[u] for u in units)
                families = {sim["goals"][g]["mod"].get("group"): g for g in goals
                            if sim["goals"][g]["mod"].get("group")}
                outcomes[index].append(dict(goal=goals[0], other=goals[1] if len(goals) > 1 else None,
                                            method=index, price=price, peers=len(asks), probability=probability,
                                            estimated=not method["complete"], age=age, rarity=rarity,
                                            _families=families, _investment=base+cost, _four=count == 4))
    results = [combine_outcomes(rows, rows[0]["_investment"], four=rows[0]["_four"])
               for rows in outcomes.values()]
    return sorted(results, key=lambda row: -row["ev"])


def live_samples(item, sale, rates):
    samples = list(sale.get("_samples") or [])
    searches = [(sale["_focus_query"], sale["_focus"][1])] if sale.get("_focus_query") else []
    for rarity, filters in sale.get("_peer_filters", {}).items():
        searches.append((dict(rarity=rarity, stats=filters, corrupted=False,
                              min_matches=2 if rarity == "rare" and item["rarity"] == "NORMAL" else 1),
                         sale["_craft_peers"][rarity]))
    for query, data in searches:
        if (data.get("error") or (data.get("reliability") or {}).get("partial")
                or data.get("league") != (sale.get("market") or {}).get("league")):
            continue
        rows = [dict(o, ex=o["amount"]*rates[o["currency"]]) for o in data.get("observations") or []
                if o.get("base") == item.get("base_name") and rates.get(o.get("currency")) and not o.get("corrupted")]
        if query is sale.get("_focus_query"):
            keys = {f["text"] for f in query["stats"]}
            # A fresh empty or thin search invalidates old estimates for the same target.
            samples = [(r, q, at, [o for o in offers if not keys.issubset(o.get("rolls") or {})])
                       if r == query["rarity"] else (r, q, at, offers) for r, q, at, offers in samples]
        samples.insert(0, (query["rarity"], query, time.time()-(data.get("saved_age") or 0), rows))
    return samples


def scout(item, sim, sale, odds):
    if not sim or not sale.get("_basis"):
        return
    raw, fx, _, _, spec = sale["_basis"]
    market = sale.get("market") or {}
    rates = {**fx, "exalted": 1}
    plan = (market.get("plans") or {}).get("market") or {}
    base = plan.get("amount", 0)*rates.get(plan.get("currency"), 0)
    samples = market_journal.load(raw.get("league"), item.get("base_name"))
    sale["_samples"] = samples
    sale["_trend"] = market_journal.trend(samples, spec)
    rows = market_routes(sim, item, odds, samples, rates, base, scouting=True)
    if rows and rows[0]["ev"] > 0:
        sale["_target"] = rows[0]


def hint(item, parsed, value, sale):
    """Alt+E never spends an extra trade request to look for crafts."""
    from app import craft_simulator
    from app.craft_odds import craft_pool
    raw, fx, _, _, spec = sale["_basis"]
    market = sale.get("market") or {}
    plan = (market.get("plans") or {}).get("market") or {}
    rates = {**fx, "exalted": 1}
    base = plan.get("amount", 0)*rates.get(plan.get("currency"), 0)
    if not base or not item or market.get("reference_count") or market.get("similar"):
        return {}
    samples = market_journal.load(raw.get("league"), item.get("base_name"))
    result = {"trend": market_journal.trend(samples, spec)}
    if not samples or not any(r in ("magic", "rare") for r, *_ in samples):
        return result
    sim = craft_simulator.simulate(item, parsed, value, False)
    if not sim:
        return result
    pool = craft_pool(item, parsed, value)
    routes = market_routes(sim, item, pool, samples, rates, base)
    if routes and routes[0]["ev"] > 0:
        result["margin"] = routes[0]["ev"]
    return result
