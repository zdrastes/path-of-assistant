"""What a skill the build does not have would do in it: PoB2 calculates it in a copy of the build.

Without this the chat had no number for such a skill and told the player it cannot be calculated. The gem goes
into the build's XML, in place of the skill it would replace or as one more, and the usual engine calls
(``skill_details``, ``try_supports``) run on that copy. The stored build is never written.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from app.pob_gems import can_support, load_gems
from app.support_advice import MIN_GAIN, SHORTLIST, _dps, _effects, _families, _is_conditional, _percent, _Skill, usable_supports

DEFAULT_SOCKETS = 2  # a build without any supported skill to go by
MAX_PARTS = 6
BUFF_BUDGET_S = 30.0
_BUFF_STATS = (
    ("EnergyShield", "energy_shield"), ("Armour", "armour"), ("Evasion", "evasion"), ("Life", "life"), ("Mana", "mana"),
    ("BlockChance", "block_chance"), ("LifeRegen", "life_regen"), ("FireResist", "fire_resistance"), ("ColdResist", "cold_resistance"),
    ("LightningResist", "lightning_resistance"), ("ChaosResist", "chaos_resistance"), ("MovementSpeedMod", "movement_speed"),
)
_BUFF_NOTE = (
    "Calculated by PoB2 in the build with the skill added; nothing was changed. `now` is the change with PoB2's Config as it is, "
    "`while_active` the change while what is in `with` holds (charges the skill gives, a planted banner, its stacks): PoB2 does not know how "
    "much of the time that is, so say it is the value while active, never the average. `average_over_a_fight` is worked out from the skill's own delay: where it is given it IS "
    "the gain to tell, as a maximum, and `on_a_single_barrage_shot` is no DPS gain. `with_one_charge` is the same with a single charge, the careful "
    "number for a skill that gives a charge every few seconds or when another skill uses the charges up. `needs` must come from "
    "another source: without it the skill gives nothing. `not_calculated` skills have no calculation in PoB2: 0 there says nothing about their worth, "
    "judge them by their text. `no_change_in_pob` skills change nothing PoB2 counts for this build and main skill; their own hits "
    "(the heralds' explosions) and what needs Rage, Poison or Bleeding the build lacks are not in that 0."
)
_NOTE = (
    "Calculated by PoB2 in a copy of the build, with the build's gear, passives and Config; nothing was changed. `parts` are the "
    "separate hits of the skill, never add them up: PoB2 does not know which of them land. `dps` is PoB2's number, and "
    "`damage_per_use_x_speed` the same without extras PoB2 multiplies in for one skill only (Barrage's repeats, "
    "several hits), so compare skills by both. That is ONE hit per use: `projectiles` is how many the skill fires, and every further one that hits "
    "the same enemy adds as much again. How many do is not known. "
    "What the skill needs in play (another skill's arrows, a combo, a corpse) is in `description` and not in the numbers. "
    "`with_best_supports` holds the measured best supports, best first, whether or not the player owns them, and the skill's numbers with them in."
)


def find_skill(gems: list[dict[str, Any]], name: str) -> tuple[dict[str, Any] | None, list[str]]:
    """The skill gem of that name, or (None, names close to it)."""
    wanted = name.strip().lower()
    skills = [g for g in gems if not any(g.get(k) for k in ("support", "from_item", "from_tree", "hidden", "legacy"))]
    exact = next((g for g in skills if g["name"].lower() == wanted), None)
    if exact or not wanted:
        return exact, []
    near = [g for g in skills if wanted in g["name"].lower()]
    if len(near) == 1:
        return near[0], []
    return None, [g["name"] for g in near][:8]


def _gem_element(gem: dict[str, Any], level: int, quality: int = 0) -> ET.Element:
    return ET.Element(
        "Gem",
        {
            "enabled": "true", "enableGlobal1": "true", "enableGlobal2": "true", "count": "1", "gemId": gem["id"],
            "nameSpec": gem["name"], "level": str(level), "quality": str(quality),
        },
    )


def build_with_skill(
    build_xml: str,
    gem: dict[str, Any],
    level: int,
    supports: list[dict[str, Any]] | None = None,
    part: int = 1,
    replace_index: int | None = None,
    like_index: int | None = None,
) -> str:
    """``build_xml`` with ``gem`` as a skill: in the group ``replace_index``, else as a new last group.

    A new group is on in the same weapon sets as the group ``like_index``. ``part`` picks the skill's stat set.
    """
    root = ET.fromstring(build_xml)
    skills = root.find("Skills")
    if skills is None:
        raise ValueError("the build has no skills")
    sets = skills.findall("SkillSet")
    active = skills.attrib.get("activeSkillSet")
    parent = next((s for s in sets if s.attrib.get("id") == active), sets[0] if sets else skills)
    groups = parent.findall("Skill")
    if replace_index is not None:
        if not 1 <= replace_index <= len(groups):
            raise ValueError("the skill to replace is not a gem of the build")
        group = groups[replace_index - 1]
        for child in list(group):
            group.remove(child)
    else:
        like = groups[like_index - 1].attrib if like_index and like_index <= len(groups) else {}
        group = ET.SubElement(parent, "Skill", {k: like.get(k, "true") for k in ("set1", "set2", "set3")})
    group.attrib.update({"enabled": "true", "mainActiveSkill": "1", "mainActiveSkillCalcs": "1"})
    main = _gem_element(gem, level)
    if part > 1 and gem.get("skill_id"):
        ET.SubElement(main, "StatSetIndex", {"grantedEffect": gem["skill_id"], "index": str(part)})
    group.append(main)
    for support in supports or []:
        group.append(_gem_element(support, support.get("max_level") or 1))
    return ET.tostring(root, encoding="unicode")


def _skill_name(entry: dict[str, Any]) -> str:
    return next((g["name"] for g in entry.get("gems") or [] if not g.get("support")), "")


def _entry(details: list[dict[str, Any]] | None, name: str, index: int | None = None) -> dict[str, Any] | None:
    """The skill at ``index``, or the last one of that name (a new group goes last)."""
    found = [e for e in details or [] if _skill_name(e) == name and not e.get("source") and (index is None or e["index"] == index)]
    return found[-1] if found else None


def _numbers(stats: dict[str, Any] | None) -> dict[str, Any]:
    stats = stats or {}
    out: dict[str, Any] = {"dps": round(_dps(stats))}
    if stats.get("AverageDamage") and stats.get("Speed"):
        out["damage_per_use_x_speed"] = round(stats["AverageDamage"] * stats["Speed"])
    for key, label in (
        ("AverageDamage", "damage_per_hit"), ("Speed", "uses_per_second"), ("ProjectileCount", "projectiles"),
        ("ManaCost", "mana_cost"), ("Cooldown", "cooldown_s"), ("AreaOfEffectRadiusMetres", "area_radius_m"),
    ):
        if stats.get(key):
            out[label] = round(stats[key], 2)
    return out


def _missing_attributes(stats: dict[str, Any]) -> dict[str, dict[str, float]]:
    out = {}
    for key, label in (("Str", "strength"), ("Dex", "dexterity"), ("Int", "intelligence")):
        if stats.get(f"Req{key}", 0) > stats.get(key, 0):
            out[label] = {"needed": stats[f"Req{key}"], "has": stats.get(key, 0)}
    return out


def _best_supports(skill: _Skill, candidates: list[dict[str, Any]], sockets: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the supports that add the most damage, best first; those that would only under a condition)."""
    looks = [
        (gem, stats)
        for gem, stats in zip(candidates, skill.measure([{skill.free_place: gem} for gem in candidates]))
        if stats and _dps(stats) > _dps(skill.base) * (1 + MIN_GAIN)
    ]
    looks.sort(key=lambda look: -_dps(look[1]))
    looks = [look for i, look in enumerate(looks) if not any(_families(look[0]) & _families(better[0]) for better in looks[:i])]
    conditional = [{"name": g["name"], "dps_percent": _percent(_dps(s), _dps(skill.base)), "effects": _effects(g)} for g, s in looks if _is_conditional(g)]
    shortlist = [gem for gem, _ in looks if not _is_conditional(gem) and gem.get("tier")][:SHORTLIST]
    chosen: dict[int, dict[str, Any]] = {}
    now = skill.base
    for place in range(skill.free_place, skill.free_place + sockets):
        options = [gem for gem in shortlist if skill.fits(gem, place, chosen)]
        results = skill.measure([{**chosen, place: gem} for gem in options]) if options else []
        best = max(zip(options, results), key=lambda pair: _dps(pair[1]), default=None)
        if best is None or _dps(best[1]) <= _dps(now) * (1 + MIN_GAIN):
            break
        chosen[place], now = best
    return list(chosen.values()), conditional[:4]


def _free_level(gem: dict[str, Any], model: dict[str, Any] | None) -> int:
    level = next((g.get("level") for g in (model or {}).get("gems", []) if not g.get("support")), None) or gem.get("max_level") or 1
    return min(int(level), gem.get("max_level") or 40)


def _buff_change(stats: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"dps_percent": _percent(_dps(stats), _dps(base)), "ehp_percent": _percent(stats.get("TotalEHP", 0), base.get("TotalEHP", 0))}
    changes = {
        label: [round(base.get(key, 0), 2), round(stats.get(key, 0), 2)]
        for key, label in _BUFF_STATS if abs(stats.get(key, 0) - base.get(key, 0)) >= 0.01
    }
    return {**out, "changes": changes} if changes else out


def _buff_row(gem: dict[str, Any], level: int, result: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """What PoB2 says ``gem`` does for the build: as its Config is, and while the skill is at work."""
    stats = result["stats"]
    row: dict[str, Any] = {"skill": gem["name"], "level": level}
    if spirit := round(base.get("SpiritUnreserved", 0) - stats.get("SpiritUnreserved", 0)):
        row["spirit"] = spirit
    row["effects"] = _effects({"effects": result.get("effects") or gem.get("effects")})
    if missing := _missing_attributes(stats):
        row["missing_attributes"] = missing
    row["now"] = _buff_change(stats, base)
    if active := result.get("active"):
        row["with"] = result.get("labels") or []
        row["while_active"] = _buff_change(active, result.get("active_base") or base)
        if one := result.get("active_one_charge"):
            row["with_one_charge"] = _buff_change(one, result.get("active_base") or base)
    for key, label in (("needs", "needs"), ("counted", "already_on_in_config")):
        if result.get(key):
            row[label] = result[key]
    changed = any(any(v for k, v in row[key].items()) for key in ("now", "while_active") if key in row)
    if not changed and not result.get("modelled"):
        row["not_calculated"] = True
    return row


_BARRAGE_GEM_RE = re.compile(r'<Gem\b[^>]*\bskillId="BarragePlayer"[^>]*>')
_CHARGE_EVERY_RE = re.compile(r"Gain a Frenzy Charge\b.*?no more than once every ([\d.]+) second", re.I)


def _average_through_barrage(
    row: dict[str, Any], gem: dict[str, Any], level: int, result: dict[str, Any], base: dict[str, Any], build_xml: str, engine: Any
) -> None:
    """Replace PoB2's charge numbers by the average over a fight when the charges only feed Barrage.

    PoB2 lets Barrage repeat every shot and never uses the charges up. In the game each charge is one more
    repeat of ONE shot, and the next charge comes after the skill's own delay.
    """
    every = _CHARGE_EVERY_RE.search(row.get("effects") or "")
    one, start = result.get("active_one_charge"), result.get("active_base") or base
    shots = start.get("Speed") or 0
    off_xml = _BARRAGE_GEM_RE.sub(lambda m: re.sub(r'\benabled="true"', 'enabled="false"', m[0]), build_xml)
    if not every or not one or shots <= 0 or off_xml == build_xml:
        return
    tried = engine.try_buffs(off_xml, [{"id": gem["id"], "level": level}], BUFF_BUDGET_S)
    off = (tried or {}).get("results") or [None]
    off_one = off[0].get("active_one_charge") if isinstance(off[0], dict) else None
    off_dps = _dps(tried["base"]) if tried else 0
    if not off_one or off_dps <= 0 or _dps(off_one) > off_dps * 1.005:
        return  # the charges do something without Barrage too: PoB2's numbers stand
    per_charge = (_dps(one) - _dps(start)) / shots
    row["average_over_a_fight"] = {
        "dps_percent_at_most": round(per_charge / float(every[1]) / off_dps * 100, 1),
        "why": f"The charges do nothing on their own here, only Barrage uses them: each is one more repeat of a single shot, and a charge comes "
        f"every {every[1]} seconds at best, while the build fires about {shots * float(every[1]):.0f} shots in that time.",
    }
    row["on_a_single_barrage_shot"] = {
        "one_charge_percent": row.pop("with_one_charge")["dps_percent"], "all_charges_percent": row.pop("while_active")["dps_percent"],
    }


def _short_effects(effects: list[str]) -> str:
    """The effect text without the cost lines, cut: enough to judge a skill that has no numbers."""
    text = " / ".join(e for e in effects if not e.startswith(("Reservation:", "Cast Time:", "Cost:", "Must be", "[")))
    return text if len(text) <= 200 else text[:197].rstrip() + "..."


def _gain(row: dict[str, Any], key: str) -> float:
    if key == "dps_percent" and (average := row.get("average_over_a_fight")):
        return average["dps_percent_at_most"]
    return max(row[state][key] for state in ("now", "while_active") if state in row)


def _spirit_cost(gem: dict[str, Any]) -> int:
    match = re.search(r"Reservation: (\d+) Spirit", _effects(gem))
    return int(match.group(1)) if match else 0


def spirit_skills(build_xml: str, engine: Any, level: int | None = None) -> dict[str, Any]:
    """Every Spirit skill the build's free Spirit pays for, by what PoB2 says it adds to damage and defences."""
    gems = load_gems()
    details = engine.skill_details(build_xml) if gems else None
    unavailable = {"ok": False, "error": "not_available", "message": "Path of Building 2 could not calculate this build."}
    if not gems or not details:
        return unavailable
    own = {_skill_name(e) for e in details if e.get("enabled")}
    main = next((e for e in details if e.get("main")), None)
    skills = [
        g for g in gems
        if "HasReservation" in (g.get("types") or []) and g["name"] not in own and "{" not in g["name"]
        and not any(g.get(k) for k in ("support", "from_item", "from_tree", "hidden", "legacy"))
    ]
    levels = [max(1, min(level, g.get("max_level") or 40)) if level else _free_level(g, main) for g in skills]
    tried = engine.try_buffs(build_xml, [{"id": g["id"], "level": n} for g, n in zip(skills, levels)], BUFF_BUDGET_S)
    if not tried:
        return unavailable
    base = tried["base"]
    free = base.get("SpiritUnreserved", 0)
    damage, defence, nothing, unknown, minions, too_much, wrong_weapon, failed = ([] for _ in range(8))
    for gem, gem_level, result in zip(skills, levels, tried["results"]):
        if not result:
            failed.append(gem["name"])
        elif result.get("disabled"):
            wrong_weapon.append(gem["name"])
        elif result["stats"].get("SpiritUnreserved", 0) < min(0, free) or (gem.get("minion_types") and _spirit_cost(gem) > free) or free <= 0:
            too_much.append(f"{gem['name']} ({_spirit_cost(gem) or '?'})")
        elif gem.get("minion_types"):
            minions.append(gem["name"])
        else:
            row = _buff_row(gem, gem_level, result, base)
            _average_through_barrage(row, gem, gem_level, result, base, build_xml, engine)
            text = _short_effects(result.get("effects") or gem.get("effects") or [])
            if _gain(row, "dps_percent") >= MIN_GAIN * 100:
                damage.append(row)
            elif _gain(row, "ehp_percent") >= MIN_GAIN * 100 or any("changes" in row.get(s, {}) for s in ("now", "while_active")):
                defence.append(row)
            elif row.get("not_calculated"):
                unknown.append({"skill": gem["name"], "effects": text})
            else:
                nothing.append({"skill": gem["name"], "effects": text, **{k: row[k] for k in ("with", "needs", "already_on_in_config") if k in row}})
    damage.sort(key=lambda row: -_gain(row, "dps_percent"))
    defence.sort(key=lambda row: -_gain(row, "ehp_percent"))
    out = {
        "ok": True, "source": "Path of Building 2", "free_spirit": free, "main_skill": _skill_name(main) if main else None,
        "dps": round(_dps(base)), "ehp": round(base.get("TotalEHP", 0)), "raise_damage": damage, "raise_defences": defence,
        "no_change_in_pob": nothing, "not_calculated": unknown, "minion_skills": minions, "need_more_spirit": too_much,
        "need_another_weapon": wrong_weapon, "failed": failed, "note": _BUFF_NOTE + _barrage_note(own),
    }
    return {k: v for k, v in out.items() if v not in (None, []) or k in ("raise_damage", "raise_defences")}


def _barrage_note(own: set[str]) -> str:
    return " The DPS is that of shots Barrage empowers, so Frenzy Charges Barrage uses up count only for those shots." if "Barrage" in own else ""


def try_skill(
    build_xml: str, engine: Any, skill: str, instead_of: str | None = None, level: int | None = None, max_tier: int | None = None
) -> dict[str, Any]:
    """PoB2's numbers for ``skill`` in the build, added to it or ``instead_of`` one of its skills."""
    unavailable = {"ok": False, "error": "not_available", "message": "Path of Building 2 could not calculate this build."}
    gems = load_gems()
    details = engine.skill_details(build_xml) if gems else None
    if not gems or not details:
        return unavailable
    gem, near = find_skill(gems, skill)
    if gem is None:
        return {"ok": False, "error": "unknown_skill", "message": f"There is no skill gem '{skill}'.", "similar": near}

    own = [e for e in details if e.get("enabled") and not e.get("source") and _skill_name(e)]
    old = None
    if instead_of:
        wanted = instead_of.strip().lower()
        old = next((e for e in own if _skill_name(e).lower() == wanted), None) or next((e for e in own if wanted in _skill_name(e).lower()), None)
        if old is None:
            return {
                "ok": False, "error": "unknown_skill", "message": f"The build has no skill gem '{instead_of}' to replace.",
                "skills": [_skill_name(e) for e in own],
            }
    main = next((e for e in details if e.get("main")), None)
    model = old or (main if main in own else None) or next(iter(own), None)
    if level is None:
        level = next((g.get("level") for g in (model or {}).get("gems", []) if not g.get("support")), None) or gem.get("max_level") or 1
    level = max(1, min(int(level), gem.get("max_level") or 40))
    by_name = {g["name"]: g for g in gems if g.get("support")}
    old_supports = [by_name[g["name"]] for g in (model or {}).get("gems", []) if g.get("support") and g["name"] in by_name]
    sockets = len(old_supports) or DEFAULT_SOCKETS
    place = {"replace_index": old["index"] if old else None, "like_index": model["index"] if model else None}
    parts = (gem.get("parts") or [gem["name"]])[:MAX_PARTS]

    def calculated(part: int, supports: list[dict[str, Any]] | None = None) -> tuple[str, list[dict[str, Any]], dict[str, Any]] | None:
        xml = build_with_skill(build_xml, gem, level, supports, part, **place)
        after = engine.skill_details(xml)
        entry = _entry(after, gem["name"], old["index"] if old else None)
        return (xml, after, entry) if entry else None

    try:
        bare = [calculated(number) for number in range(1, len(parts) + 1)]
        if not bare[0]:
            return unavailable
        # The supports are chosen for the part that deals the most damage
        strongest = max(range(len(bare)), key=lambda i: _dps(bare[i][2].get("stats")) if bare[i] else -1)
        xml, after, entry = bare[strongest]
        chosen: list[dict[str, Any]] = []
        conditional: list[dict[str, Any]] = []
        out: dict[str, Any] = {
            "ok": True, "source": "Path of Building 2", "skill": gem["name"], "in_build": False, "level": level, "quality": 0,
            "description": gem.get("description"), "weapon": gem.get("weapon"), "support_sockets": sockets,
        }
        if _dps(entry.get("stats")):
            candidates = [g for g in usable_supports(gems, max_tier) if can_support(g, gem)]
            measured = _Skill(xml, engine, entry, gem, gems)
            chosen, conditional = _best_supports(measured, candidates, sockets)
            if missing := _missing_attributes(measured.base):
                out["missing_attributes"] = missing
            kept = [g for g in old_supports if can_support(g, gem)]
            if old and kept:
                same = calculated(strongest + 1, kept)
                if same:
                    out["with_the_replaced_skills_supports"] = {
                        "part": parts[strongest], "supports": [g["name"] for g in kept], **_numbers(same[2].get("stats")),
                    }
            final = [calculated(number, chosen) for number in range(1, len(parts) + 1)] if chosen else bare
            out["with_best_supports"] = {
                "supports": [{"name": g["name"], "tier": g.get("tier"), "effects": _effects(g)} for g in chosen],
                "parts": [{"part": label, **_numbers(result[2].get("stats"))} for label, result in zip(parts, final) if result],
            }
            if conditional:
                out["only_under_a_condition"] = conditional
            after = (final[strongest] or bare[strongest])[1]
        else:
            out["no_damage"] = (
                "PoB2 shows no damage of its own for this skill in this build: it deals none (a buff, mark or curse), or it cannot be used "
                "with the build's weapon."
            )
    except (RuntimeError, ValueError, ET.ParseError):
        return unavailable

    if old:
        out["instead_of"] = {
            "skill": _skill_name(old), "supports": [g["name"] for g in old["gems"] if g.get("support")], **_numbers(old.get("stats")),
        }
    if main and main is not old:
        then = next((e for e in after if e.get("main")), None)
        before_dps, after_dps = _dps(main.get("stats")), _dps((then or {}).get("stats"))
        if then and _skill_name(then) == _skill_name(main) and before_dps:
            out["effect_on_main_skill"] = {
                "skill": _skill_name(main), "dps_before": round(before_dps), "dps_after": round(after_dps), "dps_percent": _percent(after_dps, before_dps),
            }
    if "no_damage" in out and set(gem.get("types") or []) & {"HasReservation", "Buff"}:
        tried = engine.try_buffs(build_xml, [{"id": gem["id"], "level": level}], BUFF_BUDGET_S, old["index"] if old else None)
        result = tried["results"][0] if tried else None
        if result and not result.get("disabled"):
            row = _buff_row(gem, level, result, tried["base"])
            _average_through_barrage(row, gem, level, result, tried["base"], build_xml, engine)
            out["as_a_buff"] = {k: v for k, v in row.items() if k not in ("skill", "level")}
            out["note"] = _BUFF_NOTE + _barrage_note({_skill_name(e) for e in own})
            return {k: v for k, v in out.items() if v is not None}
    out["note"] = _NOTE
    return {k: v for k, v in out.items() if v is not None}
