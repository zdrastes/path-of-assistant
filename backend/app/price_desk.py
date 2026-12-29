"""Interactive searches are short-lived read-only variants of an actual appraisal."""
from __future__ import annotations

from collections import OrderedDict
import math
import re
import secrets
import time
from typing import Literal

from pydantic import BaseModel, Field

from app import market_watch
from app.item_equipment import CHAOS, ELEMENTS, MINIMUM, measures
from app.item_sale import sale_search
from app.sale_market import estimate, rates_for
from app.tools.trade_price import _DPS, _rolls, price_check, price_check_enabled

_sessions = OrderedDict()
_METRICS = {**MINIMUM, "sockets":"min_total_augment_sockets"}


class Refine(BaseModel):
    token: str = Field(max_length=48)
    mode: Literal["quick", "exact", "wide"]
    selected: list[int] = Field(max_length=32)
    base: bool = False


def controls(item, parsed, spec):
    own = measures(parsed)
    options = []
    for key, param in _METRICS.items():
        if spec.get(param):
            options.append(dict(key=key, param=param, value=own.get(key, spec[param]), active=True))
    lines = item.get("explicits") or []
    blocked = {re.sub(r"\d+", "#", s) for s in spec.get("required_stats", [])}
    seen = set()
    for line in [*spec.get("stats", []), *([] if spec.get("item_name") else lines)]:
        if not isinstance(line, str):
            continue
        shape = re.sub(r"\d+", "#", line)
        if shape in seen or shape in blocked:
            continue
        seen.add(shape)
        matches = [s for s in lines if re.sub(r"\d+", "#", s) == shape]
        exact = matches[0] if len(matches) == 1 else line
        for key, label in (("elemental_res", ELEMENTS), ("chaos_res", CHAOS)):
            if key in own and line.endswith(label):
                exact = f"+{own[key]}% {label}"
        options.append(dict(line=exact, initial=line, active=line in spec.get("stats", [])))
    return options[:32]


def variant(ctx, request):
    original, options = ctx["spec"], ctx["options"]
    spec = {k:v for k,v in original.items() if k not in (*_METRICS.values(), "stats")}
    if request.base and ctx["base"] and not spec.get("item_name"):
        spec["base_type"] = ctx["base"]
    stats = []
    if not set(request.selected) <= set(range(len(options))):
        raise ValueError("invalid_filter")
    for i in sorted(set(request.selected)):
        opt = options[i]
        if "key" in opt:
            param, value = opt["param"], opt["value"]
            if request.mode == "quick":
                value = original[param]
            elif request.mode == "wide" and opt["key"] != "sockets":
                value = max(1, math.floor(value * .8))
            spec[param] = value
        else:
            line = opt["initial"] if request.mode == "quick" else opt["line"]
            if request.mode == "wide" and not re.search(r"less|reduced|cost|taken|level|-\d|duration", line, re.I):
                line = re.sub(r"(?<![\d.])\d{2,}(?![\d.])", lambda m: str(int(int(m[0])*.8)), line)
            stats.append(line)
    if stats:
        spec["stats"] = stats
    if not (request.selected or spec.get("required_stats") or spec.get("base_type") or spec.get("item_name")):
        raise ValueError("empty")
    return spec


def compare(raw, rates, ctx, spec):
    own = ctx["own"]
    rows = []
    for obs in (raw.get("observations") or [])[:30]:
        values = {**(obs.get("rolls") or {}), **(obs.get("equipment") or {})}
        unit = obs["currency"]
        rate = 1 if unit == "exalted" else rates.get(unit)
        rows.append(dict(base=obs.get("base"), listed=obs.get("listed"), currency=unit, amount=obs["amount"],
                         ex=obs["amount"] * rate if rate else None,
                         values={k:values[k] for k in own if k in values}))
    rows.sort(key=lambda r:r["ex"] or math.inf)
    # Compare against at least four OTHER sellers. Avoid suspect floors and thin, stale or partial feeds.
    confidence = raw.get("reliability") or {}
    relevant = {k for k in own if spec.get(_METRICS.get(k)) or k in _DPS.values() and spec.get("min_" + k.lower())}
    relevant |= set(_rolls(spec.get("stats", []), {})) & own.keys()
    for key, label in (("elemental_res", ELEMENTS), ("chaos_res", CHAOS)):
        if key in own and any(s.endswith(label) for s in spec.get("stats", [])):
            relevant.add(key)
    if (not raw.get("similar") and "saved_age" not in raw and not raw.get("error")
            and confidence.get("sellers", 0) >= 5 and not confidence.get("anonymous")
            and not confidence.get("partial") and (relevant or spec.get("item_name"))):
        for row in rows:
            if not row["base"] or not row["ex"] or not row["listed"] or not 0 <= time.time()-row["listed"] <= 86400:
                continue
            peers = sorted(other["ex"] for other in rows if other is not row and other["ex"]
                           and other["base"] == row["base"] and other["listed"]
                           and 0 <= time.time()-other["listed"] <= 86400
                           and all(0 < .9*row["values"].get(k, 0) <= other["values"].get(k, 0) <= row["values"].get(k, 0)*1.1 for k in relevant))
            if len(peers) >= 4 and peers[-1] <= peers[0]*2 and row["ex"] <= .8 * peers[0]:
                row["reference"] = peers[0]
                row["peers"] = len(peers)
    return rows


def start(item, parsed, value, sale):
    if not item or not price_check_enabled():
        return
    original = sale_search(item, parsed, value)
    if not original:
        props = parsed.get("properties") or {}
        rarity = str(parsed.get("rarity") or "").lower()
        if (not item.get("ok") or not parsed.get("item_class") or rarity not in ("magic","rare")
                or props.get("unidentified") or props.get("mirrored") or not item.get("explicits")):
            return
        original = dict(category=parsed["item_class"], rarity=rarity, corrupted=bool(props.get("corrupted")), stats=[])
    raw, rates, _, _, active = sale.get("_basis") or ({}, {}, None, None, original)
    if raw.get("league"):
        original = dict(original, league=raw["league"])
    own = {k:v for k,v in measures(parsed).items() if k in _METRICS and k not in _DPS}
    own.update({k:v for k,(_,v) in _rolls(item.get("explicits") or [], {
        label.lower(): (parsed.get("dps") or {}).get(key) for key,label in _DPS.items()}).items() if math.isfinite(v)})
    ctx = dict(spec=original, options=controls(item, parsed, original), own=own, base=item.get("base_name"))
    if raw.get("url") and raw.get("league") and not raw.get("error") and not raw.get("saved_age"):
        ctx["watch"] = (dict(active, league=raw["league"]), raw["url"])
    token = secrets.token_urlsafe(16)
    _sessions[token] = time.monotonic(), ctx
    while len(_sessions) > 80:
        _sessions.popitem(last=False)
    return dict(token=token, trackable=bool(ctx.get('watch')), changes=market_watch.describe(raw), options=ctx["options"], own=own,
                base=None if original.get("base_type") or original.get("item_name") else ctx["base"],
                required=original.get("required_stats", []), rows=compare(raw, rates, ctx, active))


async def refine(request):
    stamp, ctx = _sessions.get(request.token, (0, None))
    if not ctx or time.monotonic()-stamp > 1800:
        return {"error":"expired"}
    if not price_check_enabled():
        return {"error":"disabled"}
    try:
        spec = variant(ctx, request)
    except ValueError as exc:
        return {"error":str(exc)}
    raw = await price_check(spec)
    result = {k:raw.get(k) for k in ("url","total","error","retry_after_seconds")}
    if raw.get("error"):
        return result
    rates = await rates_for(raw.get("league"))
    if raw.get("url") and raw.get("league"):
        ctx["watch"] = (dict(spec, league=raw["league"]), raw["url"])
        result.update(trackable=True, changes=market_watch.describe(raw))
        from app import craft_cache
        import asyncio
        await asyncio.to_thread(craft_cache.remember, spec, raw, rates)
    result["price"] = estimate(raw, rates).get("price")
    return {**result, "rows":compare(raw, rates, ctx, spec)}
