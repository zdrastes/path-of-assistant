"""Small, anonymous signatures for comparison across base types."""
import re

from app.item_profile import market_text, overlay_groups
from app.item_parser import GRANT


def _traits(implicit, skills):
    tags = set()
    for line in implicit:
        if isinstance(line, dict):
            line = line.get("description")
        if not isinstance(line, str):
            continue
        name = market_text(line, True).casefold()
        if name == "immune to curses":
            tags.add("curse_immunity")
        if name in ("you can apply an additional curse", "you can apply 1 additional curses"):
            tags.add("extra_curse")
        if GRANT.match(line):
            skills.append(line)
    for value in skills:
        if isinstance(value, dict):
            value = value.get("description") or value.get("name")
        if isinstance(value, str) and value.strip():
            line = GRANT.sub("", market_text(value, True))
            line = re.sub(r"^level \d+ ", "", line, flags=re.I)
            tags.add("skill:" + line.casefold().strip()[:120])
    return sorted(tags)


def signature(item, parsed):
    groups = overlay_groups(item or {}, parsed)
    return _traits(groups["implicit"], groups["skill"])


def receipt_matches(tags, profile):
    groups = profile.get("groups")
    if not groups:
        # Older receipts did not record innate skills or immunities.
        return not tags and not any("(implicit)" in key and "curse" in key.casefold()
                                    for key in profile.get("rolls", {}))
    return tags == _traits(groups.get("implicit", []), list(groups.get("skill", [])))


def listing(item):
    def lines(key):
        value = item.get(key)
        return list(value[:20]) if isinstance(value, list) else []
    tags = _traits(lines("implicitMods"), lines("grantedSkills"))
    return tags if tags or "grantedSkills" in item or "implicitMods" in item else None


def compatible(tags, other, same_base, required):
    # Missing metadata on pre-upgrade rows is not evidence that a different
    # weapon grants the right skill. Exact trade filters can vouch for a trait.
    if other is None:
        if "Immune to Curses (implicit)" in required and "curse_immunity" not in tags:
            return False
        if any("additional Curses (implicit)" in line for line in required) and "extra_curse" not in tags:
            return False
        return all((t.startswith("skill:") and same_base)
                   or (t == "curse_immunity" and "Immune to Curses (implicit)" in required)
                   or (t == "extra_curse" and "You can apply 1 additional Curses (implicit)" in required)
                   for t in tags)
    if tags and not other and same_base and all(t.startswith("skill:") for t in tags):
        return True
    return set(tags) == set(other)


def close_enough(own, other, *, allow_missing=False):
    for k in ("armour", "energy_shield", "evasion_rating", "runic_ward",
              "pDPS", "eDPS", "DPS", "attacks_per_second"):
        if k not in own:
            continue
        if not other.get(k):
            if allow_missing:
                continue
            return False
        ratio = other[k] / own[k]
        if not (.85 <= ratio <= 1.18 if k == "attacks_per_second" else .75 <= ratio <= 1.4):
            return False
    return True
