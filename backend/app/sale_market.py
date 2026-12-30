"""Appraisal-only currency conversion and liquidity signals from the same trade search."""
from __future__ import annotations

import asyncio
import math
import statistics
import threading
import time
from collections import Counter

import httpx

from app.tools.trade_price import MIN_LISTINGS_FOR_CONFIDENCE, _fmt_amount

RATES_URL = "https://poe.ninja/poe2/api/economy/exchange/current/overview"
_TTL = 15 * 60
_RETRY = 2 * 60
_cache: dict[str, tuple[float, dict[str, float]]] = {}
_lock = threading.Lock()
_UNITS = ("exalted", "chaos", "divine", "regal", "alch", "vaal", "aug", "transmute")


class RateBook(dict):
    """Keep the original observation times out of numeric rate iteration."""
    def __init__(self, values=(), timestamps=None):
        super().__init__(values)
        self.timestamps = dict(timestamps or {})


def _fetch(league: str) -> dict:
    response = httpx.get(RATES_URL, params={"league": league, "type": "Currency"}, timeout=2.5)
    response.raise_for_status()
    return response.json()


def _load(league: str) -> dict[str, float]:
    # Only a league name leaves this process. No session cookies, build, item or seller data.
    with _lock:
        expiry, rates = _cache.get(league, (0, {}))
        if expiry > time.monotonic():
            return rates
        try:
            values = {}
            for row in _fetch(league)["lines"]:
                if not isinstance(row, dict):
                    continue
                amount, unit = row.get("primaryValue"), row.get("id")
                if isinstance(unit, str) and type(amount) in (float, int) and 1e-12 < amount < 1e12:
                    values[unit] = amount
            base = values["exalted"]
            rates = RateBook({unit: amount / base for unit, amount in values.items()}, dict.fromkeys(values, time.time()))
        except (httpx.HTTPError, KeyError, ValueError, TypeError, OSError):
            rates = {}
        _cache[league] = (time.monotonic() + (_TTL if rates else _RETRY), rates)
        return rates


async def rates_for(league: str) -> dict[str, float]:
    if not league:
        return {}
    from app.market_sources import cached
    fallback = await asyncio.to_thread(cached, league)
    if fallback:
        fallback["exalted"] = 1.
    try:
        live = await asyncio.wait_for(asyncio.to_thread(_load, league), timeout=3)
        return RateBook({**fallback, **live}, {**getattr(fallback, "timestamps", {}), **getattr(live, "timestamps", {})})
    except (TimeoutError, RuntimeError):
        return fallback


def _listing_options(amount: float, currency: str, rates: dict) -> list[tuple[float, dict]]:
    """Closest whole quotes first. Compare all tiers in the sample's currency."""
    nearest = math.floor(amount + .5)
    options = []
    if nearest > 0:
        options.append((nearest, {"amount": nearest, "currency": currency}))
    base = rates.get(currency)
    if amount == nearest or not base:
        return options
    for unit in _UNITS:
        rate = rates.get(unit)
        if unit == currency or not rate:
            continue
        count = math.floor(amount * base / rate + .5)
        if not 1 <= count <= 1000:
            continue
        value = count * rate / base
        equivalent = _fmt_amount(value)
        # Allow the old, wider tolerance only below one unit where whole asks are scarce.
        if equivalent > 0 and abs(value / amount - 1) <= (.2 if amount < 1 else .05):
            options.append((value, {"amount": count, "currency": unit, "equivalent": equivalent}))
    return sorted(options, key=lambda pair: abs(pair[0] - amount))


def _plans(targets: dict | None, rates: dict) -> dict:
    if not targets:
        return {}
    currency = targets["currency"]
    options = {key: _listing_options(targets[key], currency, rates)
               for key in ("quick", "market", "patient")}
    # Choose the closest market quote that keeps the most distinct observed tiers.
    # Require strict ordering even at the precision shown in the overlay.
    plans = {}
    for value, market in options["market"]:
        candidate = {"market": market}
        for key, direction in (("quick", -1), ("patient", 1)):
            if targets[key] == targets["market"]:
                continue
            for other, quote in options[key]:
                if (_fmt_amount(other) - _fmt_amount(value)) * direction > 0:
                    candidate[key] = quote
                    break
        if len(candidate) > len(plans):
            plans = candidate
    return plans


def _liquidity(sample: list[tuple], total: int, targets: dict | None) -> dict:
    unknown = {"level": "unknown", "reason": "insufficient"}
    if not targets or len(sample) < MIN_LISTINGS_FOR_CONFIDENCE:
        return unknown
    now = time.time()
    ages = [now - t for _, t in sample if t and 0 < t <= now]
    tied = sum(abs(v / targets["market"] - 1) <= .01 for v, _ in sample)
    if total >= 100 and tied >= .6 * len(sample):
        return {"level": "low", "reason": "competition"}
    if len(ages) < max(5, .75 * len(sample)):
        return unknown
    if statistics.median(ages) >= 3 * 86400:
        return {"level": "low", "reason": "old"}
    if (total < 100 and sum(a <= 86400 for a in ages) >= 2 * len(ages) / 3
            and targets["patient"] <= targets["quick"] * 1.4):
        return {"level": "high", "reason": "recent"}
    return {"level": "medium", "reason": "mixed"}


def _reference_band(sample: list[tuple], unit: str) -> tuple[dict, int] | None:
    """A competitive group for dispersed asks. Avoid isolated lows and separated markets."""
    prices = sorted(p for p, _ in sample)
    if len(prices) < 10:
        return None
    # Look only near the floor. A handful of cheap outliers must not anchor
    # the whole range, nor can a wall of much dearer listings set the price.
    band = []
    for start in range(len(prices) // 10, len(prices) // 4 + 1):
        group = [p for p in prices[start:] if p <= 3 * prices[start]]
        if len(group) >= max(MIN_LISTINGS_FOR_CONFIDENCE, .4 * len(prices)) and len(set(group)) >= 3:
            band = group
            break
    if not band:
        return None
    low = _fmt_amount(band[(len(band) - 1) // 4])
    high = _fmt_amount(band[math.ceil(.9 * (len(band) - 1))])
    if low <= 0 or high <= low:
        return None
    # Pick a real interior ask nearest the median when many sellers share the floor.
    middle = statistics.median(band)
    inner = [p for p in band if low < _fmt_amount(p) < high]
    center = min(inner, key=lambda p: abs(p - middle)) if inner else middle
    return {"currency": unit, "quick": low, "market": _fmt_amount(center), "patient": high}, len(band)


def _repeated_quotes(observations, rates):
    """For cheap mixed markets, keep only repeated whole asks in the original currency."""
    if len(observations) < 10:
        return None
    prices = [r["amount"] * rates[r["currency"]] for r in observations]
    if min(prices) <= 0 or max(prices) > min(1, 4 * min(prices)):
        return None
    counts = Counter((int(r["amount"]), r["currency"]) for r in observations
                     if r["amount"] >= 1 and int(r["amount"]) == r["amount"])
    if not counts:
        return None
    market, count = counts.most_common(1)[0]
    if count <= len(observations) / 2:
        return None

    def value(q):
        return q[0] * rates[q[1]]

    def quote(q):
        return dict(amount=q[0], currency=q[1], equivalent=_fmt_amount(value(q)))

    plans = {"market": quote(market)}
    lower = [q for q, n in counts.items() if n >= 3 and value(q) <= .95 * value(market)]
    if lower:
        plans["quick"] = quote(min(lower, key=value))
    return plans, count


def outcome_price(amounts):
    """Alt+E's trimmed market midpoint for compatible ex-denominated leaves.

    Thin batches (3–4) only support a conservative floor. No synthetic buyers
    or new trade requests. Fractional ex is an accounting value, not a listing.
    """
    values = sorted(amounts)
    if len(values) < 3 or values[0] <= 0 or values[-1] > 3*values[0]:
        return None
    if len(values) < MIN_LISTINGS_FOR_CONFIDENCE:
        return values[0]
    return market_midpoint(values)


def market_midpoint(sorted_amounts):
    return _fmt_amount(statistics.median(sorted_amounts[len(sorted_amounts)//10:]))


def _lower_quotes(observations, rates, convert, unit, midpoint):
    """Lower competing asks, after ignoring the cheapest decile as possible bait.

    This is count/range evidence, never a sale forecast or a discounted target.
    """
    rows = sorted((r["amount"] * (rates[r["currency"]] if convert else 1),
                   r["amount"], r["currency"])
                  for r in observations if convert or r["currency"] == unit)
    if len(rows) < MIN_LISTINGS_FOR_CONFIDENCE or rows[0][0] <= 0 or rows[-1][0] <= 4 * rows[0][0]:
        return None
    cheaper = [r for r in rows[max(1, len(rows) // 10):] if r[0] <= .8 * midpoint]
    if len(cheaper) < 2:
        return None
    same_unit = len({r[2] for r in cheaper}) == 1
    return dict(currency=cheaper[0][2] if same_unit else unit,
                min=_fmt_amount(cheaper[0][1 if same_unit else 0]),
                max=_fmt_amount(cheaper[-1][1 if same_unit else 0]), count=len(cheaper))


def estimate(raw: dict, rates: dict[str, float], *, ordinary_gear=False) -> dict:
    """Never modify the guard's cache. Only combine currencies if every rate is known."""
    result = {k: v for k, v in raw.items() if k not in ("observations", "roll_medians")}
    price = raw.get("price")
    if not price:
        return result
    observations = raw.get("observations") or []
    main = price["currency"]
    units = {entry["currency"] for entry in observations}
    convert = len(units) > 1 and all(type(rates.get(u)) in (int, float)
                                      and 0 < rates[u] < math.inf for u in units)
    unit = "exalted" if convert else main
    sample = [(row["amount"] * (rates[row["currency"]] if convert else 1), row.get("listed"))
              for row in observations if convert or row["currency"] == main]
    targets = raw.get("targets")
    if convert:
        amounts = sorted(x[0] for x in sample)
        n = len(amounts)
        trimmed = amounts[n // 10:]
        lo = trimmed[(len(trimmed) - 1) // 4]
        hi = trimmed[math.ceil(3 * (len(trimmed) - 1) / 4)]
        median = market_midpoint(amounts)
        result["price"] = {"currency": unit, "min": _fmt_amount(amounts[0]), "max": _fmt_amount(amounts[-1]),
                           "median": median, "listings": n}
        flags = {**raw["reliability"], "mixed_currency": False, "listings": n,
                 "low_confidence": n < MIN_LISTINGS_FOR_CONFIDENCE}
        result["reliability"] = flags
        targets = None
        if not flags["partial"] and not flags["low_confidence"] and hi <= 3 * lo and _fmt_amount(lo) > 0:
            targets = {"quick": _fmt_amount(lo), "market": median, "patient": _fmt_amount(hi), "currency": unit}
        result["targets"] = targets
        result["converted"] = True
    reliability = result.get("reliability") or {}
    broad_gear = ordinary_gear and (raw.get("broad") or raw.get("similar"))
    if broad_gear and len(units) > 1 and not convert and not raw.get("error"):
        # A majority quoted in one currency is not a comparable market yet.
        result["reference_issue"] = "missing_rates"
        result["reliability"] = {**reliability, "mixed_currency": True}
        result["targets"] = targets = None
    eligible = (not raw.get("error") and (convert or len(units) == 1)
                and not any(reliability.get(k, True) for k in ("partial", "low_confidence", "mixed_currency")))
    lower = _lower_quotes(observations, rates, convert, unit, result["price"]["median"]) if broad_gear and eligible else None
    if lower:
        # A wide broad sample with multiple non-bait cheaper asks does not
        # justify promoting the more expensive majority to a recommended price.
        result["targets"] = targets = None
    result["liquidity"] = _liquidity(sample, raw.get("total", 0), targets)
    repeated_plans = None
    if not targets and eligible and not result.get("reference_issue"):
        band = _reference_band(sample, unit)
        if lower:
            independent = reliability.get("sellers") == len(sample) and not reliability.get("anonymous")
            if independent and band and band[0]["patient"] <= .8 * result["price"]["median"]:
                targets, result["reference_count"] = band
            else:
                result["reference_issue"] = "lower_quotes" if independent else "weak_sellers"
                if independent:
                    result["lower_quotes"] = lower
        elif band:
            targets, result["reference_count"] = band
        elif convert and (repeated := _repeated_quotes(observations, rates)):
            repeated_plans, result["reference_count"] = repeated
            result["repeated_quotes"] = True
    result["plans"] = plans = repeated_plans or _plans(targets, rates)
    # A lower native quote must actually exist, even if trimmed out of the quartile.
    if convert and targets and plans and "quick" not in plans and not result.get("reference_count"):
        center = targets["market"]
        lower = [(r["amount"] * rates[r["currency"]], r) for r in observations
                 if r["currency"] in _UNITS and r["amount"] == int(r["amount"])
                 and .8 * center <= r["amount"] * rates[r["currency"]] <= .95 * center]
        if lower:
            value, row = max(lower, key=lambda pair: pair[0])
            market = plans["market"]
            if _fmt_amount(value) < _fmt_amount(market["amount"] * rates[market["currency"]]):
                plans["quick"] = dict(currency=row["currency"], amount=int(row["amount"]),
                                      equivalent=_fmt_amount(value), discount=round(100*(1-value/center)))
    if plans:
        stamps = getattr(rates, "timestamps", {}) or raw.get("rate_times", {})
        result["quote_basis"] = dict(
            originals=[[v, u, n] for (v, u), n in Counter((r["amount"], r["currency"]) for r in observations).items()],
            rates={u: rates[u] for u in _UNITS if u in rates},
            times={u: stamps[u] for u in _UNITS if u in rates and u in stamps},
            merged=[k for k in ("quick", "patient") if k not in plans])
    result["quick_sale"] = ({k: plans["quick"][k] for k in ("amount", "currency")} if "quick" in plans else None)
    if rates and unit in rates:
        quote_units = [plans.get(key, {}).get("currency") for key in ("market", "quick", "patient")]
        currency = unit if unit != "exalted" else next(
            (c for c in (*quote_units, main, "divine") if c in rates and c != "exalted"), None)
        if currency and _fmt_amount(rates[currency]) > 0:
            result["exchange"] = {"amount": _fmt_amount(rates[currency]), "currency": currency}
    return result
