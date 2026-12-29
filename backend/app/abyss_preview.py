"""Read-only risk preview. Conditional weights are not measured reveal probabilities."""
from contextlib import closing
from functools import lru_cache
import json
import re
import sqlite3

from app import poe2brain
from app.craft_special import _label, _template
from app.item_ratings import match_mods
from app.item_text_table import load_reverse_table


def mark(raw, parsed):
    pending = False
    for line in raw.splitlines():
        if line.startswith("{"):
            pending = "desecrated" in line.lower()
        elif pending or line.lower().endswith(" (desecrated)"):
            parsed.setdefault("abyss_lines", []).append(re.sub(r" \(desecrated\)$", "", line.strip(), flags=re.I))
            pending = False
    if parsed.get("abyss_lines"):
        parsed["special_affixes"] = True


@lru_cache(maxsize=96)
def _tiers(base):
    group = poe2brain.bases().get(base)
    if not group:
        return []
    slug, tags = group
    result = []
    try:
        with closing(poe2brain._open()) as db:
            rows = db.execute(
                "SELECT source_pool, family_id, affix_side, required_level, weight, weight_confidence,"
                " stat_text, spawn_weights_json FROM mod_tiers WHERE base_group_slug=? "
                "AND source_pool IN ('desecrated','normal') AND is_alloy=0", (slug,))
            for pool, family, side, level, weight, confidence, text, spawn in rows:
                if pool == "normal":
                    rule = next((r for r in json.loads(spawn or "[]") if r["tag"] in tags), None)
                    if rule and rule["weight"] <= 0:
                        continue
                if text and side in ("prefix","suffix"):
                    result.append((family, side, level, weight if confidence != "equal_unmeasured" else 0,
                                   text, pool == "desecrated"))
    except (sqlite3.Error, KeyError, TypeError, ValueError, OSError):
        return []
    return result


def bone(item):
    if item.get("type") in ("Ring","Amulet","Belt"):
        return "collarbone"
    if item.get("weapon") or item.get("type") in ("Quiver","Wand","Staff","Sceptre"):
        return "jawbone"
    if item.get("type") in ("Body Armour","Gloves","Boots","Helmet","Shield","Focus","Buckler","Targe"):
        return "rib"


def preview(item, parsed, sale, quotes, ru):
    props = parsed.get("properties") or {}
    if (item.get("rarity") != "RARE" or not item.get("ok") or item.get("custom_limits") or item.get("craft_locked")
            or any(props.get(k) for k in ("unidentified","corrupted","mirrored")) or not bone(item)):
        return
    level = parsed.get("item_level")
    if not level:
        return
    table = load_reverse_table("ru") if ru else None
    existing = parsed.get("abyss_lines") or []
    lines = [s for s in item.get("explicits") or [] if s.removesuffix(" (desecrated)") not in existing]
    templates = item.get("mods") or []
    mods = match_mods(lines, templates, level)
    kept = set()
    active = []
    for m in mods:
        template = _template(m, templates)
        if template:
            kept.add(template.get("group"))
        active.append(dict(label=_label(m["lines"], table), side=m.get("type"), tier=m.get("tier")))
    result = dict(mods=active, reset=[_label([s],table) for s in existing], routes=[], goals=[])
    if (parsed.get("special_affixes") and not existing or len(existing)>1 or not active
            or any(not m["side"] for m in active) or len(active)>6 or parsed.get("other_special")
            or any("Mark of the Abyssal Lord" in s for s in lines)):
        return dict(result, uncertain=True)
    full = len(active) == 6
    result["full"] = full
    if full and existing:
        return dict(result, uncertain=True)
    available = {side for side in ("prefix","suffix") if full or
                 sum(m["side"].lower() == side for m in active) < 3}
    pool = [(side, ilvl, w, text, special) for family,side,ilvl,w,text,special in _tiers(item.get("base_name"))
            if family not in kept and side in available and ilvl <= level]
    market = sale.get("market") or {}
    league, extras = quotes
    raw, fx, *_ = sale.get("_basis") or ({}, {})
    rates = {**(extras if league and league == (raw.get("league") or market.get("league")) else {}), **fx, "exalted":1}
    plan = (market.get("plans") or {}).get("market")
    if plan and rates.get(plan["currency"]) and not market.get("reference_count") and not market.get("similar"):
        result["base"] = plan["amount"] * rates[plan["currency"]]
    result["goals"] = [dict(side=s, level=l, weight=w, label=_label([text], table))
                       for s,l,w,text,special in pool if special]
    for grade, floor in (("gnawed",1),("preserved",1),("ancient",40),("altered",1)):
        if (grade=="gnawed" and level>64 or grade=="altered" and bone(item)!="collarbone" or level<floor):
            continue
        key = grade+"-"+bone(item)
        for echo in (False, True):
            units = (["omen-of-light","annul"] if existing else []) + [key] + (["omen-of-abyssal-echoes"] if echo else [])
            weights = [w for _,l,w,_,_ in pool if l >= floor]
            cost = sum(rates[k] for k in units) if all(rates.get(k) for k in units) else None
            result["routes"].append(dict(name=key, echo=echo, floor=floor, cost=cost,
                weights=sum(weights) if not full and grade!="altered" and all(weights) else 0,
                units=[dict(id=k, price=rates.get(k)) for k in units]))
    return result
