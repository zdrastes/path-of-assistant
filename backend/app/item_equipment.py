"""Equipment totals shared by the search, local comparisons and upgrade previews."""
from __future__ import annotations

import math
import re
from app.item_profile import DEFENCES, local_defence, measures, offer_measures as offer_measures, overlay_groups

MINIMUM = {k: "min_" + {"block_chance":"block", "evasion_rating":"evasion"}.get(k, k) for k in DEFENCES}
MINIMUM.update(physical_dps="min_pdps", elemental_dps="min_edps", total_dps="min_dps")
ELEMENTS = "total Elemental Resistance"
CHAOS = "total to Chaos Resistance"
_RES = re.compile(r"^[+-]?\d+% to (?:(?:Fire|Cold|Lightning|Chaos)(?: and (?:Fire|Cold|Lightning|Chaos))?"
                  r"|all Elemental) Resistances?$", re.I)
_LEVELLED = re.compile(r"^Grants Skill: Level \d+ .+", re.I)


def implicits(item, parsed):
    """Match actual rolls in the copy, never advertise a default implicit absent from the item."""
    groups = overlay_groups(item, parsed)
    # PoB includes native actions in base.implicit. Trade has no implicit for
    # these actions. Only a separate, levelled skill has a trade stat.
    found = [s for s in groups["skill"] if _LEVELLED.fullmatch(s)] + groups["implicit"]
    return list(dict.fromkeys(found))[:6]


def equipment_search(spec, item, parsed):
    """Search the slot by achieved performance, independent of how each total was rolled."""
    from app.item_value import _loosened
    if item.get("type") in ("Jewel","Charm","Flask","Relic") or not parsed.get("item_class"):
        return spec
    own = measures(parsed)
    rarity = str(parsed.get("rarity") or item.get("rarity") or "").lower()
    slots = {"min_total_augment_sockets":own["sockets"]} if own.get("sockets") else {}
    if rarity in ("unique","normal"):
        return {**spec, **slots} if spec else None
    totals = {MINIMUM[k]:max(1, math.floor(own[k]*.9)) for k in DEFENCES if k in own}
    required = []
    for line in implicits(item, parsed):
        if _RES.fullmatch(line) or local_defence(line, own) or line.startswith("Has ") and "Charm Slot" in line:
            continue
        # The trade catalogue represents the singular implicit with a numeric threshold.
        if line.casefold() == "you can apply an additional curse":
            line = "You can apply 1 additional Curses"
        if _LEVELLED.fullmatch(line):
            required.append(line + " (skill)")
        else:
            required.append(_loosened(line) + " (implicit)")
    res = [f"+{max(1, math.floor(own[k]*.9))}% {label}" for k,label in
           (("elemental_res", ELEMENTS), ("chaos_res", CHAOS)) if k in own]
    if not spec and len(totals) + len(required) + len(res) < 2:
        return None
    result = {**(spec or {"category":parsed["item_class"], "rarity":"nonunique"}), **totals, **slots}
    if result.get("base_type") and item.get("type") in ("Ring","Amulet","Belt") and (required or res or item.get("belt_slots")):
        result.pop("base_type")
        result["category"] = parsed["item_class"]
    if required:
        result["required_stats"] = [*result.get("required_stats", []), *required]
    stats = [s for s in result.get("stats", []) if not (res and _RES.fullmatch(s))
             and not local_defence(s, own)]
    if totals or res or "stats" in result:
        result["stats"] = list(dict.fromkeys(res + stats))[:max(2, 5-len(totals)-len(required))]
    return result
