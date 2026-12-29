"""Canonical item facts for clipboard copies, trade listings and merchant receipts."""
from __future__ import annotations

from functools import lru_cache
import re

from app.item_parser import GRANT, mod_groups, resistance_totals
from app.item_ratings import _fits
from app.tools.trade import translate_game_mod, translate_game_name
from app.tools.trade_price import _DPS, _TRADE_TAG, _offer_rolls


DEFENCES = {"armour": "ar", "energy_shield": "es", "evasion_rating": "ev", "runic_ward": "ward",
            "block_chance": "block", "spirit": "spirit"}
_PROPERTIES = {**DEFENCES, "attacks_per_second": "aps", **{k: v.lower() for k, v in _DPS.items()}}
_LOCAL = re.compile(r"^\+?\d+%? (?:to|increased) (?:(?:maximum )?(?:Armour|Evasion(?: Rating)?|"
                    r"Energy Shield|Runic Ward|Block Chance|Chance to Block)(?:,? and |, |$))+$", re.I)
_SLOTS = re.compile(r"Has \d+ Charm Slots?", re.I)
_CURSE = "You can apply 1 additional Curses"
_INNATE = {"Immune to Curses", "You can apply an additional curse", _CURSE}


@lru_cache(maxsize=2048)
def market_text(text, mod=False):
    """Translate only known game names and properties, entirely offline."""
    if mod and text:
        text = _TRADE_TAG.sub(r"\1", text)
    if not text or text.isascii():
        return text
    if any("А" <= c <= "я" or c in "Ёё" for c in text):
        from app.item_text_table import load_table
        table = load_table("russian")
        if table:
            if not mod:
                return table.base_types.get(text.lower()) or table.words.get(text.lower()) or text
            if ":" in text:
                label, value = text.split(":", 1)
                english = table.labels.get(label.strip().lower())
                if english in ("Grants Skill", "Grants Skill if in off hand"):
                    skill = table._property_value(english, value.strip())
                    return f"{english}: {skill}" if skill else text
            return table.mod_line(text) or text
    return (translate_game_mod(text) if mod else translate_game_name(text, "item")) or text


def item_identity(base, rarity, corrupted=False, name=""):
    def key(value):
        return market_text(" ".join((value or "").split())).casefold()

    rarity = (rarity or "").strip().lower()
    return dict(base=key(base), rarity=rarity, corrupted=bool(corrupted),
                unique=key(name) if rarity == "unique" else "")


def local_defence(line, totals):
    """Local modifiers already included in a displayed defence are not extra stats."""
    if not _LOCAL.fullmatch(line):
        return False
    lower = line.lower()
    return any(totals.get(key) and word in lower for key, word in (
        ("armour", "armour"), ("energy_shield", "energy shield"), ("evasion_rating", "evasion"),
        ("runic_ward", "runic ward"), ("block_chance", "block")))


def measures(parsed):
    """Use final displayed properties as-is. Item level is metadata, never a roll."""
    values = {**(parsed.get("defences") or {}), **(parsed.get("dps") or {})}
    values.setdefault("attacks_per_second", (parsed.get("properties") or {}).get("attacks_per_second"))
    res = parsed.get("resistances") or {}
    values["elemental_res"] = res.get("total_elemental_res", sum(res.get(k, 0) for k in ("fire", "cold", "lightning")))
    values["chaos_res"] = res.get("chaos")
    values["sockets"] = parsed.get("sockets")
    return {k: v for k, v in values.items() if type(v) in (float, int) and 0 < v < 1e9}


def offer_measures(item):
    extended = item.get("extended")
    values = {k: extended.get(v) for k, v in _PROPERTIES.items()} if isinstance(extended, dict) else {}
    if not values.get("attacks_per_second") and isinstance(item.get("properties"), list):
        for prop in item["properties"]:
            if isinstance(prop, dict) and prop.get("name") in ("Attacks per Second", "Атак в секунду"):
                try:
                    values["attacks_per_second"] = float(prop["values"][0][0])
                except (TypeError, KeyError, IndexError, ValueError):
                    pass
                break
    lines = []
    for field in ("explicitMods", "implicitMods", "fracturedMods", "craftedMods", "desecratedMods",
                  "runeMods", "enchantMods"):
        entries = item.get(field)
        for line in entries if isinstance(entries, list) else []:
            if isinstance(line, dict):
                line = line.get("description")
            if isinstance(line, str):
                lines.append(market_text(line, True))
    sockets = item.get("sockets")
    return measures(dict(defences=values, sockets=len(sockets) if isinstance(sockets, list) else None,
                         resistances=resistance_totals(lines)))


def overlay_groups(item, parsed):
    """Keep labelled sources. Only infer unlabelled implicits actually present in the copy."""
    template = item.get("base_implicit")
    templates = template.splitlines() if isinstance(template, str) else []
    groups = {"explicit": [], "implicit": [], "rune": [], "skill": []}
    # Older parses may have only "mods". New parses already have English groups,
    # even when "mods" is retained in the original language for display.
    raw = parsed.get("mods") or []
    typed = any(k in parsed for k in ("explicits", "implicits", "rune_mods", "granted_skills"))
    fallback = mod_groups(raw) if raw and not typed else {}
    implicit = parsed.get("implicits") or fallback.get("implicit") or []
    for line in implicit:
        groups["skill" if GRANT.match(line) else "implicit"].append(line)
    groups["rune"] = list(parsed.get("rune_mods") or fallback.get("rune") or [])
    for action in parsed.get("granted_skills") or fallback.get("skill") or []:
        if not GRANT.match(action):
            if re.search("[А-Яа-яЁё]", action):
                action = market_text("Дарует умение: " + action, True)
            else:
                action = "Grants Skill: " + action
        if action not in groups["skill"]:
            groups["skill"].append(action)
    lines = parsed.get("explicits") or fallback.get("explicit") or ([] if typed else item.get("explicits") or [])
    for line in lines:
        if GRANT.match(line):
            if line not in groups["skill"]:
                groups["skill"].append(line)
        elif line in _INNATE or _SLOTS.fullmatch(line) or (not implicit and any(_fits(line, t) for t in templates)):
            if not raw or any(line == market_text(s, True) for s in raw):
                groups["implicit"].append(line)
        else:
            groups["explicit"].append(line)
    return groups


def normalized_profile(identity, groups, totals, level=None, runes=None):
    """Sorted groups preserve identical rolls from different sources and repeated runes."""
    groups = {k: sorted(lines) for k, lines in groups.items()}
    lines = [line for line in groups["explicit"] if not local_defence(line, totals)]
    rolls = _offer_rolls({"explicitMods": lines, "implicitMods": groups["implicit"]})
    for key, value in totals.items():
        if key in _PROPERTIES or key in ("elemental_res", "chaos_res", "sockets"):
            rolls[_DPS.get(key, key)] = value
    for line in groups["implicit"]:
        if line in _INNATE:
            key = line if line == "Immune to Curses" else _CURSE
            rolls[key + " (implicit)"] = 1
    profile = {**identity, "rolls": rolls, "groups": groups}
    if level:
        profile["level"] = level
    if runes is not None:
        profile["runes"] = runes
    return profile


def overlay_profile(item, parsed):
    item, parsed = item or {}, parsed or {}
    rarity = (parsed.get("rarity") or item.get("rarity") or "").lower()
    base = item.get("base_name") or (item.get("name") if rarity == "magic" else None) or parsed.get("base_type")
    identity = item_identity(base, rarity, (parsed.get("properties") or {}).get("corrupted"), parsed.get("name"))
    groups = overlay_groups(item, parsed)
    totals = measures(parsed)
    if not parsed.get("resistances"):
        lines = groups["explicit"] + groups["implicit"] + groups["rune"]
        totals.update(measures({"resistances": resistance_totals(lines)}))
    return normalized_profile(identity, groups, totals, parsed.get("item_level"), len(groups["rune"]))
