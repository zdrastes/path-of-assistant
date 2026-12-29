"""Show what the market query measured, and optional upgrades without spending a trade request."""
from contextlib import closing
from functools import lru_cache
import json
import sqlite3
from statistics import median

from app import poe2brain
from app.item_equipment import ELEMENTS, CHAOS, MINIMUM, implicits, measures
from app.tools.trade_price import _DPS, _memory_trade_data

_ARMOUR = {"Body Armours", "Helmets", "Boots", "Gloves", "Shields", "Tower Shields", "Targes",
           "Crest Shields", "Bucklers"}
_RUNES = ("Greater Desert Rune", "Greater Storm Rune", "Greater Glacial Rune", "Greater Iron Rune")
_BASE = {"armour": "armour", "energy_shield": "energy_shield", "evasion": "evasion_rating", "ward": "runic_ward"}


def slot(item, parsed):
    props = parsed.get("properties") or {}
    if (not item or not item.get("ok") or item.get("craft_locked")
            or any(props.get(k) for k in ("corrupted", "mirrored", "unidentified"))):
        return None
    if parsed.get("item_class") in _ARMOUR:
        return "Armour"
    if parsed.get("item_class") in ("Wands", "Staves"):
        return "Wand or Staff"
    if item.get("weapon") and parsed.get("dps"):
        return "Martial Weapon"
    return None


@lru_cache(maxsize=256)
def _forge(base):
    if not base:
        return
    try:
        with closing(poe2brain._open()) as db:
            rows = db.execute(
                "SELECT a.properties_json,b.name,b.properties_json FROM base_items a JOIN base_items b "
                "ON b.id=a.id||'Verisium' WHERE a.name=? AND a.is_live_poe2=1 AND b.is_live_poe2=1 "
                "AND b.name='Runeforged '||a.name LIMIT 2", (base,)).fetchall()
        if len(rows) == 1:
            before, name, after = rows[0]
            a, b = json.loads(before), json.loads(after)
            changes = {label: [a.get(k, 0), b.get(k, 0)] for k, label in _BASE.items()
                       if a.get(k, 0) != b.get(k, 0)}
            if changes:
                return dict(base=name, changes=changes)
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError):
        return None


@lru_cache(maxsize=3)
def _runes(kind):
    try:
        with closing(poe2brain._open()) as db:
            rows = db.execute("SELECT name,slot_effects_json,required_level FROM augments "
                              "WHERE augment_type='Rune' AND is_live_poe2=1 AND name IN (?,?,?,?)", _RUNES)
            return [(name, json.loads(data)[kind][0], level) for name, data, level in rows
                    if (kind == "Armour") != (name == "Greater Iron Rune")]
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError):
        return []


def _link(spec, league):
    from app.tools.trade import build_trade_query
    data = _memory_trade_data()
    if data and league:
        link = build_trade_query({**spec, "league": league}, data)
        if (link.get("league") == league and not link.get("unresolved")
                and all(s.get("exact") is not False for s in link.get("resolved_stats", []))):
            return link.get("url")


def _amount(row, rates):
    unit = row.get("currency")
    rate = 1 if unit == "exalted" else rates.get(unit)
    if rate and row.get("amount", 0) > 0:
        return row["amount"] * rate


def _upgrade(kind, quotes, rates, rows, current, parsed, spec, league):
    options = []
    for name, effect, level in _runes(kind):
        unit, price = quotes.get(name.lower().replace(" ", "-"), (None, 0))
        cost = _amount(dict(currency=unit, amount=price), rates)
        options.append(dict(name=name, effect=effect, level=level, cost=cost))
    if not options:
        return
    rune = min(options, key=lambda x: x["cost"] or float("inf"))
    if current and rune["cost"]:
        rune["break_even"] = current + rune["cost"]
    if kind == "Armour" and rune["effect"] in {f"+18% to {x} Resistance" for x in ("Cold", "Fire", "Lightning")}:
        target = (parsed.get("resistances") or {}).get("total_elemental_res", 0) + 18
        if target <= 0 or not spec or spec.get("rarity") == "normal":
            return rune
        stats = [s for s in spec.get("stats", []) if not str(s).endswith(ELEMENTS)]
        rune["url"] = _link({**spec, "stats": [*stats, f"+{target}% {ELEMENTS}"]}, league)
        rune["target"] = target
        # A subset of the original results, not a paired experiment or evidence of sales.
        prices = [amount for row, amount in rows if (row.get("equipment") or {}).get("elemental_res", 0) >= target]
        if len(prices) >= 3 and rune.get("break_even"):
            rune.update(count=len(prices), median=median(prices), margin=median(prices)-rune["break_even"])
    return rune


def preview(item, parsed, sale, quotes):
    item = item or {}
    own = measures(parsed)
    implicit = implicits(item, parsed)
    if not own and not implicit:
        return
    raw, rates, _, _, spec = sale.get("_basis") or ({}, {}, None, None, {})
    market = sale.get("market") or {}
    league = raw.get("league")
    sample = raw.get("observations") or []
    minimum = {k: spec[v] for k, v in {**MINIMUM, "sockets":"min_total_augment_sockets"}.items() if v in spec}
    for key, label in (("elemental_res", ELEMENTS), ("chaos_res", CHAOS)):
        for s in spec.get("stats") or []:
            if isinstance(s, str) and s.endswith(label) and s.split("%")[0].lstrip("+").isdigit():
                minimum[key] = int(s.split("%")[0])
    medians = {}
    for key in own:
        values = [(row.get("equipment") or {}).get(key) or (row.get("rolls") or {}).get(_DPS.get(key))
                  for row in sample]
        known = [v for v in values if isinstance(v, (float, int))]
        if len(known) >= max(3, len(values) * .75):
            medians[key] = median(known)
    out = dict(own=own, minimum=minimum, medians=medians, implicit=implicit, empty=parsed.get("empty_sockets"))
    rows = sorted(((row, p) for row in sample if (p := _amount(row, rates))), key=lambda x: x[1])
    if spec.get("category") and not spec.get("base_type") and item.get("base_name"):
        for row, amount in rows:
            if row.get("base") and row["base"] != item["base_name"]:
                out["alternative"] = dict(base=row["base"], price=amount)
                break
    kind = slot(item, parsed)
    if not kind:
        return out
    if str(parsed.get("rarity")).lower() in ("normal", "magic", "rare") and item.get("rarity") != "UNIQUE":
        forge = _forge(item.get("base_name"))
        if forge:
            keep = {k:v for k,v in spec.items() if k in ("stats", "rarity", "min_total_augment_sockets", "corrupted")}
            out["forge"] = {**forge, "url": _link({**keep, "base_type": forge["base"]}, league)}
    if out["empty"]:
        reliable = (not market.get("error") and not market.get("similar") and "saved_age" not in market
                    and not market.get("reference_count") and not market.get("reliability", {}).get("partial"))
        current = _amount((market.get("plans") or {}).get("market") or {}, rates) if reliable else None
        out["rune"] = _upgrade(kind, quotes, rates, rows, current, parsed, spec, league)
    return out
