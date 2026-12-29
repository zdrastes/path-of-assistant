"""Views of the local merchant ledger and a separate, opt-in NeverSink filter."""
from collections import Counter
import hashlib
import os
from pathlib import Path
import re
import tempfile
import threading
import time

from app import poe2brain, market_journal

FILTER_NAME = "Path of Assistant - Semi-Strict.filter"
LOCK = threading.Lock()
DAY = 86400


def game_folder():
    docs = Path.home() / "Documents"
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            docs = Path(buf.value)
    return docs / "My Games" / "Path of Exile 2"


def listings(data, now):
    """Project only one snapshot. Do not treat unseen items as sold or mix leagues."""
    snapshot = data.get("stash") or {}
    league = snapshot.get("league") or data.get("league")
    offers = data.get("offers", {})
    stamp = snapshot.get("at")
    if not stamp:
        stamp = max((o["seen"] for o in offers.values() if league and o.get("league") == league), default=None)
    keys = snapshot.get("periods", list(offers))
    result = []
    for key in dict.fromkeys(keys):
        o = offers.get(key)
        if not o or not league or o.get("league") != league or o["seen"] != stamp:
            continue
        profile = o.get("profile") or {}
        result.append(dict(name=o.get("name") or profile.get("unique") or "",
                           base=o.get("base") or profile.get("base") or "", mods=o.get("mods") or [],
                           indexed=o["indexed"], amount=o["amount"], currency=o["currency"]))
    return dict(league=league, paired=bool(data.get("paired")), at=stamp, items=result,
                stale=not stamp or now-stamp > 1800, partial=snapshot.get("partial", True))


def highlights(build, guide, data, history, league, now):
    allowed = {n.casefold(): n for n in poe2brain.bases() if re.fullmatch(r"[A-Za-z0-9 '’()-]{2,85}", n)}
    def exact(name):
        return allowed.get((name or "").strip().casefold())

    equipped = (build.get("variants") or [{}])[0].get("items") or []
    hero = {exact(i.get("base_type")) for i in equipped}
    stages = (guide or {}).get("stages") or []
    if stages:
        stage = stages[min(guide.get("stage") or 0, len(stages)-1)]
        for entries in stage.get("slots", {}).values():
            hero.update(exact(e.get("base")) for e in entries if not e.get("unique"))
    hero.discard(None)
    sold = Counter()
    for row in data.get("sales", {}).values():
        if row.get("league") != league or not 0 <= now-row["sold"] <= 7*DAY:
            continue
        base = exact(row.get("base"))
        if not base and row.get("visible"):
            # A page receipt may have only a full name. Match the longest exact base suffix.
            parts = row["name"].split()
            base = next((name for i in range(len(parts)) if (name := exact(" ".join(parts[i:])))), None)
        if base:
            sold[base] += 1
    craft = {name for base in market_journal.profitable_bases(league, now) if (name := exact(base))}
    for record in history:
        sale = record["sale"]
        if (0 <= now-record["at"] <= 6*3600 and (sale.get("market") or {}).get("league") == league
                and (sale.get("margin") or 0) > 0):
            base = exact(record.get("roll_base") or record.get("base"))
            if base:
                craft.add(base)
    return dict(craft=sorted(craft)[:12], sold=[name for name,n in sold.most_common(12) if n >= 2],
                hero=sorted(hero)[:24])


def render_filter(groups):
    raw = poe2brain.FILTER.read_bytes()
    if hashlib.sha256(raw).hexdigest() != poe2brain.FILTER_SHA:
        raise ValueError("Unexpected filter version")
    lines = ["# Path of Assistant | NeverSink Semi-Strict | local highlights"]
    seen = set()
    for key, rgb in (("craft", "193 135 255"), ("sold", "255 201 86"), ("hero", "108 204 255")):
        bases = [b for b in groups[key] if b not in seen]
        for base in bases:
            if base not in poe2brain.bases() or not re.fullmatch(r"[A-Za-z0-9 '’()-]{2,85}", base):
                raise ValueError("Invalid base")
            seen.add(base)
            lines.extend(["", "Show # " + key, '    BaseType == "' + base + '"',
                          "    Rarity Normal Magic Rare", "    SetBorderColor " + rgb + " 255",
                          "    SetFontSize 42"])
    body = ("\n".join(lines)+"\n\n").encode() + raw.removeprefix(b"\xef\xbb\xbf")
    return b"# POA-SHA256 " + hashlib.sha256(body).hexdigest().encode() + b"\n" + body


def save_filter(groups):
    folder = game_folder()
    if not folder.is_dir():
        raise FileNotFoundError("Game directory unavailable")
    path = folder / FILTER_NAME
    payload = render_filter(groups)
    with LOCK:
        if path.is_symlink():
            raise FileExistsError("Custom file")
        if path.exists():
            if path.stat().st_size > 1_000_000:
                raise FileExistsError("Custom file")
            previous = path.read_bytes()
            if payload == previous:
                return
            header, _, body = previous.partition(b"\n")
            if header != b"# POA-SHA256 " + hashlib.sha256(body).hexdigest().encode():
                raise FileExistsError("Custom file")
            backup = poe2brain.DATA / ("previous-" + hashlib.sha256(previous).hexdigest()[:16] + ".filter")
            if not backup.exists():
                with backup.open("xb") as stream:
                    stream.write(previous)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            file = Path(temp) / "filter.tmp"
            file.write_bytes(payload)
            file.replace(path)
