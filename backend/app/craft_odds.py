"""Local port of PoE-Craft eligible/addRandom (see poe_craft/LICENSE).

The installed PoB2 decides which tiers exist. PoE-Craft supplies class-specific
weights and exclusion groups. Enumerate weighted draws, never random samples.
"""
import json
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app import poe2brain
from app.item_ratings import RANGE, match_mods
from app.tools.trade_price import _rolls

LOCAL_WEIGHTS = Path(__file__).resolve().parents[1] / "data" / "craft_weights.local.json"


@lru_cache(maxsize=1)
def _supplement():
    """Optional offline, non-commercial snapshot. Never fetch data during a craft."""
    try:
        data = json.loads(LOCAL_WEIGHTS.read_text(encoding="utf-8"))
        if data.get("schema") != 1 or not isinstance(data["bases"], dict):
            return {}, {}
        classes = {}
        for slug, rows in data["classes"].items():
            groups = defaultdict(list)
            for side, name, level, family, weight, estimate, values in rows:
                if weight in (0, 1, None):
                    continue
                if (side not in ("p", "s") or not isinstance(family, str) or not family
                        or type(weight) is not int or not 1 < weight < 10**7 or not isinstance(values, list)
                        or type(estimate) is not bool or not isinstance(name, str) or type(level) is not int):
                    return {}, {}
                groups[side, name, level].append((family, weight, estimate, values))
            classes[slug] = groups
        return data["bases"], classes
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}, {}


def _matching(rows, mod):
    if len(rows) == 1:
        return rows[0]
    bounds = [[float(r[2]), float(r[3])] for line in mod["lines"] for r in RANGE.finditer(line)]
    matches = [r for r in rows if bounds and r[3] == bounds]
    return matches[0] if len(matches) == 1 else None


@lru_cache(maxsize=1)
def _data():
    return json.loads(Path(__file__).with_name("poe_craft").joinpath("weights.json").read_text("utf-8"))


def versions(pool, local_version, brain_sha):
    sources = []
    if getattr(pool, "local_used", False):
        sources.append("Local · " + (local_version() or "?"))
    if getattr(pool, "brain_used", 0):
        sources.append("poe2brain · " + brain_sha[:10])
    if not getattr(pool, "local_used", False) and getattr(pool, "brain_used", 0) < len(pool.rolls):
        try:
            sources.append("PoE-Craft · " + _data().get("revision", "?")[:10])
        except (OSError, ValueError):
            pass
    return sources


@lru_cache(maxsize=1)
def _tables():
    data = _data()
    bases = defaultdict(list)
    for slug, names in data["bases"].items():
        for name, defences in names.items():
            bases[name].append((slug, tuple(defences)))
    return bases, data["mods"]


@lru_cache(maxsize=96)
def _index(slug, defences):
    index = defaultdict(set)
    for side, group, defence, classes, tiers in _tables()[1]:
        if slug not in classes or (defence and defence not in defences):
            continue
        for level, name, weight, overrides in tiers:
            w = overrides.get(slug, weight)
            if w > 0:
                index[side, name, level].add((group, w))
    return {k: next(iter(v)) for k, v in index.items() if len(v) == 1}


def _numeric(lines):
    if len(lines) == 1:
        low = _rolls([RANGE.sub(r"\2", lines[0])], {})
        high = _rolls([RANGE.sub(r"\3", lines[0])], {})
        if low and low.keys() == high.keys():
            key, (_, minimum) = next(iter(low.items()))
            return key, minimum, high[key][1]
    return "", 0, 0


@dataclass(frozen=True)
class Pool:
    rolls: tuple
    missing: int
    blocked: frozenset
    prefixes: int
    suffixes: int
    supplemental: bool = False
    estimates: int = 0
    brain_used: int = 0
    local_used: bool = False

    @property
    def complete(self):
        return not self.missing and not self.estimates

    def covers(self, key):
        return key not in self.blocked and any(r[3] == key for r in self.rolls)

    def families(self, key):
        return {r[1] for r in self.rolls if r[3] == key}

    def chance(self, goals, unit):
        """Probability of the whole conjunction. None means unavailable, not zero."""
        if not goals or any(not self.covers(k) for k in goals):
            return None
        limit = 1 if unit in ("transmute", "aug") else 3
        wanted = tuple(sorted((k, tuple(sorted(v))) for k, v in goals.items()))
        return _chance(self.rolls, wanted, 4 if unit == "alch" else 1,
                       limit - self.prefixes, limit - self.suffixes)

    def note(self, ru):
        if self.supplemental:
            n = len(self.rolls)
            note = f"PoE2DB + Craft of Exile · {n}/{n+self.missing}" if not self.brain_used else f"poe2brain + PoB2 · {n}/{n+self.missing}"
            if self.estimates:
                note += f" · {self.estimates} " + ("оценочных" if ru else "estimated")
            return note
        if self.complete:
            return "PoE-Craft · " + ("веса для всех доступных тиров" if ru else "weights for all eligible tiers")
        n = len(self.rolls)
        return (f"PoE-Craft · веса для {n}/{n+self.missing} тиров. Условный расчёт без остальных, прибыль не подтверждена."
                if ru else f"PoE-Craft · weights for {n}/{n+self.missing} tiers. Conditional on known tiers only, profit unconfirmed.")


def craft_pool(item, parsed, value=None, *, catalogue=None):
    if (item.get("craft_locked") or item.get("custom_limits") or parsed.get("rune_mods")
            or not parsed.get("item_level") or not item.get("mods")):
        return None
    base = item.get("base_name") or (item.get("name") if item.get("rarity") == "MAGIC" else parsed.get("base_type"))
    bases, classes = _supplement()
    extra = classes.get(bases.get(base)) if isinstance(bases.get(base), str) else None
    local = bool(extra)
    brain, _ = poe2brain.catalogue(base)
    if not extra and brain:
        # On fresh installs without local supplements, keep one family namespace.
        # Remap the original PoE-Craft groups only when the name/level match is unique.
        try:
            candidates = _tables()[0].get(base, [])
            legacy = _index(*candidates[0]) if len(candidates) == 1 else {}
        except (OSError, ValueError, KeyError, TypeError):
            legacy = {}
        extra = defaultdict(list)
        for m in item["mods"]:
            if not m.get("type") or not m.get("group") or not m.get("affix"):
                continue
            k = (m["type"][0].lower(), m["affix"], m.get("level"))
            if k in legacy:
                extra[k].append((m["group"], legacy[k][1], False, []))
        if not extra:
            extra = None
    try:
        if extra:
            index = {k: v[0][:2] for k, v in extra.items() if len(v) == 1}
        else:
            candidates = _tables()[0].get(base, [])
            if len(candidates) != 1 and not brain:
                return None
            index = _index(*candidates[0]) if len(candidates) == 1 else {}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if brain:
        index = dict(index)
        for mod in item["mods"]:
            cross = poe2brain.match(mod, brain)
            if cross:
                key = (mod["type"][0].lower(), mod["affix"], mod["level"])
                index.setdefault(key, (mod["group"], cross[0]))
    active = (value or {}).get("mods") or []
    if item.get("explicits") and (not active or any("affix" not in m for m in active)):
        # The compact appraisal payload intentionally omits affix names.
        active = match_mods(list(item["explicits"]), item["mods"], parsed["item_level"])
    taken = set()
    prefixes = 0
    for mod in active:
        # Only use a known family. Do not assign arbitrary blockers to an unmatched line.
        if not mod.get("type") or not mod.get("affix"):
            return None
        side = mod["type"][0].lower()
        groups = {g for (s, name, _), (g, _) in index.items() if s == side and name == mod["affix"]}
        if len(groups) != 1 or groups & taken:
            return None
        taken.update(groups)
        prefixes += int(side == "p")

    rolls, blocked, missing, estimates, brain_used = [], set(), 0, 0, 0
    for mod in item["mods"]:
        if mod.get("genesis_only"):
            continue
        level = mod.get("level") or 0
        if not 0 < level <= parsed["item_level"] or mod["type"] not in ("Prefix", "Suffix"):
            continue
        side = mod["type"][0].lower()
        lookup = (side, mod.get("affix"), level)
        row = _matching(extra.get(lookup, []), mod) if extra else None
        entry = row[:2] if row else (None if brain else index.get(lookup))
        estimate = bool(row and row[2])
        cross = poe2brain.match(mod, brain)
        # A foreign family id would silently unblock an existing affix. Never mix them.
        used = bool(cross and (not entry or
                    (entry and entry[0] == mod["group"] and estimate and cross[1] == "measured")))
        if used:
            entry = (mod["group"], cross[0])
            estimate = cross[1] != "measured"
        key, low, high = _numeric(mod["lines"])
        if not entry:
            missing += 1
            blocked.add(key)
            continue
        group, weight = entry
        if group not in taken:
            if catalogue is not None:
                catalogue.append((mod, group, weight))
            estimates += int(estimate)
            brain_used += int(used)
            rolls.append((side, group, weight, key, low, high))
    if rolls:
        return Pool(tuple(sorted(rolls)), missing, frozenset(blocked), prefixes, len(active) - prefixes,
                    bool(extra or brain_used), estimates, brain_used, local and brain_used < len(rolls))
    return None


def _share(low, high, intervals):
    if any(a <= low <= high <= b for a, b in intervals):
        return 1
    if all(b < low or a > high for a, b in intervals):
        return 0
    if not all(float(x).is_integer() for x in (low, high)) or high < low:
        return None
    # Inclusive integer rolls. Merge overlaps before counting.
    width = high - low + 1
    covered = 0
    for a, b in sorted(intervals):
        start, stop = max(low, a), min(high, b)
        if start <= stop:
            covered += stop - start + 1
            low = stop + 1
    return covered / width


@lru_cache(maxsize=256)
def _chance(rolls, goals, draws, prefixes, suffixes):
    """Collapse tiers by exclusion group. A miss in a target family locks it too."""
    targets = {key: (1 << i, intervals) for i, (key, intervals) in enumerate(goals)}
    by_group = defaultdict(lambda: defaultdict(float))
    for side, group, weight, key, lo, hi in rolls:
        bucket = by_group[group]
        if key in targets:
            bit, intervals = targets[key]
            share = _share(lo, hi, intervals)
            if share is None:
                return None
            if share:
                bucket[side, bit] += weight * share
            weight *= 1 - share
        if weight:
            bucket[side, 0] += weight

    # Identical non-target groups are interchangeable. Count them once per state.
    counts = defaultdict(int)
    for bucket in by_group.values():
        counts[tuple(sorted((side, bit, w) for (side, bit), w in bucket.items()))] += 1
    groups = tuple(counts)

    @lru_cache(maxsize=None)
    def draw(remaining, need, p, s, left):
        if not need:
            return 1.
        if need.bit_count() > left:
            return 0.
        total = success = 0.
        for i, entries in enumerate(groups):
            n = remaining[i]
            if not n:
                continue
            for side, bit, weight in entries:
                prefix = side == "p"
                if (p if prefix else s) <= 0:
                    continue
                total += n * weight
                missing = need & ~bit
                if not missing:
                    success += n * weight
                elif missing.bit_count() < left:
                    after = remaining[:i] + (n - 1,) + remaining[i+1:]
                    success += n * weight * draw(after, missing, p - prefix, s - (not prefix), left - 1)
        return success / total if total else 0.

    result = draw(tuple(counts.values()), (1 << len(goals)) - 1, prefixes, suffixes, draws)
    draw.cache_clear()
    return result


def expected_return(chance, price, base, cost, miss=0):
    """One fresh input per attempt. A hit is valued at the observed ask."""
    return chance * price + (1 - chance) * miss - base - cost


def percent(probability):
    return f"{100 * probability:.3g}%"


def priced_outcomes(pool, goals, unit, offers):
    """Value each outcome once. Up to three targets => at most three priced pairs.

    The most valuable matching pair takes priority on a triple. Inclusion-exclusion
    uses the same weighted draw for intersections, never independent roll odds.
    """
    from itertools import combinations

    def chance(keys):
        return pool.chance({k: goals[k] for k in keys}, unit)

    seen = []
    hits = revenue = 0.
    for price, _, keys in sorted(offers, reverse=True):
        probability = chance(keys)
        if not probability:
            continue
        for n in range(1, len(seen) + 1):
            for subset in combinations(seen, n):
                overlap = set(keys).union(*subset)
                probability += (-1)**n * chance(overlap)
        seen.append(keys)
        hits += probability
        revenue += probability * price
    return hits, revenue
