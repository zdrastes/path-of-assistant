"""24-hour listing guidance. Offers describe competition, only explicit outcomes describe sales."""
from __future__ import annotations

import time

from app.tools.trade_price import _DPS, _rolls
from app.item_equipment import MINIMUM, ELEMENTS, CHAOS, measures

UNITS = ("exalted", "regal", "divine", "chaos", "alch", "vaal", "aug", "transmute")
_HOUR = 3600


def _strength(item, parsed, spec):
    # Never substitute total DPS for the physical or elemental component a buyer filters on.
    dps = parsed.get("dps") or {}
    selected = {label: dps.get(stat) for stat, label in _DPS.items() if spec.get("min_" + label.lower())}
    if any(not v or v <= 0 for v in selected.values()):
        return {}
    totals = measures(parsed)
    selected.update({k:v for k,v in totals.items() if k not in _DPS and spec.get(MINIMUM.get(k))})
    stats = spec.get("stats") or []
    for key, label in (("elemental_res", ELEMENTS), ("chaos_res", CHAOS)):
        if key in totals and any(isinstance(s,str) and s.endswith(label) for s in stats):
            selected[key] = totals[key]
    own = _rolls(item.get("explicits") or [], {})
    keys = _rolls(stats, {})
    # Only use positive, higher-is-better stats that actually mattered to this search.
    return selected | {k: own[k][1] for k in keys if k in own and own[k][1] > 0
            and not any(word in k for word in ("reduced", "taken", "cost", "lose", "duration", "less "))}


def _resistances(values):
    keys = ("+#% to fire resistance", "+#% to cold resistance", "+#% to lightning resistance")
    return sum(values.get(k, 0) for k in keys) + 3 * values.get("+#% to all elemental resistances", 0)


def _compare(own, rolls):
    if not own:
        return None
    elemental = {k for k in own if _resistances({k: own[k]})}
    if len(elemental) >= 2 and _resistances(rolls) > 0:
        own = {k: v for k, v in own.items() if k not in elemental} | {"resistances": _resistances(own)}
        rolls = {**rolls, "resistances": _resistances(rolls)}
        if len(own) == 1:
            return rolls["resistances"] / own["resistances"]
    if not own.keys() <= rolls.keys():
        return None
    if len(own) == 1:
        key = next(iter(own))
        return rolls[key] / own[key] if key in (*_DPS.values(), *MINIMUM, "elemental_res", "chaos_res") else None
    # Require the same combination. A single high roll cannot offset multiple missing stats.
    ratios = [rolls[key] / value for key, value in own.items()]
    if min(ratios) < .95 and max(ratios) > 1.05:
        return 1.0
    return sum(min(1.5, ratio) for ratio in ratios) / len(ratios)


def evidence(raw, market, rates, item, parsed, spec):
    plans = market.get("plans") or {}
    if not plans.get("market"):
        return None
    unit = market["price"]["currency"]
    own = _strength(item or {}, parsed, spec)
    now = time.time()
    rows = []
    for row in raw.get("observations") or []:
        if not market.get("converted") and row["currency"] != unit:
            continue
        price = row["amount"] * (rates[row["currency"]] if market.get("converted") else 1)
        stamp = row.get("listed")
        age = (now - stamp) / _HOUR if stamp and 0 < stamp <= now else None
        rows.append((round(price, 2), age, _compare(own, {**(row.get("rolls") or {}), **(row.get("equipment") or {})})))
    if len(rows) < 5:
        return None
    tiers = {}
    for key, plan in plans.items():
        amount = plan["amount"]
        if plan["currency"] != unit:
            if not rates.get(unit) or not rates.get(plan["currency"]):
                return None
            amount *= rates[plan["currency"]] / rates[unit]
        price = round(amount, 2)
        tiers[key] = dict(cheaper=sum(p < price for p, _, _ in rows),
                          stronger=sum(p <= price and r is not None and r > 1.05 for p, _, r in rows),
                          at_or_below=sum(p <= price for p, _, _ in rows),
                          price=price)
    ages = [a for _, a, _ in rows if a is not None]
    ratios = [r for _, _, r in rows if r is not None]
    profile = {**own, **{k: spec[k] for k in ("min_total_augment_sockets",) if spec.get(k)}}
    for line in spec.get("required_stats") or []:
        if isinstance(line, str) and line.endswith(" (implicit)"):
            profile[line] = 1
    group = [parsed.get("item_class"), parsed.get("rarity"), spec.get("item_name") or "",
             bool(spec.get("corrupted")), sorted(profile)]
    return dict(tiers=tiers, sample=len(rows), dated=len(ages), old=sum(a >= 24 for a in ages),
                compared=len(ratios), behind=sum(r > 1.05 for r in ratios), ahead=sum(r < .95 for r in ratios),
                group=group, profile=profile, rates={k: rates[k] for k in UNITS if rates.get(k)}, unit=unit)


def _personal(history, league, signals):
    """Use historical FX at appraisal time. A withdrawal or short exposure is inconclusive."""
    if not league or not signals["group"][0] or not (signals["profile"] or signals["group"][2]):
        return []
    rows = []
    for row in history:
        event = row.get("outcome") or {}
        if event.get("status") not in ("sold", "unsold"):
            continue
        sale = row["sale"]
        old = sale.get("outlook") or {}
        if old.get("group") != signals["group"] or (sale.get("market") or {}).get("league") != league:
            continue
        prior = old.get("profile") or {}
        if any(not isinstance(prior.get(k), (float, int)) or not .8 <= prior[k] / v <= 1.25
               for k, v in signals["profile"].items()):
            continue
        hours = event.get("hours")
        amount = event.get("amount")
        if not isinstance(hours, (float, int)) or not isinstance(amount, (float, int)) or amount <= 0:
            continue
        if event["status"] == "unsold" and hours < 24:
            continue
        unit = signals["unit"]
        if event.get("currency") != unit:
            fx = old.get("rates") or {}
            if not fx.get(event.get("currency")) or not fx.get(unit):
                continue
            amount *= fx[event["currency"]] / fx[unit]
        rows.append((amount, event["status"] == "sold" and hours <= 24))
    return rows


def revenue_order(tiers, plans, unit, rates, eligible):
    """Cash expected within 24h. Unsold inventory is not a realized loss."""
    fx = {**rates, "exalted": 1}
    values = {}
    choices = [key for key in plans if eligible(key)]
    for key in choices:
        tier = tiers.get(key)
        plan = plans[key]
        if not tier or tier.get("probability") is None:
            continue
        amount = plan["amount"]
        if plan["currency"] != unit:
            if not fx.get(plan["currency"]) or not fx.get(unit):
                continue
            amount *= fx[plan["currency"]] / fx[unit]
        values[key] = amount * tier["probability"] / 100
        tier.update(revenue24=round(values[key], 4), revenue_unit=unit)
    return values if len(values) == len(choices) and len(values)>1 else {}


def reconcile(sale, signals, history, merchant=()):
    """Recompute on each parallel result without mutating earlier previews or the offer cache."""
    market = sale["market"]
    history = _personal(history, market.get("league"), signals)
    size = signals["sample"]
    matched = signals["compared"]
    covered = matched >= max(5, size / 2)
    behind = covered and signals["behind"] >= .6 * matched
    ahead = covered and signals["ahead"] >= .6 * matched
    stale = signals["dated"] >= max(5, size * .75) and signals["old"] >= .6 * signals["dated"]
    crowded = (market.get("liquidity") or {}).get("reason") == "competition"
    # Price, competition and timing use observed evidence only.
    rates = signals["rates"]
    unit = signals["unit"]
    floor = 1 if unit == "regal" else (
        rates["regal"] / rates[unit] if rates.get("regal") and rates.get(unit) else None)

    def eligible(key):
        plan = market["plans"].get(key)
        if not plan:
            return False
        if plan["currency"] == "regal":
            return plan["amount"] >= 1
        if floor is None:
            return True  # Never manufacture a cross-rate.
        if not rates.get(plan["currency"]) or not rates.get(unit):
            return False
        value = plan["amount"] * rates[plan["currency"]] / rates[unit]
        return value >= floor - 1e-9

    tiers = {}
    previous = 3
    ceiling = alternate_ceiling = 1.0
    trial = signals.get("trial")
    comparisons = []
    for key in ("quick", "market", "patient"):
        tier = signals["tiers"].get(key)
        if not tier:
            continue
        # A manual outcome can refer to the same sale. Never add the two samples.
        # A quick quote can be 1 regal even when the market is measured in ex.
        # Match the actual quote without repricing a historical sale at today's rate.
        quote = market["plans"][key]
        recorded = [won for currency, price, won in merchant if currency == quote["currency"]
                    and abs(price / quote["amount"] - 1) <= .15]
        # These counts include historical FX conversions. Never count the same receipt twice.
        horizon = signals.get("horizons", {}).get(key, {}).get("24")
        if horizon:
            recorded = [True]*horizon["wins"] + [False]*(horizon["n"]-horizon["wins"])
        manual = [won for price, won in history if abs(price / tier["price"] - 1) <= .15]
        outcomes = recorded if recorded and (len(recorded) >= 3 or not manual) else manual
        wins, n = sum(outcomes), len(outcomes)
        positive = n >= 3 and wins * 3 >= 2 * n
        negative = n >= 3 and wins * 3 <= n
        # Count competition at this actual ask once. More expensive items are not
        # substitutes at this price, and their age does not establish a failed sale.
        clear = tier["at_or_below"] <= .20 * size and not tier["stronger"]
        dominated = covered and tier["stronger"] >= max(2, matched * .25)
        congested = tier["at_or_below"] >= .6 * size and (crowded or stale)
        if positive:
            rank = 2
        elif not covered and n < 3:
            rank = None
        elif negative or dominated or (congested and not ahead) or tier["cheaper"] >= .6 * size:
            rank = 0
        elif (ahead or clear) and not (stale or crowded) and signals["dated"] >= .75 * size:
            rank = 2
        else:
            rank = 1
        probability = (wins+1)/(n+2) if n>=5 else None
        fitted = signals.get("personal",{}).get("demand",{}).get(key)
        if n >= 5 and fitted is not None and recorded and outcomes is recorded:
            # Limited weight on a validated private model, with shrinkage for sparse peers.
            share = min(.4, signals["personal"].get("demand_weight",.4), n/(n+5))
            probability = (1-share)*(wins+1)/(n+2)+share*fitted
            if n>=3 and not positive and not negative and rank is not None:
                rank = 0 if probability < .35 else 2 if probability > .65 else rank
        limit = previous
        if rank is not None:
            rank = min(previous, rank)
            previous = rank
        tiers[key] = {**tier, "chance": "unknown" if rank is None else ("low", "medium", "high")[rank],
                      "wins": wins, "trials": n}
        if recorded and outcomes is recorded:
            tiers[key]["merchant"] = True
        # Beta(1,1) prior keeps small personal samples away from false 0/100% certainty.
        if probability is not None:
            if limit < 2:
                # A cheaper tier supported only by qualitative evidence cannot
                # justify inventing a numeric upper bound at the next price.
                if (limit == 0 and probability >= .35 or limit == 1 and probability > .65) and ceiling == 1:
                    continue
            ceiling = min(ceiling, probability)
            selected = ceiling
            if trial:
                from app.model_registry import demand, BASE, NEXT, SIMPLE
                alternate_ceiling = demand(tiers[key], signals, ceiling, alternate_ceiling)
                comparisons.append(dict(amount=quote["amount"], currency=quote["currency"],
                                        predictions={BASE: round(ceiling, 2), NEXT: round(alternate_ceiling, 2),
                                                     SIMPLE: wins/n}))
                if trial["demand_version"] == NEXT:
                    selected = alternate_ceiling
            tiers[key]["probability"] = round(100*selected)
            if rank is not None:
                previous = min(limit, 0 if selected < .35 else 2 if selected > .65 else 1)
                tiers[key]["chance"] = ("low", "medium", "high")[previous]
            if fitted is not None and outcomes is recorded:
                tiers[key]["model"] = True

    if trial:
        signals = {**signals, "trial": {**trial, "demand": comparisons}}
    central = tiers["market"]
    quick = eligible("quick")
    best = tiers["quick"] if quick else central
    reason = "stronger" if behind else "stale" if stale else "crowded" if crowded else "normal"
    pick = None
    if not eligible("market"):
        sale["decision"], reason = "skip", "floor"
    elif central["chance"] == "high" and central["trials"] >= 3:
        sale["decision"], pick, reason = "list", "market", "normal"
    elif best["chance"] == "low" and best["trials"] >= 3 and 3 * best["wins"] <= best["trials"]:
        sale["decision"], reason = "skip", "past"
    elif best["chance"] == "low" and (best["stronger"] >= 2 or (stale and best["at_or_below"] >= .6 * size)):
        sale["decision"] = "skip"
    elif (best["chance"] == "unknown" and sale["decision"] == "list"
          and not (crowded or stale)):
        # A useful combination with a sound price may lack comparable numeric rolls.
        # Keep the listing recommendation but don't invent a 24h likelihood.
        pick = "market"
    elif best["chance"] in ("unknown", "low"):
        sale["decision"] = "check"
    else:
        discount = quick and (central["chance"] in ("low", "unknown") or
                              (central["chance"] != "high" and (behind or stale or crowded)))
        pick = "quick" if discount else "market"
        trial = tiers[pick]["chance"] == "medium" and (behind or stale or crowded)
        if trial and (tiers[pick]["stronger"] or tiers[pick]["at_or_below"] > .25 * size):
            sale["decision"], pick = "check", None
        else:
            sale["decision"] = "list"
            if trial:
                reason = "trial"
    # Compare only tradeable quotes with evidence at every eligible price.
    ranked = revenue_order(tiers, market["plans"], unit, rates, eligible)
    optimized = bool(pick and ranked and pick in ranked)
    if optimized:
        pick = max(ranked, key=lambda k: (ranked[k], k == pick))
    sale["outlook"] = {**signals, "tiers": tiers, "pick": pick, "reason": reason, "optimized": optimized,
                       "after": "quick" if pick == "market" and quick else None}
