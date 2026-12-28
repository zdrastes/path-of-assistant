"""What the skills of a build do and the mechanics they depend on, as text for the chat.

PoB2 gives the exact gem texts, poe2wiki.net the explanation of a mechanic (the top of its page). The chat
gets both with the build, so an answer does not depend on the model remembering to look them up. The wiki
texts are kept in ``data/wiki_mechanics.json`` and read again after a week.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx

from app.pob_gems import load_gems
from app.tools.wiki import HEADERS, get_poe2_wiki_lead

logger = logging.getLogger(__name__)

CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "wiki_mechanics.json"
MAX_AGE_S = 7 * 24 * 3600
RETRY_S = 600
WAIT_S = 6.0
PARALLEL = 4
MAX_MECHANICS = 16
MAX_MECHANIC_CHARS = 900

# Wiki page -> how game texts mention it
MECHANICS: dict[str, str] = {
    "Electrocute": r"electrocut", "Freeze": r"fr[eo]e?ze|frozen", "Pinned": r"\bpin(s|ned|ning)?\b", "Shock": r"\bshock",
    "Chill": r"\bchill", "Ignite": r"\bignit", "Bleeding": r"\bbleed", "Poison": r"\bpoison", "Stun": r"\bstun",
    "Daze": r"\bdaze", "Blind": r"\bblind", "Maim": r"\bmaim", "Exposure": r"\bexposure", "Armour Break": r"armour break|break[s]? .{0,20}armour",
    "Critical Weakness": r"critical weakness", "Hobble": r"\bhobbl", "Frenzy Charge": r"frenzy charge", "Power Charge": r"power charge",
    "Endurance Charge": r"endurance charge", "Glory": r"\bglory\b", "Rage": r"\brage\b", "Mark": r"\bmark(ed)?\b", "Curse": r"\bcurse",
    "Combo": r"\bcombo\b", "Infusion": r"\binfusion", "Tailwind": r"\btailwind", "Onslaught": r"\bonslaught",
    "Remnant": r"\bremnant", "Ancestral Boost": r"ancestral(ly)? boost",
    "Heavy Stun": r"heavy stun", "Parry": r"\bparr(y|ied)", "Culling Strike": r"culling strike", "Leech": r"\bleech",
}
_MECHANICS = {title: re.compile(pattern, re.I) for title, pattern in MECHANICS.items()}
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def mechanics_in(text: str) -> list[str]:
    return [title for title, pattern in _MECHANICS.items() if pattern.search(text)]


# --- the build's own gems -------------------------------------------------------------------------

def _gem_index() -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for gem in load_gems() or []:
        index.setdefault(gem["name"].lower(), gem)
    return index


def _effects(gem: dict[str, Any]) -> str:
    """The effect lines with the values of the first and the last level."""
    low, high = gem.get("effects") or [], gem.get("effects_max") or []
    if len(low) != len(high):
        return "; ".join(high or low)
    lines = []
    for a, b in zip(low, high):
        first, last = _NUMBER_RE.findall(a), _NUMBER_RE.findall(b)
        if a == b or len(first) != len(last) or _NUMBER_RE.sub("#", a) != _NUMBER_RE.sub("#", b):
            lines.append(b)
            continue
        values = iter(x if x == y else f"({x} to {y})" for x, y in zip(first, last))
        lines.append(_NUMBER_RE.sub(lambda _m: next(values), b))
    return "; ".join(lines)


def _gem_text(gem: dict[str, Any]) -> str:
    return " ".join(p for p in (gem.get("description") or "", _effects(gem)) if p)


Skills = list[tuple[str, list[str]]]


def skills_of_build(build: dict[str, Any] | None) -> Skills:
    out: Skills = []
    for skill in (build or {}).get("skills") or []:
        if isinstance(skill, dict) and skill.get("name"):
            supports = [str(s["name"]) for s in skill.get("supports") or [] if isinstance(s, dict) and s.get("name")]
            out.append((str(skill["name"]), supports))
    return out


def skills_of_xml(build_xml: str) -> Skills:
    """The enabled gem groups of a PoB2 build: each skill gem with the supports next to it."""
    try:
        root = ET.fromstring(build_xml)
    except ET.ParseError:
        return []
    section = root.find("Skills")
    if section is None:
        return []
    index = _gem_index()
    chosen = section.get("activeSkillSet")
    sets = section.findall("SkillSet")
    groups = next((s for s in sets if s.get("id") == chosen), sets[0] if sets else section).findall("Skill")
    out: Skills = []
    for group in groups:
        if group.get("enabled") == "false":
            continue
        names = [g.get("nameSpec") or "" for g in group.findall("Gem") if g.get("enabled") != "false"]
        supports = [n for n in names if (index.get(n.lower()) or {}).get("support")]
        out += [(n, supports) for n in names if n and n not in supports]
    return out


def _who(skills: Skills, index: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Mechanic -> the skills of the build whose own text, or that of a support in them, names it."""
    found: dict[str, list[str]] = {}
    for name, supports in skills:
        for part in (name, *supports):
            for title in mechanics_in(_gem_text(index.get(part.lower()) or {})):
                label = name if part == name else f"{name} (through {part})"
                if name not in found.setdefault(title, []) and label not in found[title]:
                    found[title].append(label)
    return found


# --- the wiki's explanation of a mechanic ---------------------------------------------------------

def _load() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(cache: dict[str, dict[str, Any]]) -> None:
    try:
        tmp = CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CACHE_PATH)
    except OSError as exc:
        logger.info("Could not save the wiki texts: %s", exc)


def _short(text: str) -> str:
    if len(text) <= MAX_MECHANIC_CHARS:
        return text
    cut = text[:MAX_MECHANIC_CHARS]
    return cut[: cut.rfind(". ") + 1] or cut


async def _read_all(titles: list[str]) -> None:
    gate = asyncio.Semaphore(PARALLEL)
    now = time.time()

    async def read(title: str, client: httpx.AsyncClient) -> None:
        async with gate:
            try:
                page = await get_poe2_wiki_lead(title, client)
                entry = {"url": page["url"], "text": _short(page["text"]), "next": now + MAX_AGE_S}
            except Exception as exc:  # noqa: BLE001 - offline, a slow wiki: the answer goes on without it
                logger.info("Wiki page %s not read: %s", title, type(exc).__name__)
                entry = {**(_load().get(title) or {}), "next": now + RETRY_S}
        _save({**_load(), title: entry})

    async with httpx.AsyncClient(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
        await asyncio.gather(*(read(t, client) for t in titles))


_running: set[asyncio.Task[None]] = set()


async def fetch_mechanics(titles: list[str]) -> None:
    """Read what is missing or a week old; it never raises. After ``WAIT_S`` the rest arrives in the background."""
    cache, now = _load(), time.time()
    stale = [t for t in dict.fromkeys(titles) if now >= (cache.get(t) or {}).get("next", 0)]
    if not stale:
        return
    task = asyncio.create_task(_read_all(stale))
    _running.add(task)
    task.add_done_callback(_running.discard)
    await asyncio.wait({task}, timeout=WAIT_S)


# --- what the chat gets ---------------------------------------------------------------------------

def _wanted(build: dict[str, Any]) -> list[str]:
    """The skills' mechanics first, then those of the gear and the passive tree."""
    index = _gem_index()
    titles = list(_who(skills_of_build(build), index))
    rest = json.dumps([build.get("passives"), build.get("items")], ensure_ascii=False, default=str)
    return list(dict.fromkeys(titles + mechanics_in(rest)))[:MAX_MECHANICS]


async def prepare(build: dict[str, Any] | None) -> None:
    """Have the wiki texts for this build on disk before the prompt is written."""
    if skills_of_build(build):
        await fetch_mechanics(await asyncio.to_thread(_wanted, build))


def mechanics_block(build: dict[str, Any] | None) -> str:
    skills = skills_of_build(build)
    index = _gem_index() if skills else {}
    if not index:
        return ""
    lines = ["### How this build's skills work (exact game texts; values from the first to the last gem level)"]
    supports: dict[str, str] = {}
    for name, own in skills:
        gem = index.get(name.lower())
        if gem and f"- **{name}**" not in "\n".join(lines):
            lines.append(f"- **{name}** [{gem.get('tags') or gem.get('type') or ''}]: {_gem_text(gem)}")
        for support in own:
            if text := _effects(index.get(support.lower()) or {}):
                supports[support] = text
    lines += [f"- Support **{name}**: {text}" for name, text in supports.items()]
    who, cache = _who(skills, index), _load()
    known = [(t, cache[t]) for t in _wanted(build or {}) if (cache.get(t) or {}).get("text")]
    if known:
        lines.append("\n### Mechanics this build uses (from poe2wiki.net)")
        for title, page in known:
            named = f" Named in the text of: {', '.join(who[title])}." if who.get(title) else ""
            lines.append(f"- **[{title}]({page['url']})**: {page['text']}{named}")
    return "\n".join(lines)


def explain_conditions(build_xml: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """For measured buffs: what their condition means and which skills of the build can meet it."""
    titles = list(dict.fromkeys(t for row in rows for t in mechanics_in(str(row.get("effects") or ""))))[:10]
    if not titles:
        return {}
    asyncio.run(fetch_mechanics(titles))
    cache, who = _load(), _who(skills_of_xml(build_xml), _gem_index())
    return {
        title: {
            "means": (cache.get(title) or {}).get("text") or "",
            "named_by_skills_of_this_build": who.get(title) or "none",
        }
        for title in titles
    }
