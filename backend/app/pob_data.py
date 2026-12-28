"""Game data that follows the user's own Path of Building 2 install.

A game patch changes the passive tree and the weapon bases. PoB2 updates itself, so its files are
used as soon as they are at least as new as the copies in ``data/`` that we ship
(``scripts/update_pob2_data.py``). Those stay the fallback: without PoB2, with an older one, or when
its files can't be read. Gems have their own reader in ``app/pob_gems.py``.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, TypeVar

from app.pob_engine import find_pob2_install, installed_pob2_stamp
from app.pob_tree import LuaTableParser, merge_previous, normalize_tree

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
VERSION_PATH = DATA_DIR / "pob2_version.txt"  # the PoB2 release our copies were made from
CHECK_EVERY_S = 30  # PoB2 can update itself while the app is running

_TREE_DIR_RE = re.compile(r"^(\d+)_(\d+)$")  # not the "ruthless"/"legion" folders
_MANIFEST_VERSION_RE = re.compile(r'<Version\b[^>]*\bnumber="([\d.]+)"')
_CHANGELOG_VERSION_RE = re.compile(r"^VERSION\[([\d.]+)\]", re.MULTILINE)

T = TypeVar("T")


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _read(path: Path, limit: int = -1) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def pob2_version(install: Path) -> tuple[int, ...]:
    """(0, 28, 1), or () when the install doesn't say."""
    match = _MANIFEST_VERSION_RE.search(_read(install / "manifest.xml", 4096)) or _CHANGELOG_VERSION_RE.search(
        _read(install / "changelog.txt", 4096)
    )
    return _numbers(match[1]) if match else ()


def _is_current(install: Path) -> bool:
    """The install is at least as new as the PoB2 our copies come from."""
    installed = pob2_version(install)
    return bool(installed) and installed >= _numbers(_read(VERSION_PATH))


class FollowsPob2:
    """Keeps a value until PoB2 is updated or another install is chosen."""

    def __init__(self, load: Callable[[], T]) -> None:
        self._load = load
        self._lock = threading.Lock()
        self._value: T | None = None
        self._stamp: str | None = None
        self._checked = 0.0

    def get(self) -> T:
        if self._stamp is not None and time.monotonic() - self._checked < CHECK_EVERY_S:
            return self._value
        with self._lock:
            stamp = installed_pob2_stamp()
            if stamp != self._stamp:
                self._value = self._load()
                self._stamp = stamp
            self._checked = time.monotonic()
            return self._value

    def cache_clear(self) -> None:
        self._stamp = None


# ---------------------------------------------------------------- passive tree


def _newest_tree(install: Path) -> tuple[str, Path] | None:
    found = []
    try:
        folders = list((install / "TreeData").iterdir())
    except OSError:
        return None
    for folder in folders:
        if _TREE_DIR_RE.match(folder.name):
            file = next((folder / n for n in ("tree.json", "tree.lua") if (folder / n).is_file()), None)
            if file:
                found.append((folder.name, file))
    return max(found, key=lambda item: _numbers(item[0]), default=None)


def _tree_problem(tree: dict[str, Any], shipped: dict[str, Any]) -> str | None:
    """Why a converted tree can't be used: PoB2 may change its format some day."""
    nodes, old_nodes = tree["nodes"], shipped["nodes"]
    if len(nodes) < 0.8 * len(old_nodes):
        return f"only {len(nodes)} nodes"
    linked = sum(1 for n in nodes.values() if n["neighbors"] and n["x"] is not None and n["name"])
    if linked < 0.8 * len(old_nodes):
        return f"only {linked} nodes with a name, a place and a connection"
    starts = {c.lower() for n in nodes.values() for c in n["classesStart"]}
    missing = {c["name"].lower() for c in shipped["classes"]} - starts
    if missing:
        return f"no start for {sorted(missing)}"
    return None


def load_tree(shipped_path: Path) -> dict[str, Any]:
    """The passive tree of the installed PoB2, or the one we ship."""
    shipped = json.loads(shipped_path.read_text(encoding="utf-8"))
    install = find_pob2_install()
    if install is None:
        return shipped
    try:
        newest = _newest_tree(install)
        if newest is None:
            return shipped
        version, file = newest
        if _numbers(version) < _numbers(shipped["version"]) or not _is_current(install):
            return shipped
        text = file.read_text(encoding="utf-8")
        raw = json.loads(text) if file.suffix == ".json" else LuaTableParser(text).parse()
        tree = merge_previous(normalize_tree(raw, version), shipped)
        problem = _tree_problem(tree, shipped)
    except Exception as exc:  # whatever PoB2's file looks like, the app must start
        problem = f"{type(exc).__name__}: {exc}"
    if problem:
        logger.warning("Using the shipped passive tree, PoB2's can't be used: %s", problem)
        return shipped
    return tree


# ---------------------------------------------------------------- weapon bases

_BLOCK_RE = re.compile(r'itemBases\["[^"]+"\]\s*=\s*\{(.*?)\n\}', re.DOTALL)
_NAME_RE = re.compile(r'^\s*name\s*=\s*"([^"]+)"', re.MULTILINE)
_TYPE_RE = re.compile(r'^\s*type\s*=\s*"([^"]+)"', re.MULTILINE)
_SUBTYPE_RE = re.compile(r'^\s*subType\s*=\s*"([^"]+)"', re.MULTILINE)
_WEAPON_RE = re.compile(r"^\s*weapon\s*=\s*\{([^}]*)\}", re.MULTILINE)
_FIELD_RE = re.compile(r"(\w+)\s*=\s*([\d.]+)")

# PoB2 weapon field -> our key
_FIELDS = {
    "PhysicalMin": "physical_min",
    "PhysicalMax": "physical_max",
    "FireMin": "fire_min",
    "FireMax": "fire_max",
    "ColdMin": "cold_min",
    "ColdMax": "cold_max",
    "LightningMin": "lightning_min",
    "LightningMax": "lightning_max",
    "ChaosMin": "chaos_min",
    "ChaosMax": "chaos_max",
    "CritChanceBase": "crit_chance",
    "AttackRateBase": "attacks_per_second",
}


def parse_weapon_bases(lua_src: str) -> dict[str, dict[str, Any]]:
    """Return {base name: weapon stats} for every base in one PoB2 Data/Bases file that has weapon stats."""
    bases: dict[str, dict[str, Any]] = {}
    for block in _BLOCK_RE.findall(lua_src):
        name_m = _NAME_RE.search(block)
        weapon_m = _WEAPON_RE.search(block)
        if not name_m or not weapon_m:
            continue
        entry: dict[str, Any] = {}
        type_m = _TYPE_RE.search(block)
        if type_m:
            sub_m = _SUBTYPE_RE.search(block)
            entry["type"] = f"{sub_m.group(1)} {type_m.group(1)}" if sub_m else type_m.group(1)
        for key, raw in _FIELD_RE.findall(weapon_m.group(1)):
            if key in _FIELDS:
                num = float(raw)
                entry[_FIELDS[key]] = int(num) if num.is_integer() and key != "AttackRateBase" else num
        if "attacks_per_second" in entry:
            bases[name_m.group(1)] = entry
    return bases


def load_weapon_bases(shipped_path: Path) -> dict[str, dict[str, Any]]:
    """Every weapon base we ship, with the stats of the installed PoB2 on top."""
    try:
        shipped = json.loads(shipped_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        shipped = {}
    install = find_pob2_install()
    if install is None or not _is_current(install):
        return shipped
    bases: dict[str, dict[str, Any]] = {}
    for file in sorted((install / "Data" / "Bases").glob("*.lua")):
        try:
            bases.update(parse_weapon_bases(_read(file)))
        except ValueError as exc:
            logger.warning("Can't read the weapon bases in %s: %s", file.name, exc)
    return {**shipped, **bases}
