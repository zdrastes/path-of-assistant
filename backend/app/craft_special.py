"""Item-specific finishing and removal scenarios. Never infer Vaal odds from PoB spawn flags."""
from app.craft_simulator import _labels
from app.item_ratings import _fits, match_mods
from app.item_text_table import load_reverse_table

# Same order as PoB2 Classes/Item.lua (one-based catalyst ID).
_CATALYSTS = (
    ("flesh", "life"), ("neural", "mana"), ("carapace", "defences armour evasion energy_shield"),
    ("uul-netols", "physical"), ("xophs", "fire"), ("tuls", "cold"), ("eshs", "lightning"),
    ("chayulas", "chaos"), ("reaver", "attack"), ("sibilant", "caster"), ("skittering", "speed"),
    ("adaptive", "attribute"), ("necrotic", "minion"),
)


def jewellery(item):
    return item.get("type") in {"Ring", "Amulet", "Jewel"} or bool((item.get("special") or {}).get("can_catalyse"))


def eligible(item, parsed):
    props = parsed.get("properties") or {}
    return (item.get("ok") and item.get("base_name") and item.get("special")
            and item.get("rarity") in {"NORMAL", "MAGIC", "RARE", "UNIQUE"}
            and parsed.get("item_level") and not item.get("craft_locked")
            and not item.get("custom_limits") and not any(props.get(k) for k in ("corrupted", "mirrored", "unidentified"))
            and item.get("type") not in {"Relic", "Flask", "Charm"})


def _template(active, mods):
    matches = [m for m in mods if m.get("type") == active["type"] and m.get("affix") == active.get("affix")
               and len(m["lines"]) == len(active["lines"])
               and all(_fits(line, t) for line, t in zip(active["lines"], m["lines"]))]
    return matches[0] if len(matches) == 1 else None


def _label(lines, table):
    return " / ".join(table.localize_stat(s) if table else s for s in lines)


def _catalysts(item, active, table, rates):
    special = item["special"]
    quality = special.get("quality") or 0
    cap = {"Refined Breach Ring": 45, "Breach Ring": 40}.get(item["base_name"], 20)
    prefix = "refined-" if item["type"] == "Jewel" else ""
    rows = []
    for index, (slug, keys) in enumerate(_CATALYSTS, 1):
        affected = []
        for mod, template in active:
            if not template or template.get("unscalable") or not set(keys.split()).intersection(template.get("tags") or []):
                continue
            affected.append(_label(mod["lines"], table))
        if not affected and active and all(t for _, t in active):
            continue
        unit = prefix + slug + "-catalyst"
        # No assumption about switching quality. A different type may erase the investment.
        change = bool(quality and special.get("catalyst") != index)
        count = None if change else max(0, cap - quality)
        rows.append(dict(unit=unit, count=count, cap=cap, change=change, affected=affected,
                         each=rates.get(unit), cost=rates[unit] * count if count and rates.get(unit) else None))
    return rows


def _essences(special, active, table, rates):
    rows = []
    taken = {t["group"] for _, t in active}
    for mod in sorted(special.get("essences") or [], key=lambda m: m["name"]):
        if not mod.get("group") or mod["group"] in taken:
            continue
        side = mod["type"]
        slug = mod["name"].lower().replace(" ", "-")
        # A full target side needs a removal on that side. Do not mix in
        # incompatible opposite-side outcomes or assume how the game resolves them.
        full = sum(m["type"] == side for m, _ in active) == 3
        paths = []
        for scope, direction in ((None, ""), ("Prefix", "sinistral"), ("Suffix", "dextral")):
            if full and scope != side:
                continue
            risks = [i for i, (m, _) in enumerate(active) if not scope or scope == m["type"]]
            if not risks:
                continue
            omen = f"omen-of-{direction}-crystallisation" if scope else None
            cost = rates.get(slug)
            if omen:
                cost = cost + rates[omen] if cost and rates.get(omen) else None
            paths.append(dict(scope=scope, risks=risks, cost=cost))
        if paths:
            rows.append(dict(name=mod["name"], side=side, target=_labels(mod, table), paths=paths))
    return rows


def compare(item, parsed, sale, quotes, ru):
    if not eligible(item, parsed):
        return None
    raw, fx, *_ = sale.get("_basis") or ({}, {})
    league, extra = quotes
    rates = {**(extra if league and league == raw.get("league", league) else {}), **fx, "exalted": 1}
    special = item["special"]
    table = load_reverse_table("ru") if ru else None
    mods = item.get("mods") or []
    active = []
    if item["rarity"] in {"RARE", "MAGIC"} and mods:
        matched = match_mods(item.get("explicits") or [], mods, parsed["item_level"])
        active = [(m, _template(m, mods)) for m in matched]
    result = dict(mods=[_label(m["lines"], table) for m, _ in active])
    if jewellery(item):
        result["catalysts"] = _catalysts(item, active, table, rates)
    plain = (item["rarity"] == "RARE" and item["type"] != "Jewel"
             and not parsed.get("special_affixes") and not parsed.get("rune_mods")
             and 1 <= len(active) <= 6 and all(t and t.get("group") for _, t in active)
             and all(sum(m["type"] == s for m, _ in active) <= 3 for s in ("Prefix", "Suffix")))
    if plain:
        if len(active) >= 4:
            result["fracture"] = dict(chance=1 / len(active), cost=rates.get("fracturing-orb"))
        result["essences"] = _essences(special, active, table, rates)
    candidates = {_labels(m, table) for m in special.get("corruption") or []
                  if 0 < (m.get("level") or 0) <= parsed["item_level"] and m.get("lines")}
    if candidates:
        result["vaal"] = dict(targets=sorted(candidates), cost=rates.get("vaal"))
    plan = ((sale.get("market") or {}).get("plans") or {}).get("market")
    if plan and not sale["market"].get("reference_count") and rates.get(plan["currency"]):
        result["base"] = plan["amount"] * rates[plan["currency"]]
    return result if any(result.get(key) for key in ("fracture", "essences", "catalysts", "vaal")) else None
