"""Read the pinned poe2brain catalogue locally. No executable plugins or web requests."""
from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3

DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "PathOfAssistantIntegrations"
DATABASE = DATA / "poe2brain.sqlite"
FILTER = DATA / "NeverSink-SemiStrict.filter"
BRAIN_SHA = "3f84877a0d9ced12f1980e759dbeec6f0d74f430e093a4bb91afdd4cb685b449"
FILTER_SHA = "296c8d39d9d9a27919411ddba97ab9ab8f0774a2a6f53793bfa24e8a1bfa351c"


def _open():
    conn = sqlite3.connect(DATABASE.resolve().as_uri() + "?mode=ro&immutable=1", uri=True, timeout=.1)
    conn.execute("PRAGMA trusted_schema=OFF")
    return conn


@lru_cache(maxsize=1)
def item_classes():
    """Local lookup for the economy report. Ambiguous names have no category."""
    try:
        with closing(_open()) as db:
            rows = db.execute("SELECT name, min(item_class) FROM base_items WHERE is_live_poe2=1 "
                              "GROUP BY name HAVING count(DISTINCT item_class)=1")
            return {name.casefold(): category for name, category in rows if name and category}
    except (OSError, sqlite3.Error):
        return {}


@lru_cache(maxsize=1)
def bases():
    try:
        with closing(_open()) as db:
            rows = db.execute("SELECT name,poe2db_slug,tags_json FROM base_items "
                              "WHERE is_live_poe2=1 AND poe2db_slug IS NOT NULL AND "
                              "item_class NOT IN ('Waystone','Relic','Tablet','Augment','Stackable Currency')")
            result = {}
            for name, slug, tags in rows:
                value = (slug, frozenset(json.loads(tags)))
                result[name] = value if result.get(name, value) == value else None
            return {k: v for k,v in result.items() if v}
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return {}


@lru_cache(maxsize=96)
def catalogue(base):
    group = bases().get(base)
    if not group:
        return {}, {}
    slug, tags = group
    weights, essences = {}, {}
    try:
        with closing(_open()) as db:
            rows = db.execute(
                "SELECT source_pool,mod_id,family_id,affix_side,affix_name,required_level,weight,"
                "weight_confidence,spawn_weights_json,currency_name FROM mod_tiers "
                "WHERE base_group_slug=? AND source_pool IN ('normal','essence')", (slug,))
            for pool, ident, family, side, name, level, weight, confidence, spawn, currency in rows:
                if pool == "essence":
                    if currency and currency.startswith(("Essence of ", "Greater Essence of ", "Lesser Essence of ")):
                        essences.setdefault(ident, []).append(currency)
                    continue
                if not family or not 1 < weight < 10**7 or confidence == "equal_unmeasured":
                    continue
                rules = json.loads(spawn or "[]")
                first = next((r for r in rules if r["tag"] in tags), None)
                if first and first["tag"] != "default" and first["weight"] <= 0:
                    continue
                weights[ident] = (family, side.capitalize(), name, level, weight, confidence)
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError, AttributeError):
        return {}, {}
    return weights, essences


def match(mod, weights):
    row = weights.get(mod.get("id"))
    if row and row[:4] == (mod.get("group"), mod.get("type"), mod.get("affix"), mod.get("level")):
        return row[4:]
    return None
