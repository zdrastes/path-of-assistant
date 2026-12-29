"""Equipment totals shared by the search, local comparisons and upgrade previews."""
from __future__ import annotations

import math
import re
from app.item_parser import add_mod_resistances, UNCOUNTED_MOD_PREFIXES
from app.item_ratings import _fits

DEFENCES = {"armour":"ar", "energy_shield":"es", "evasion_rating":"ev", "runic_ward":"ward",
            "block_chance":"block", "spirit":"spirit"}
MINIMUM = {k: "min_" + {"block_chance":"block", "evasion_rating":"evasion"}.get(k, k) for k in DEFENCES}
MINIMUM.update(physical_dps="min_pdps", elemental_dps="min_edps", total_dps="min_dps")
ELEMENTS = "total Elemental Resistance"
CHAOS = "total to Chaos Resistance"
_RES = re.compile(r"^[+-]?\d+% to (?:(?:Fire|Cold|Lightning|Chaos)(?: and (?:Fire|Cold|Lightning|Chaos))?"
                  r"|all Elemental) Resistances?$", re.I)
_DEF = re.compile(r"^[+]?\d+%? (?:to|increased) (?:(?:maximum )?(?:Armour|Evasion(?: Rating)?|Energy Shield|Runic Ward)"
                  r"(?:,? and |, |$))+$", re.I)


_GRANT = re.compile(r"^Grants Skill(?: if in off hand)?:\s*", re.I)
_LEVELLED = re.compile(r"^Grants Skill: Level \d+ .+", re.I)


def implicits(item, parsed):
    """Match actual rolls in the copy, never advertise a default implicit absent from the item."""
    found = list(parsed.get("implicits") or [])
    template = item.get("base_implicit")
    templates = template.splitlines() if isinstance(template, str) else []
    for line in parsed.get("mods") or []:
        if line == "Immune to Curses" or any(_fits(line, t) for t in templates):
            found.append(line)
    # PoB includes native actions in base.implicit. Trade has no implicit for
    # these actions. Only a separate, levelled skill has a trade stat.
    return [s for s in dict.fromkeys(found) if not _GRANT.match(s) or _LEVELLED.fullmatch(s)][:6]


def measures(parsed):
    values = {**(parsed.get("defences") or {}), **(parsed.get("dps") or {})}
    res = parsed.get("resistances") or {}
    values["elemental_res"] = res.get("total_elemental_res", sum(res.get(k, 0) for k in ("fire","cold","lightning")))
    values["chaos_res"] = res.get("chaos")
    values["sockets"] = parsed.get("sockets")
    return {k:v for k,v in values.items() if isinstance(v,(int,float)) and 0 < v < 1e9}


def offer_measures(item):
    extended = item.get("extended") or {}
    out = {k:extended.get(v) for k,v in DEFENCES.items()} if isinstance(extended, dict) else {}
    if isinstance(item.get("sockets"), list):
        out["sockets"] = len(item["sockets"])
    totals = dict.fromkeys(("fire","cold","lightning","chaos"), 0)
    for field in ("explicitMods","implicitMods","fracturedMods","runeMods","enchantMods"):
        lines = item.get(field)
        for line in lines if isinstance(lines, list) else []:
            if isinstance(line, dict):
                line = line.get("description")
            if isinstance(line, str) and not line.startswith(UNCOUNTED_MOD_PREFIXES):
                add_mod_resistances(re.sub(r"\[(?:[^\[\]|]*\|)?([^\[\]|]+)\]", r"\1", line), totals)
    out.update(elemental_res=sum(totals[k] for k in ("fire","cold","lightning")), chaos_res=totals["chaos"])
    return {k:v for k,v in out.items() if type(v) in (float,int) and 0 < v < 1e9}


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
        if _RES.fullmatch(line) or (totals and _DEF.fullmatch(line)) or line.startswith("Has ") and "Charm Slot" in line:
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
             and not (totals and _DEF.fullmatch(s))]
    if totals or res or "stats" in result:
        result["stats"] = list(dict.fromkeys(res + stats))[:max(2, 5-len(totals)-len(required))]
    return result
