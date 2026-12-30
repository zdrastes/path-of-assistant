"""Offline PoE 2 craft paths. Integrate all draws, sharing the work across target tiers."""
from collections import defaultdict
from functools import lru_cache
import math
import statistics

from app import poe2brain
from app.craft_base import _PRIORITY
from app.craft_odds import craft_pool, expected_return
from app.item_ratings import RANGE, _family, match_mods
from app.item_text_table import load_reverse_table
from app.tools.trade_price import _rolls
from app.craft_market import market_routes, retained, live_samples


def _grades(unit):
    magic = unit in ("transmute", "aug")
    slug = {"transmute": "orb-of-transmutation", "aug": "orb-of-augmentation"}.get(unit, unit + "-orb")
    return ((unit, 1), ("greater-" + slug, 44 if magic else 35), ("perfect-" + slug, 70 if magic else 50))


def _graded(entries, p, s, step, floor):
    eligible = [r for r in entries if r[0]["level"] >= floor]
    return draw(eligible, p, s, (step,)) if eligible else {}


@lru_cache(maxsize=96)
def _distribution(groups, prefixes, suffixes, steps):
    """Marginal probability per group. Merge paths that leave the same occupied groups and slots."""
    states = {(0, prefixes, suffixes): 1.0}
    hits = [0.] * len(groups)
    for step, (limit, forced) in enumerate(steps):
        following = defaultdict(float)
        for (used, p, s), probability in states.items():
            allowed = [(i, side, w) for i, (side, _, w, bit) in enumerate(groups)
                       if not used & bit and (not forced or side == forced) and (p if side == "p" else s) < limit]
            total = sum(w for _, _, w in allowed)
            if not total:
                return ()
            for i, side, weight in allowed:
                share = probability * weight / total
                hits[i] += share
                if step + 1 < len(steps):
                    following[used | groups[i][3], p + (side == "p"), s + (side == "s")] += share
        states = following
    return tuple(hits)


def draw(entries, prefixes, suffixes, steps):
    weights = defaultdict(int)
    for mod, group, weight in entries:
        weights[mod["type"][0].lower(), group] += weight
    bits = {g: 1 << i for i, g in enumerate(sorted({g for _, g in weights}))}
    groups = tuple((side, g, w, bits[g]) for (side, g), w in sorted(weights.items()))
    if len(groups) > 80 and len(steps) > 2:
        return {}
    hits = _distribution(groups, prefixes, suffixes, tuple(steps))
    by_group = {(side, g): hit / w for (side, g, w, _), hit in zip(groups, hits)}
    return {m["id"]: min(1., by_group.get((m["type"][0].lower(), group), 0) * weight)
            for m, group, weight in entries}


def _pool(item, parsed):
    entries = []
    pool = craft_pool(item, parsed, catalogue=entries)
    if pool and entries:
        return entries, pool.prefixes, pool.suffixes, pool.complete, False
    # Some classes have no published weights. List available methods without inventing odds.
    active = match_mods(item.get("explicits") or [], item["mods"], parsed["item_level"])
    taken = set()
    for mod in active:
        groups = {m["group"] for m in item["mods"] if mod.get("affix") and m.get("affix") == mod["affix"]
                  and m["type"] == mod["type"]}
        if len(groups) != 1 or groups & taken:
            return [], 0, 0, False, True
        taken.update(groups)
    p = sum(m["type"] == "Prefix" for m in active)
    entries = [(m, m["group"], 1) for m in item["mods"] if m.get("group") and m["group"] not in taken
               and not m.get("genesis_only") and 0 < (m.get("level") or 0) <= parsed["item_level"]]
    return entries, p, len(active) - p, False, True


def _labels(mod, table):
    def describe(line):
        low, high = (RANGE.sub(pattern, line) for pattern in (r"\2", r"\3"))
        if table:
            low, high = table.localize_stat(low), table.localize_stat(high)
        return low if low == high else f"{low} … {high}"
    return " / ".join(describe(line) for line in mod["lines"])


def simulate(item, parsed, value, ru):
    if (item.get("craft_locked") or item.get("custom_limits") or parsed.get("special_affixes")
            or parsed.get("rune_mods") or not parsed.get("item_level") or not item.get("mods")
            or item.get("rarity") not in {"NORMAL", "MAGIC", "RARE"}
            or item.get("type") in {"Relic", "Jewel"}
            or any(not m.get("id") or not m.get("group") for m in item["mods"])):
        return None
    limited = item.get("type") in {"Charm", "Flask"}
    entries, p, s, complete, unknown = _pool(item, parsed)
    if not entries or (limited and item["rarity"] == "RARE"):
        return None
    methods, by_id = [], defaultdict(list)
    ordinary = (3, "")
    magic = (1, "")

    def add(units, chances, *, reliable=complete, missing=unknown, destructive=False, floor=1):
        if not any(chances.values()):
            return
        index = len(methods)
        methods.append(dict(units=units, complete=reliable, destructive=destructive))
        if floor > 1:
            methods[-1]["floor"] = floor
        for key, probability in chances.items():
            if probability:
                by_id[key].append([index, None if missing else min(1., probability)])

    def route(units, *steps):
        add(units, draw(entries, p, s, steps))

    def graded(unit, step):
        for slug, floor in _grades(unit):
            add([slug], _graded(entries, p, s, step, floor), floor=floor)

    rarity = item["rarity"]
    brain, forced = poe2brain.catalogue(item.get("base_name"))
    if rarity == "NORMAL":
        graded("transmute", magic)
        route(["transmute", "aug"], magic, magic)
        if not limited:
            route(["alch"], ordinary, ordinary, ordinary, ordinary)
            route(["transmute", "regal"], magic, ordinary)
            route(["transmute", "aug", "regal"], magic, magic, ordinary)
    if rarity == "MAGIC":
        if p + s < 2:
            graded("aug", magic)
            if not limited:
                route(["aug", "regal"], magic, ordinary)
        if not limited:
            for mod, _, _ in entries:
                # PoB2 restricts legal targets. Only add an external source for an exact match.
                known = list(mod.get("essences") or [])
                if poe2brain.match(mod, brain):
                    known.extend(forced.get(mod["id"], ()))
                for name in dict.fromkeys(known):
                    if name.startswith(("Lesser Essence of ", "Essence of ", "Greater Essence of ")):
                        add([name.lower().replace(" ", "-")], {mod["id"]: 1.0}, reliable=True, missing=False)
            route(["regal", "exalted"], ordinary, ordinary)
    if not limited and rarity in {"MAGIC", "RARE"} and p + s < 6:
        unit, kind = ("regal", "coronation") if rarity == "MAGIC" else ("exalted", "exaltation")
        graded(unit, ordinary)
        for side, direction in (("p", "sinistral"), ("s", "dextral")):
            route([f"omen-of-{direction}-{kind}", unit], (3, side))
        if rarity == "RARE" and p + s <= 4:
            route(["exalted", "exalted"], ordinary, ordinary)
            route(["omen-of-greater-exaltation", "exalted"], ordinary, ordinary)
    if rarity == "RARE" and value and not limited:
        # Chaos and annulment + exalt both remove before drawing. The omen
        # only controls its own step. A lost affix can become eligible again.
        mods = value["mods"]
        paths = []
        for removed in mods:
            keep = [line for m in mods if m is not removed for line in m["lines"]]
            subset, a, b, ok, absent = _pool({**item, "explicits": keep}, parsed)
            if not subset or a + b != len(mods) - 1:
                paths = []
                break
            paths.append((removed["type"], [_graded(subset, a, b, ordinary, floor)
                                            for _, floor in _grades("chaos")], ok, absent))
        for side, direction in ((None, ""), ("Prefix", "sinistral"), ("Suffix", "dextral")):
            options = [r for r in paths if not side or r[0] == side]
            if not options:
                continue
            for grade, (slug, floor) in enumerate(_grades("chaos")):
                # Removal odds do not change with grade. Never discard an
                # impossible removal branch and renormalise the other branches.
                if not all(any(o[1][grade].values()) for o in options):
                    continue
                mixture = defaultdict(float)
                for _, chances, _, _ in options:
                    for key, chance in chances[grade].items():
                        mixture[key] += chance / len(options)
                for kind, units in (("erasure", [slug]), ("annulment", ["annul", _grades("exalted")[grade][0]])):
                    add(([f"omen-of-{direction}-{kind}"] if side else []) + units, mixture,
                        reliable=all(o[2] for o in options), missing=any(o[3] for o in options),
                        destructive=True, floor=floor)

    table = load_reverse_table("ru") if ru else None
    levels = defaultdict(set)
    for m in item["mods"]:
        if not m.get("genesis_only"):
            levels[_family(m)].add(m["level"])
    goals = []
    for m in item["mods"]:
        if m["id"] not in by_id:
            continue
        tier = 1 + sum(l > m["level"] for l in levels[_family(m)])
        goals.append(dict(side=m["type"], tier=tier, level=m["level"], label=_labels(m, table),
                          paths=by_id[m["id"]], mod=m))
    if not goals:
        return None
    goals.sort(key=lambda g: (g["side"], g["tier"], g["label"]))
    result = dict(methods=methods, goals=goals, limited=limited, item_level=parsed["item_level"],
                  occupied=dict(prefixes=p, suffixes=s))
    if brain:
        checked = 0
        for goal in goals:
            cross = poe2brain.match(goal["mod"], brain)
            if cross:
                checked += 1
                goal["brain"] = dict(weight=cross[0], confidence=cross[1])
        if checked:
            result["brain_checked"] = checked
    example = _example(goals, methods)
    if example:
        result["example"] = example
    return result


def _example(goals, methods):
    """Illustrate a reachable tier without claiming it is profitable or risking an existing affix."""
    best = rank = None
    for i, goal in enumerate(goals):
        lines = [line.lower() for line in goal["mod"]["lines"]]
        priority = next((n for n, stat in enumerate(_PRIORITY) if any(stat in l for l in lines)), len(_PRIORITY))
        for j, chance in goal["paths"]:
            method = methods[j]
            if method["destructive"] or len(method["units"]) != 1:
                continue
            unit = method["units"][0]
            # Start with a simple roll, keeping a magic item magic if a slot is open.
            order = 0 if unit in {"transmute", "aug", "exalted"} else 1 if unit == "regal" else 2
            score = (order, priority, goal["tier"], -(chance or 0), -goal["level"])
            if rank is None or score < rank:
                best, rank = dict(goal=i, method=j, probability=chance), score
    return best


def _line(mod):
    if len(mod["lines"]) != 1:
        return None
    low, high = [_rolls([RANGE.sub(pattern, mod["lines"][0])], {}) for pattern in (r"\2", r"\3")]
    if low and low.keys() == high.keys():
        key = next(iter(low))
        return key, low[key][1], high[key][1]
    return None


def _outcomes(item, sale, rates):
    """Require timed sales on this base, retaining the original rolls, with one additional roll."""
    league = (sale.get("market") or {}).get("league")
    name = (item.get("base_name") or "").casefold()
    keep = _rolls(item.get("explicits") or [], {})
    if not league or not name or len(keep) != len(item.get("explicits") or []):
        return []
    samples = []
    for row in sale.get("_merchant") or []:
        profile = row.get("profile") or {}
        if (row.get("league") != league or profile.get("base") != name or profile.get("corrupted")
                or row.get("outcome") is not True or not row.get("sold") or not rates.get(row.get("currency"))):
            continue
        rolls = {k: v for k, v in (profile.get("rolls") or {}).items() if "#" in k}
        if len(rolls) != len(keep) + 1 or not all(k in rolls and v * .9 <= rolls[k] <= v * 1.1
                                                 for k, (_, v) in keep.items()):
            continue
        key = next(iter(rolls.keys() - keep.keys()))
        # Today's replacement value of the received currency, not historical FX.
        samples.append((profile.get("rarity"), key, rolls[key], row["amount"] * rates[row["currency"]]))
    return samples


def _comparables(item, sale, rates):
    league = (sale.get("market") or {}).get("league")
    if not league or not item.get("base_name"):
        return []
    batches = []
    searches = [(rarity, data, sale.get("_peer_filters", {}).get(rarity))
                for rarity, data in sale.get("_craft_peers", {}).items()]
    if sale.get("_focus") and not sale.get("_pair_filter"):
        key = sale.get("_focus_key")
        searches.append((*sale["_focus"], [{"text": key}] if key else None))
    for rarity, data, filters in searches:
        if data.get("league") != league or data.get("error") or (data.get("reliability") or {}).get("partial"):
            continue
        batch = []
        for offer in data.get("observations") or []:
            rate = rates.get(offer["currency"])
            if not rate or offer.get("base") != item["base_name"] or offer.get("corrupted"):
                continue
            rolls = retained(item, offer)
            if not rolls:
                continue
            added = rolls.keys()
            for key in added:
                # Incidental rolls in a targeted sample do not explain its price.
                if filters and not any(f["text"] == key and rolls[key] >= f.get("min", 0) for f in filters):
                    continue
                count = offer["explicit_lines"] - len(item.get("explicits") or [])
                batch.append((rarity, count, key, rolls[key], offer["amount"] * rate))
        if batch:
            batches.append(batch)
    return batches


def _ask(batches, rarity, count, key, low, high):
    from app.sale_market import outcome_price
    # The same listings can appear in both searches. Never pool overlapping samples.
    groups = [sorted(a for r, n, k, v, a in rows if r == rarity and n == count and k == key and low <= v <= high)
              for rows in batches]
    prices = [(price, len(g)) for g in groups if (price := outcome_price(g))]
    return min(prices, default=None)


def level_window(item, sim, route, odds):
    """Sweep verified ilvl breakpoints for a fresh base, holding outcome prices fixed."""
    if not odds or getattr(odds, "missing", 1) or item.get("rarity") != "NORMAL" or not route.get("outcomes"):
        return None
    method = sim["methods"][route["method"]]
    if len(method["units"]) != 1 or method["units"][0] not in {u for u, _ in _grades("transmute")}:
        return None
    prices = {r["goal"]: r["price"] for r in route["outcomes"]}
    # Marginals for a single draw are normalized tier weights. Removing
    # unavailable tiers and re-normalizing is exact for this method only.
    changes = defaultdict(lambda: [0., 0.])
    for i, goal in enumerate(sim["goals"]):
        probability = dict(goal["paths"]).get(route["method"])
        if probability:
            level = goal["level"]
            changes[level][0] += probability
            changes[level][1] += probability * prices.get(i, 0)
    if not changes or not math.isclose(sum(row[0] for row in changes.values()), 1., abs_tol=1e-6):
        return None
    levels = sorted(changes)
    best = revenue = weight = 0.
    window = None
    for level, end in zip(levels, levels[1:] + [sim["item_level"] + 1]):
        weight += changes[level][0]
        revenue += changes[level][1]
        score = revenue / weight - route["investment"]
        if window and window["high"]+1 == level and math.isclose(score, best):
            window["high"] = end-1
        elif score > best and 1 <= level < end <= 101:
            window = dict(low=level, high=end-1, estimated=bool(route.get("estimated")))
            best = score
    return window


def finish(sim, card, item, sale, quotes, odds=None):
    if not sim:
        return
    market = sale.get("market") or {}
    raw, fx, *_ = sale.get("_basis") or ({}, {})
    league, extra = quotes
    rates = {**(extra if league and league == raw.get("league", league) else {}), **fx, "exalted": 1}
    plan = (market.get("plans") or {}).get("market")
    base = plan["amount"] * rates.get(plan["currency"], 0) if card.get("price") and plan else 0
    sim["base"] = base or None
    for method in sim["methods"]:
        if all(rates.get(unit) for unit in method["units"]):
            method["cost"] = sum(rates[unit] for unit in method["units"])
    samples = _outcomes(item, sale, rates)
    peers = _comparables(item, sale, rates)
    estimated = bool(odds and not odds.missing and odds.estimates)
    card["estimated"] = estimated
    sim["estimated"] = estimated
    if sale.get("_focus"):
        data = sale["_focus"][1]
        card["focus"] = dict(error=data.get("error"), count=len(data.get("observations") or []))
    best = None
    batches = live_samples(item, sale, rates)
    from app import route_tree
    sim["tree"] = route_tree.plan(sim, item, odds, batches, rates, base)
    ranked = {r["method"]: r for r in market_routes(sim, item, odds, batches, rates, base)}
    standard_prices = {}
    top = next(iter(card.get("routes", [])), {})
    prices = {(key, lo, hi): price for key, lo, hi, price in top.pop("priced_tiers", [])}
    for i, goal in enumerate(sim["goals"]):
        line = _line(goal.pop("mod"))
        if line in prices:
            standard_prices[i] = prices[line]
        if not line or not base or not (samples or peers):
            continue
        key, low, high = line
        for index, probability in goal["paths"]:
            method = sim["methods"][index]
            units = method["units"]
            if ((not method["complete"] and not estimated) or method["destructive"]
                    or not probability or not method.get("cost")):
                continue
            rarity = "magic" if units[-1] in ("aug", "transmute") or units[-1].endswith(
                ("-orb-of-augmentation", "-orb-of-transmutation")) else "rare"
            # Alchemy queries require two simultaneous targets. base_report prices their joint odds.
            if "alch" in units:
                continue
            count = 2 if "omen-of-greater-exaltation" in units else sum(
                not u.startswith("omen-") for u in units)
            # A marginal chance cannot price an item with extra valuable rolls.
            # Multiple draws are priced only by joint outcomes or the policy tree.
            if count != 1:
                continue
            quote = _ask(peers, rarity, count, key, low, high)
            result = None
            if quote:
                price, n = quote
                ev = expected_return(probability, price, base, method["cost"])
                result = dict(price=price, peers=n, ev=ev)
            # Timed merchant receipts describe single additions only.
            hit, miss = [], []
            for r, k, v, amount in samples:
                if count == 1 and r == rarity:
                    (hit if k == key and low <= v <= high else miss).append(amount)
            if len(hit) >= 3 and (probability == 1 or len(miss) >= 3):
                price = statistics.median_low(hit)
                salvage = min(base, statistics.median_low(miss)) if miss else 0
                net = expected_return(probability, price, base, method["cost"], salvage)
                result = dict(price=price, peers=len(hit), ev=net, miss=salvage, wins=len(hit), misses=len(miss))
            if result:
                result.update(goal=i, method=index, probability=probability, estimated=not method["complete"],
                              outcome_filter=[rarity,key,low,high])
                if "wins" in result and result["ev"] > 0 and (not best or result["ev"] > best["ev"]):
                    best = result
                if index not in ranked or ("wins" in result and result["ev"] > ranked[index]["ev"]) or (
                        not ranked[index].get("outcomes") and result["ev"] > ranked[index]["ev"]):
                    ranked[index] = result
    if best:
        sim["opportunity"] = best
    sim["ranked"] = sorted(ranked.values(), key=lambda row: row["ev"], reverse=True)[:5]
    standard = max([0] + [r.get("ev", 0) for r in card.get("routes", [])]) if estimated or card.get("complete") else 0
    if sim["ranked"] and sim["ranked"][0]["ev"] > 0 and sim["ranked"][0]["ev"] >= standard:
        sim["preferred"] = sim["ranked"][0]
        if window := level_window(item, sim, sim["preferred"], odds):
            sim["window"] = window
        if sim["preferred"].get("age", 0) > 300:
            card["archive_age"] = sim["preferred"]["age"]
        card["action"] = "craft"
    elif standard > 0 and base:
        card["action"] = "craft"
        transmute = next((i for i, m in enumerate(sim["methods"]) if m["units"] == ["transmute"]), None)
        if standard_prices and transmute is not None and top.get("cost"):
            route = dict(outcomes=[dict(goal=i, price=v) for i, v in standard_prices.items()],
                         method=transmute, investment=base+top["cost"], estimated=estimated)
            if window := level_window(item, sim, route, odds):
                sim["window"] = window
    card["simulator"] = sim


def advice(card, sale, value):
    """A missing quote or a bad craft never justifies a vendor recommendation."""
    outlook = sale.get("outlook") or {}
    if not outlook or (sale.get("market") or {}).get("reference_count"):
        return
    tiers = outlook["tiers"]
    choice = outlook.get("pick") or ("quick" if "quick" in tiers and sale.get("decision") == "skip" else "market")
    tier = tiers[choice]
    card["demand"] = tier["chance"]
    sim = card.get("simulator") or {}
    if (sim.get("tree") or {}).get("ev", 0) > 0:
        card["action"] = "craft"
    if (card["action"] == "craft"
            or sim.get("opportunity") or sim.get("preferred")):
        return
    if sale.get("decision") == "list" and choice == "quick" and card.get("price"):
        price = sale["market"]["plans"]["quick"]
        card["price"] = f'{price["amount"]:g} {price["currency"]}'
    if sale.get("decision") != "skip" or tier["chance"] != "low" or not value:
        return
    card["action"] = "hold"
    if (outlook["reason"] in {"past", "stale", "stronger", "crowded"} and outlook["sample"] >= 10
            and value.get("mods") and not sim.get("limited")
            and not any(m.get("good") or not m.get("tier") for m in value["mods"])
            and tier["wins"] == 0 and tier["trials"] >= 3
            and not any((r.get("ev") or 0) > 0 or (r.get("plain_ev") or 0) > 0
                        for r in card.get("replacements", []))
            and 0 < (sim.get("base") or math.inf) <= outlook["rates"].get("regal", 0) * 1.1):
        card["action"] = "vendor"
