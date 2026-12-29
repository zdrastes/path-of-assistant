"""Private, local calibration of trade estimates. No merchant data goes to the CLI."""
from __future__ import annotations

from functools import lru_cache
from statistics import median

from app.item_equipment import offer_measures
from app.sale_demand import evidence
from app.sale_market import _listing_options
from app.tools.trade import translate_game_mod, translate_game_name
from app.tools.trade_price import _DPS, _TRADE_TAG, _offer_rolls

DAY = 86400
MIN_SAMPLE = 3
_DEFENCES = {"ar": "armour", "ev": "evasion_rating", "es": "energy_shield"}


@lru_cache(maxsize=2048)
def market_text(text, mod=False):
    if mod and text:
        text = _TRADE_TAG.sub(r"\1", text)
    if not text or text.isascii():
        return text
    if any("А" <= c <= "я" or c in "Ёё" for c in text):
        from app.item_text_table import load_table
        table = load_table("russian")
        if table:
            return (table.mod_line(text) if mod else table.base_types.get(text.lower())) or text
    return (translate_game_mod(text) if mod else translate_game_name(text, "item")) or text


def _name(text):
    return market_text(text).strip().casefold()


def item_profile(row, previous=None):
    """Reuse the trade parser; keep normalized numeric rolls only."""
    data = row.details
    if not data or not row.base:
        return previous
    lines = [market_text(s, True) for s in data.mods]
    rolls = _offer_rolls({"explicitMods": lines, "extended": data.stats})
    rolls.update(offer_measures({"explicitMods": lines, "extended": data.stats}))
    if data.sockets:
        rolls["sockets"] = data.sockets
    if "Immune to Curses" in lines:
        rolls["Immune to Curses (implicit)"] = 1
    profile = dict(base=_name(row.base), rarity=data.rarity, corrupted=data.corrupted,
                   unique=_name(row.name) if data.rarity == "unique" else "")
    if previous and all(previous.get(k) == v for k, v in profile.items()):
        rolls = {**previous["rolls"], **rolls}
    if not rolls and not profile["unique"] and data.rarity != "normal":
        return None
    return {**profile, "rolls": rolls}


def examples(data, now):
    """One latest observation per league/item. Missing listings do not imply sales."""
    latest = {}
    for table, field in (("offers", "indexed"), ("sales", "sold")):
        for key, row in data.get(table, {}).items():
            ref = key.partition(":")[0]
            if row[field] >= latest.get(ref, (0,))[0]:
                latest[ref] = row[field], row
    result = []
    for stamp, row in latest.values():
        if not row.get("profile") or not 0 <= now - stamp <= 30 * DAY:
            continue
        sold = "sold" in row
        elapsed = row.get("elapsed")
        outcome = None
        if not row.get("changed"):
            if sold and elapsed is not None and 0 <= elapsed <= stamp:
                outcome = elapsed <= DAY
            elif not sold and stamp + DAY <= row["seen"] <= now:
                outcome = False
        if sold or outcome is not None:
            age = elapsed if sold else row["seen"] - stamp
            horizons = {}
            if not row.get("changed") and age is not None and age >= 0:
                for hours in (24, 48, 72):
                    if sold or age >= hours * 3600:
                        horizons[str(hours)] = sold and age <= hours * 3600
            result.append(dict(league=row["league"], profile=row["profile"], sold=sold,
                               outcome=outcome, horizons=horizons, amount=row["amount"], currency=row["currency"]))
    return result


def _matches(profile, identity, wanted):
    if any(profile.get(k) != v for k, v in identity.items()):
        return False
    if identity["unique"]:
        return True
    if len(wanted) < 2 and not any(k in wanted for k in _DPS.values()):
        return False
    rolls = profile["rolls"]
    return all(k in rolls and .8 <= rolls[k] / value <= 1.25 for k, value in wanted.items())


def _adjust(market, signals, amounts, outcomes, rates):
    center = signals["tiers"]["market"]["price"]
    nearby = [won for price, won in outcomes if abs(price / center - 1) <= .15]
    factor = 1.
    if len(amounts) >= MIN_SAMPLE:
        weight = min(.6, len(amounts) / (len(amounts) + 4))
        factor += weight * (median(amounts) / center - 1)
    if len(nearby) >= MIN_SAMPLE and 3 * sum(nearby) <= len(nearby):
        factor = min(.9, factor)
    factor = min(1.2, max(.8, factor))
    if factor == 1:
        return market
    # Round each actual quote in the sample currency. The closest option can
    # overshoot the cap, so consider the next whole currency before giving up.
    plans = {}
    last = 0
    for key in ("quick", "market", "patient"):
        if key not in signals["tiers"]:
            continue
        price = signals["tiers"][key]["price"]
        options = _listing_options(price * factor, signals["unit"], rates)
        options.append((price, market["plans"][key]))
        for amount, quote in options:
            ratio = amount / price
            if (round(amount, 2) <= last or not .79999 <= ratio <= 1.20001
                    or (ratio - 1) * (factor - 1) < -1e-8):
                continue
            if key == "market" and round(amount, 2) == price:
                return market
            plans[key] = quote
            last = round(amount, 2)
            break
        else:
            return market
    quick = plans.get("quick")
    return {**market, "plans": plans,
            "quick_sale": {k: quick[k] for k in ("amount", "currency")} if quick else None}


def calibrate(market, signals, records, basis):
    raw, rates, item, parsed, spec = basis
    rarity = spec["rarity"]
    base = spec.get("base_type") or ((item or {}).get("base_name") or (item or {}).get("name") if rarity == "magic" else parsed.get("base_type"))
    if not base or not market.get("league") or not market.get("targets") or market.get("reference_count"):
        return market, signals, [], 0
    identity = dict(base=base.strip().casefold(), rarity=rarity, corrupted=bool(spec.get("corrupted")),
                    unique=(spec.get("item_name") or "").strip().casefold())
    wanted = {k: v for k, v in signals["profile"].items() if not k.startswith("min_")}
    for key in _DEFENCES.values():
        if spec.get("min_" + key.removesuffix("_rating")):
            wanted[key] = parsed["defences"][key]
    amounts, outcomes, receipts, matched = [], [], [], []
    for row in records:
        # Never apply today's exchange rate to a historical receipt.
        if row["league"] != market["league"] or not _matches(row["profile"], identity, wanted):
            continue
        matched.append(row)
        if row["outcome"] is not None:
            receipts.append((row["currency"], row["amount"], row["outcome"]))
        if row["currency"] != signals["unit"]:
            continue
        if row["sold"]:
            amounts.append(row["amount"])
        if row["outcome"] is not None:
            outcomes.append((row["amount"], row["outcome"]))
    adjusted = _adjust(market, signals, amounts, outcomes, rates)
    if adjusted is not market:
        updated = evidence(raw, adjusted, rates, item, parsed, spec)
        if updated:
            market, signals = adjusted, updated
    horizons = {}
    for key, price in (market.get("plans") or {}).items():
        nearby = [r for r in matched if r["currency"] == price["currency"]
                  and abs(r["amount"]/price["amount"] - 1) <= .15]
        for h in ("24", "48", "72"):
            trials = [r["horizons"][h] for r in nearby if h in r.get("horizons", {})]
            if trials:
                horizons.setdefault(key, {})[h] = dict(wins=sum(trials), n=len(trials),
                    probability=round(100*(sum(trials)+1)/(len(trials)+2)) if len(trials)>=5 else None)
    if horizons:
        signals = {**signals, "horizons":horizons, "imported":sum(bool(r.get("imported")) for r in matched)}
    return market, signals, receipts, len(amounts)


def merchant_notice(before, result, count, ru):
    outlook = result["outlook"]
    tier = outlook["tiers"][outlook["pick"] or "market"]
    details = []
    if count:
        details.append(f"похожих продаж — {count}" if ru else f"similar sales: {count}")
    if before is not result["market"]:
        def quote(p):
            return f"{p['amount']} {p['currency']}"
        old = quote(before["plans"]["market"])
        new = quote(result["market"]["plans"]["market"])
        details.append(f"{old} → {new}")
    if tier.get("merchant"):
        fraction = f"{tier['wins']}/{tier['trials']}"
        details.append(f"за 24 ч при близкой цене — {fraction}" if ru else f"within 24h near this price: {fraction}")
    if details:
        label = "Торговец" if ru else "Merchant"
        result["explanation"] = (label + " · " + " · ".join(details) + ". " + (result.get("explanation") or "")).strip()
