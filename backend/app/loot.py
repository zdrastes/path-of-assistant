"""Views of the local merchant ledger and a separate, opt-in NeverSink filter."""
from collections import Counter
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
import time

from app import poe2brain, market_journal, neversink

FILTER_NAME = "Path of Assistant - Adaptive.filter"
BASE = re.compile(r"[A-Za-z0-9 '’()-]{2,85}")
GENERATE = threading.Lock()
last_error = None
LOCK = threading.Lock()
DAY = 86400
_refresh_lock = threading.Lock()
_refresh_worker = None
_requested = None


def request_refresh(dashboard):
    """Coalesce bursts from PoB, purchases and quote updates off the request path."""
    global _requested, _refresh_worker
    with _refresh_lock:
        _requested = dashboard
        if _refresh_worker is None:
            _refresh_worker = threading.Thread(target=_refresh, name="filter-refresh", daemon=True)
            _refresh_worker.start()
        return _refresh_worker


def _refresh():
    global _requested, _refresh_worker
    while True:
        time.sleep(.15)
        with _refresh_lock:
            dashboard, _requested = _requested, None
        try:
            update(dashboard, background=True)
        except Exception:
            logging.getLogger(__name__).debug("Adaptive filter refresh postponed", exc_info=True)
        with _refresh_lock:
            if _requested is None:
                _refresh_worker = None
                return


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
    from app.merchant_learning import market_text
    snapshot = data.get("stash") or {}
    league = snapshot.get("league") or data.get("league")
    offers = data.get("offers", {})
    stamp = snapshot.get("at")
    if not stamp:
        stamp = max((o["seen"] for o in offers.values() if league and o.get("league") == league), default=None)
    keys = snapshot.get("periods", list(offers))
    result = []
    present = {key.partition(":")[0] for key in keys}
    absent = {key.partition(":")[0] for key,o in offers.items()
              if o.get("league")==league and o.get("missing") and key.partition(":")[0] not in present}
    from app.listing_priority import current
    for key in current(data,keys,league):
        o = offers.get(key)
        if not o or not league or o.get("league") != league or o["seen"] != stamp:
            continue
        profile = o.get("profile") or {}
        result.append(dict(name=o.get("name") or profile.get("unique") or "",
                           level=o.get("level"), sockets=o.get("sockets"), equipment=o.get("equipment") or {},
                           marketBase=market_text(o.get("base") or ""),
                           marketMods=[market_text(s, True) for s in o.get("mods") or []],
                           base=o.get("base") or profile.get("base") or "", mods=o.get("mods") or [],
                           league=league, rarity=profile.get("rarity"), corrupted=profile.get("corrupted"),
                           first_seen=o.get("first_seen"), prices=o.get("prices", []),
                           review=data.get("reviews",{}).get(key), checks=o.get("checks",[]),
                           indexed=o["indexed"], amount=o["amount"], currency=o["currency"]))
    return dict(league=league, paired=bool(data.get("paired")), at=stamp, items=result, total=snapshot.get("total"),
                absent=len(absent), stale=not stamp or not 0 <= now-stamp <= 1800, partial=snapshot.get("partial", True))


def _market_signal(sale):
    market = sale.get("market") or {}
    quality = market.get("reliability") or {}
    outlook = sale.get("outlook") or {}
    group = outlook.get("group") or []
    if (market.get("error") or sale.get("decision") == "skip"
            or any(quality.get(k, True) for k in ("low_confidence", "partial", "mixed_currency"))
            or len(group) < 4 or group[1] not in ("Normal", "Magic", "Rare") or group[2] or group[3]
            or outlook.get("sample", 0) < 5):
        return None
    key = outlook.get("pick") or "market"
    tier = (outlook.get("tiers") or {}).get(key) or {}
    quote = (market.get("plans") or {}).get(key) or {}
    rates = outlook.get("rates") or {}
    unit = quote.get("currency")
    # Use the rates at appraisal time. Never assume a cross-rate.
    rate = 1 if unit == "regal" else rates.get(unit)
    floor = 1 if unit == "regal" else rates.get("regal")
    if not rate or not floor or not quote.get("amount") or tier.get("chance") == "low":
        return None
    value = quote["amount"] * rate / floor
    if value >= 1:
        return value, tier.get("chance") == "high"


def highlights(build, guide, data, history, league, now):
    allowed = {n.casefold(): n for n in poe2brain.bases() if BASE.fullmatch(n)}

    def exact(name):
        return allowed.get((name or "").strip().casefold())

    equipped = (build.get("variants") or [{}])[0].get("items") or []
    hero = {exact(i.get("base_type")) for i in equipped} - {None}
    level = int(build.get("level") or 0)
    targets = set()
    stages = (guide or {}).get("stages") or []
    if stages:
        stage = stages[min(guide.get("stage") or 0, len(stages)-1)]
        for entries in stage.get("slots", {}).values():
            for e in entries:
                levels = e.get("levels")
                if levels and level and not levels[0] <= level <= levels[1]:
                    continue
                if not e.get("unique") and (base := exact(e.get("base"))):
                    targets.add(base)
    sold, fast = Counter(), Counter()
    for row in data.get("sales", {}).values():
        if not league or row.get("league") != league or not 0 <= now-row["sold"] <= 7*DAY:
            continue
        base = exact(row.get("base"))
        if not base and row.get("visible"):
            parts = row["name"].split()
            base = next((name for i in range(len(parts)) if (name := exact(" ".join(parts[i:])))), None)
        if base:
            sold[base] += 1
            if row.get("elapsed") is not None and 0 <= row["elapsed"] <= DAY:
                fast[base] += 1
    craft = {name for base in market_journal.profitable_bases(league, now) if (name := exact(base))}
    liquid = {b for b, count in fast.items() if count >= 2}
    prices, seen = {}, set()
    for record in sorted(history, key=lambda r: r["at"], reverse=True):
        sale = record["sale"]
        age = now-record["at"]
        if not league or not 0 <= age <= 6*3600 or (sale.get("market") or {}).get("league") != league:
            continue
        base = exact(record.get("roll_base")) or exact(record.get("base"))
        if not base:
            continue
        if (sale.get("margin") or 0) > 0:
            craft.add(base)
        if age <= 3600 and base not in seen:
            seen.add(base)
            signal = _market_signal(sale)
            if signal:
                prices[base] = signal[0]
                if signal[1]:
                    liquid.add(base)
    windows = {r["base"]: r["window"] for r in market_journal.recipes(league, now)
               if r.get("window") and r["base"] in craft and r.get("rarity") == "normal"}
    return dict(**({"windows": windows} if windows else {}),
                craft=sorted(craft)[:12], liquid=sorted(liquid)[:12],
                sold=[name for name,n in sold.most_common(12) if n >= 2],
                market=sorted(prices, key=prices.get, reverse=True)[:12],
                guide=sorted(targets)[:24], hero=sorted(hero)[:24])


COLORS = dict(craft="193 135 255", liquid="84 238 163", sold="255 201 86",
              market="255 146 92", guide="255 147 203", hero="108 204 255")


def render_filter(groups, strictness="Semi-Strict", level=0):
    source, digest = neversink.source(strictness)
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Unexpected filter version")
    lines = [f"# Path of Assistant | NeverSink {strictness} | local highlights"]
    seen = set()
    for base, window in groups.get("windows", {}).items():
        low, high = window["low"], window["high"]
        if (base not in poe2brain.bases() or not BASE.fullmatch(base)
                or type(low) is not int or type(high) is not int or not 1 <= low <= high <= 100):
            raise ValueError("Invalid craft window")
        lines.extend(["", "Show # optimal craft level", '    BaseType == "' + base + '"',
                      "    Rarity Normal", "    Corrupted False",
                      f"    ItemLevel >= {low}", f"    ItemLevel <= {high}",
                      "    SetBorderColor 100 255 245 255", "    SetFontSize 45"])
    for key, rgb in {"route":"255 247 164", **COLORS}.items():
        for base in groups.get(key, []):
            if base not in poe2brain.bases() or not BASE.fullmatch(base):
                raise ValueError("Invalid base")
            if base in seen:
                continue
            seen.add(base)
            lines.extend(["", "Show # " + key, '    BaseType == "' + base + '"',
                          "    Rarity Normal Magic Rare"])
            if key == "hero" and level > 8:
                lines.append(f"    ItemLevel >= {min(82, int(level) - 8)}")
            lines.extend(["    SetBorderColor " + rgb + " 255", "    SetFontSize 42"])
    body = ("\n".join(lines)+"\n\n").encode() + raw.removeprefix(b"\xef\xbb\xbf")
    return b"# POA-SHA256 " + hashlib.sha256(body).hexdigest().encode() + b"\n" + body


def _replace(path, payload, *, check=False, previous=None):
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        file = Path(temp) / "new.tmp"
        file.write_bytes(payload)
        if check:
            if previous is None:
                # Atomic create only. Never clobber a file created while rendering.
                if os.name == "nt":
                    file.rename(path)  # Windows rename fails when the target exists.
                else:
                    os.link(file, path)
                return
            if path.is_symlink() or not path.is_file() or path.read_bytes() != previous:
                raise FileExistsError("Concurrent edit")
        file.replace(path)


def save_filter(groups, strictness="Semi-Strict", level=0):
    folder = game_folder()
    if not folder.is_dir():
        raise FileNotFoundError("Game directory unavailable")
    path = folder / FILTER_NAME
    payload = render_filter(groups, strictness, level)
    if len(payload) > 1_000_000:
        raise ValueError("Filter exceeds watcher limit")
    with LOCK:
        previous = None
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
            _replace(poe2brain.DATA / "previous-adaptive.filter", previous)
        _replace(path, payload, check=True, previous=previous)


def settings():
    try:
        config = json.loads((poe2brain.DATA / "adaptive.json").read_text(encoding="utf-8"))
        if isinstance(config, dict) and config.get("strictness") in neversink.LEVELS:
            return config["strictness"], config.get("automatic") is True
    except (OSError, ValueError):
        pass
    return "Semi-Strict", False


def status():
    strictness, automatic = settings()
    path = game_folder() / FILTER_NAME
    installed = path.is_file()
    return dict(strictness=strictness, automatic=automatic, filter_name=FILTER_NAME,
                levels=neversink.LEVELS, available=[s for s in neversink.LEVELS if neversink.source(s)[0].is_file()],
                installed=installed, modified=path.stat().st_mtime if installed else None,
                filter_error=last_error)


def update(dashboard, options=None, *, background=False):
    """Serialise generation and option changes, including across both app windows."""
    global last_error
    with GENERATE:
        strictness, automatic = settings()
        previous, was_auto = strictness, automatic
        if background and not automatic:
            return
        if options is not None:
            strictness, automatic = options
        if strictness not in neversink.LEVELS:
            raise ValueError("Unknown strictness")
        config = json.dumps(dict(strictness=strictness, automatic=automatic)).encode()
        # Stopping the timer must work even when a template is missing or the file was edited.
        if options and not automatic and was_auto:
            paused = json.dumps(dict(strictness=previous, automatic=False)).encode()
            _replace(poe2brain.DATA / "adaptive.json", paused)
        try:
            view = dashboard()
            if not view["brain"] or strictness not in view["available"]:
                raise ValueError("Missing filter data")
            save_filter(view["groups"], strictness, view["level"])
            if options:
                _replace(poe2brain.DATA / "adaptive.json", config)
        except FileExistsError:
            last_error = "edited"
            raise
        except (ValueError, OSError):
            last_error = "folder"
            raise
        last_error = None
        return {**view, **status()}
