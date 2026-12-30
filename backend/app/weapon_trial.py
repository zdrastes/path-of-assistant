"""Isolated, read-only PoB2 weapon trials. Never edit the user's XML or share a mutable worker."""
import functools
import logging
import threading
from xml.etree import ElementTree as ET

from app.pob_engine import PobEngine

engine = PobEngine()
_lock = threading.Lock()
log = logging.getLogger(__name__)


def main_slot(calc, selected):
    if not calc or not (selected or "").startswith("Weapon 1"):
        return False
    return any(s.get("slot") == selected for s in calc.get("slots", []))


def _groups(root):
    skills = root.find("Skills")
    if skills is None:
        return []
    active = next((s for s in skills.findall("SkillSet") if s.get("id") == skills.get("activeSkillSet")), skills)
    return [s for s in active.findall("Skill") if s.get("removed") != "true"]


def _offhand(root, slot):
    items = root.find("Items")
    if items is None:
        return None
    active = next((s for s in items.findall("ItemSet") if s.get("id") == items.get("activeItemSet")), items)
    off = slot.replace("Weapon 1", "Weapon 2")
    uid = next((s.get("itemId") for s in active.findall("Slot") if s.get("name") == off), None)
    if uid and uid != "0":
        return next(((i.text or "").strip().splitlines()[1] for i in items.findall("Item")
                     if i.get("id") == uid and len((i.text or "").strip().splitlines()) > 1), "Off hand")


def _dps(row):
    return round(row["stats"].get("CombinedDPS") or 0, 1)


def _identity(row):
    return row["id"], row.get("slot"), row.get("source")


def _rows(before, after):
    rest = list(after)
    rows = []
    for old in before:
        new = next((r for r in rest if _identity(r) == _identity(old)), None)
        if not new and old.get("source") == "Default Attack":
            new = next((r for r in rest if r["name"] == old["name"] and r.get("slot") == old.get("slot")
                        and r.get("source") == "Default Attack"), None)
        if new:
            rest.remove(new)
        if _dps(old) or (new and _dps(new)):
            rows.append(dict(name=old["name"], before=_dps(old), after=(_dps(new) or None) if new else None))
    rows.extend(dict(name=r["name"], before=None, after=_dps(r)) for r in rest if _dps(r))
    return rows


@functools.lru_cache(maxsize=2)
def _baseline(xml):
    return engine.attacks(xml)


def _transfer(root, slot, old):
    """Only take supports orphaned by this swap. Never borrow gems from a live skill."""
    if not old:
        return None
    groups = _groups(root)
    source = next((g for g in root.iter("Skill") if g.get("removed") == "true"
                   and g.get("removedSource") == "Default Attack" and g.get("removedSlot") == slot
                   and g.get("removedSkillId") == old["id"]), None)
    if source is None:
        return None
    for g in groups:
        if g.get("source") != "Default Attack" or g.get("slot") != slot or g.get("enabled") == "false":
            continue
        gems = g.findall("Gem")
        if len(gems) != 1 or gems[0].get("skillId") == old["id"]:
            continue
        moved = []
        for gem in source.findall("Gem"):
            if gem.get("enabled") != "false" and gem.get("skillId") in old["supports"]:
                source.remove(gem)
                g.append(gem)
                moved.append(gem)
        if moved:
            return source, g, moved, gems[0].get("skillId")
    return None


def _trial(xml, text, slot, before, worker=None):
    worker = worker or engine
    original = ET.fromstring(xml)
    worn = _offhand(original, slot)
    selected = next((s for s in before["attacks"] if s["main"]), None)
    native = next((s for s in before["attacks"] if s.get("source") == "Default Attack"
                   and s.get("slot") == slot and s["main"]), None)
    result = worker.equip_item(xml, text, slot)
    if not result:
        return None
    root = ET.fromstring(result["xml"])
    moved = _transfer(root, slot, native)
    after = worker.attacks(ET.tostring(root, encoding="unicode") if moved else result["xml"])
    if not after:
        return None
    kept, rejected = [], []
    if moved:
        source, dst, gems, skill_id = moved
        active = next((r["supports"] for r in after["attacks"] if r["id"] == skill_id
                       and r.get("slot") == slot and _dps(r)), {})
        for gem in gems:
            if gem.get("skillId") in active:
                kept.append(gem.get("nameSpec"))
            else:
                dst.remove(gem)
                source.append(gem)
                rejected.append(gem.get("nameSpec"))
        if rejected:
            after = worker.attacks(ET.tostring(root, encoding="unicode"))
            if not after:
                return None

    viable = [r for r in after["attacks"] if _dps(r) > 0]
    primary = next((r for r in viable if selected and _identity(r) == _identity(selected)), None)
    defaults = [r for r in viable if r.get("source") == "Default Attack" and r.get("slot") == slot]
    if not primary and defaults:
        primary = max(defaults, key=lambda r: (bool(moved and r["id"] == moved[3] and kept), _dps(r)))
    if not primary:
        primary = max((r for r in viable if not r.get("source")), key=_dps, default=None)
    raw = after["raw"]
    short = {k:dict(has=round(raw[k]), needed=round(raw["Req"+k])) for k in ("Str","Dex","Int")
             if k in raw and raw.get("Req"+k,0) > raw[k]}
    report = dict(rows=_rows(before["attacks"], after["attacks"]), supports=kept, rejected=rejected,
                  lost_offhand=worn if worn and not _offhand(root, slot) else None,
                  before=selected["name"] if selected else None, after=primary["name"] if primary else None,
                  short=short, changed=bool(primary and selected and _identity(primary) != _identity(selected)))
    if primary and selected:
        stats = dict(primary["stats"])
        # Keep actual deficits, even when PoB calculated the hypothetical attack with the bonus.
        for key in short:
            if stats.get(key, 0) < stats.get("Req"+key, 0):
                return None
            stats[key] = raw[key]
        root.find("Build").set("mainSocketGroup", str(primary["index"]))
        result.update(stats=stats, xml=ET.tostring(root, encoding="unicode"))
    return result, report


@functools.lru_cache(maxsize=4)
def _cached(xml, text, slot):
    before = _baseline(xml)
    if before and any(s["main"] for s in before.get("attacks", [])):
        return _trial(xml, text, slot, before)


def trial(xml, text, slot):
    try:
        with _lock:
            return _cached(xml, text, slot)
    except Exception:
        log.warning("PoB weapon details unavailable", exc_info=True)
        return None


def merge(calc, slot, trial):
    if not trial:
        return calc
    result, report = trial
    use_attack = bool(report["before"] and report["after"] and calc["dps_stat"] == "CombinedDPS")
    slots = []
    for s in calc["slots"]:
        if s["slot"] == slot:
            s = dict(s, weapon=report)
            if use_attack:
                s["stats"] = result["stats"]
        slots.append(s)
    return {**calc, "slots": slots, "without_barrage": None if use_attack else calc.get("without_barrage")}
