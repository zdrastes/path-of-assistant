"""Rare equipment only. Erasure restricts removal, never the incoming affix."""
import asyncio
import math
import threading
import time

import httpx

from app.craft_base import _minimum, base_goals, stat_label
from app.craft_odds import craft_pool, expected_return
from app.item_text_table import load_reverse_table
from app.sale_market import RATES_URL, rates_for
from app.tools.trade import cached_league
from app.tools.trade_price import _rolls, price_check_enabled

_OMENS = {"Prefix": "omen-of-sinistral-erasure", "Suffix": "omen-of-dextral-erasure"}
_SIM_OMENS = {f"omen-of-{side}-{kind}" for side in ("sinistral", "dextral")
              for kind in ("annulment", "exaltation", "coronation", "crystallisation")} | {"omen-of-greater-exaltation"}
_cache = {}
_locks = {k: threading.Lock() for k in ("Ritual", "Essences", "Breach", "Runes", "Abyss", "Expedition", "Delirium", "Currency")}


_names = {}


def _prices(league, category):
    key = (category, league)
    with _locks[category]:
        expiry, data = _cache.get(key, (0, {}))
        if expiry > time.monotonic():
            return data
        try:
            response = httpx.get(RATES_URL, params={"league": league, "type": category}, timeout=2)
            response.raise_for_status()
            raw = response.json()
            primary = raw["core"]["primary"]
            data = {}
            _names[key] = {r["id"]:r["name"] for r in raw.get("items") or [] if isinstance(r, dict)
                           and isinstance(r.get("id"), str) and isinstance(r.get("name"), str)}
            for row in raw["lines"]:
                unit, price = row.get("id"), row.get("primaryValue")
                if not isinstance(unit, str) or not isinstance(primary, str):
                    continue
                if type(price) in (float, int) and 0 < price < 1e12:
                    data[unit] = (primary, price)
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OSError):
            data = {}
        _cache[key] = time.monotonic() + (900 if data else 120), data
        return data


async def materials(essences=False, catalysts=False, *, abyss=False):
    """Fetch once per league in parallel with the item search. Never send the item."""
    if not price_check_enabled():
        return "", {}
    try:
        league = await asyncio.to_thread(cached_league)
        if not league:
            return "", {}
        categories = ["Ritual", "Abyss"] if abyss else ["Ritual"]
        if essences:
            categories.append("Essences")
        if catalysts:
            categories.append("Breach")
        rates, *tables = await asyncio.gather(rates_for(league), *(
            asyncio.to_thread(_prices, league, category) for category in categories))
        return league, {**rates, **{key: price * rates[unit] for table in tables
                                    for key, (unit, price) in table.items() if rates.get(unit)}}
    except (TimeoutError, RuntimeError, OSError, ValueError):
        return "", {}


def eligible(item, parsed, value, space):
    mods = (value or {}).get("mods") or []
    return (item.get("rarity") == "RARE" and item.get("ok") and item.get("base_name")
            and item.get("type") not in {"Jewel", "Flask", "Charm", "Relic"}
            and not item.get("custom_limits") and not item.get("craft_locked")
            and not parsed.get("special_affixes") and not parsed.get("rune_mods")
            and space["status"] in {"full", "check", "limited", "promising"}
            and 1 <= len(mods) <= 6 and all(m.get("type") in _OMENS and m.get("tier") for m in mods)
            and all(sum(m["type"] == s for m in mods) == 3 - space.get(s.lower() + "es", -1)
                    for s in _OMENS))


def scenarios(item, parsed, value, space, targets, ru):
    """Price a specific removal + a single reachable target. Other results get zero revenue."""
    mods = value["mods"]
    table = load_reverse_table("ru") if ru else None

    def label(mod):
        return " / ".join(table.localize_stat(line) if table else line for line in mod["lines"])

    rows = []
    for side in _OMENS:
        candidates = [m for m in mods if m["type"] == side]
        if not candidates:
            continue
        weakest = min(candidates, key=lambda m: (bool(m["good"]), bool(m["fits"]),
                                                 -(m["tier"] - 1) / max(1, m["tiers"] - 1)))
        remaining = [m for m in mods if m is not weakest]
        after = {**item, "explicits": [line for m in remaining for line in m["lines"]]}
        slot = side.lower() + "es"
        slots = {**space, slot: space[slot] + 1}
        odds = craft_pool(after, parsed)
        row = dict(side=side, count=len(candidates), remove=label(weakest), strong=weakest["good"],
                   risks=[label(m) for m in candidates if m is not weakest],
                   complete=bool(odds and odds.complete), all_count=len(mods))
        rows.append(row)
        if not odds or odds.prefixes != 3 - slots["prefixes"] or odds.suffixes != 3 - slots["suffixes"]:
            row["complete"] = False
            continue
        # Search for a same-side improvement. Draw probabilities still include both
        # sides if both have vacancies. Don't call a repeat of an existing stat a hit.
        old = {key for line in item["explicits"] for key in _rolls([line], {})}
        pool = {key: tiers for key, tiers in targets(after, parsed["item_level"], slots).items()
                if key not in old and all(t[2] == side for t in tiers)}
        for key, ranges in base_goals(pool, odds).items():
            chance = odds.chance({key: ranges}, "chaos")
            if chance:
                low = min(ranges)[0]
                row.update(target=stat_label(key, low, ru), key=key, ranges=ranges,
                           chance=chance / len(candidates), plain_chance=chance / len(mods),
                           keep=[line for m in remaining for line in m["lines"]])
                break
    return rows


def _quote(row, raw, rates, item):
    """Require the same base and retained numeric lines. Never value an unrelated high-DPS weapon."""
    if not row.get("key") or raw.get("error") or (raw.get("reliability") or {}).get("partial"):
        return None
    keep = _rolls(row["keep"], {})
    if len(keep) != len(row["keep"]) or not keep:
        return None
    asks = []
    for offer in raw.get("observations") or []:
        rolls = offer.get("rolls") or {}
        rate = rates.get(offer["currency"])
        if (not rate or offer.get("base") != item["base_name"] or offer.get("explicit_lines") != len(keep) + 1
                or not all(k in rolls and v > 0 and v * .9 <= rolls[k] <= v * 1.1 for k, (_, v) in keep.items())):
            continue
        if any(lo <= rolls.get(row["key"], -math.inf) <= hi for lo, hi in row["ranges"]):
            asks.append(offer["amount"] * rate)
    asks.sort()
    if len(asks) >= 3 and asks[-1] <= 3 * asks[0]:
        return asks[(len(asks) - 1) // 4], len(asks)
    return None


def price_scenarios(rows, item, sale, base, materials_quote):
    raw, exchange, *_ = sale.get("_basis") or ({}, {})
    league, extra = materials_quote
    rates = {**(extra if league and league == raw.get("league", league) else {}), **exchange, "exalted": 1}
    for row in rows:
        quote = _quote(row, raw, rates, item)
        for key in ("keep", "ranges", "key"):
            row.pop(key, None)
        chaos = rates.get("chaos")
        omen = rates.get(_OMENS[row["side"]])
        if not chaos:
            continue
        row["plain_cost"] = chaos
        if omen:
            row["cost"] = chaos + omen
            divine = rates.get("divine")
            if divine and row["cost"] >= divine:
                row["divines"] = row["cost"] / divine
            if base:
                row["minimum"] = _minimum(base, chaos + omen, rates)
                if row.get("divines"):
                    row["minimum"] += f" / {math.floor((base + row['cost']) / divine) + 1} div"
        if quote and base and row["complete"]:
            row["price"], row["peers"] = quote
            row["plain_ev"] = expected_return(row["plain_chance"], quote[0], base, chaos)
            if omen:
                row["ev"] = expected_return(row["chance"], quote[0], base, chaos + omen)
    return rows
