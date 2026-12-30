"""Local read-only receipt ledger. No game session, credentials or account names."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.merchant_learning import examples, item_profile, market_text
from app.overlay_state import overlay_hub

ORIGIN = "chrome-extension://ajjkppjacajmcnnldbibbpmopeaikpan"
PREFIX = "/api/overlay/merchant"
Text = Annotated[str, Field(max_length=180, pattern=r"^[^\x00-\x1f]*$")]
Stamp = Annotated[int, Field(gt=1600000000, le=4102444800)]


Status = Annotated[str, Field(pattern=r"^[a-z_]{1,24}$")]


EXTENSION_DIR = Path(__file__).resolve().parents[2] / "merchant-extension"
EXTENSION_FILES = ("manifest.json", "worker.js", "trade.js", "receipts.js", "identify.js",
                   "sync.html", "popup.html", "popup.js")
VERSION_PATTERN = r"^[0-9]{1,5}(?:\.[0-9]{1,5}){2,3}$"


def extension_package():
    """Only metadata from this installation. Never serve files or a remote update URL."""
    from app.updater import update_in_progress
    if update_in_progress():
        return None
    try:
        fingerprint = hashlib.sha256()
        for filename in EXTENSION_FILES:
            path = EXTENSION_DIR / filename
            if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 1024*1024:
                return None
            contents = path.read_bytes()
            if filename == "manifest.json":
                manifest = json.loads(contents)
                if (not isinstance(manifest,dict) or manifest.get("manifest_version") != 3
                        or manifest.get("background") != {"service_worker":"worker.js"}):
                    return None
                version = manifest.get("version")
                if not isinstance(version,str) or not re.fullmatch(VERSION_PATTERN,version):
                    return None
            fingerprint.update(hashlib.sha256(contents).digest())
        if not update_in_progress():
            return dict(version=version,revision=fingerprint.hexdigest())
    except (OSError,ValueError):
        return None


class Monitor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Status
    next: Stamp
    checked: Stamp | None = None
    blocked: Stamp | None = None
    version: str | None = Field(default=None, pattern=VERSION_PATTERN)
    revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    reload_failed: bool = False
    reloaded: Stamp | None = None
    history_error: Status | None = None
    listing_error: Status | None = None


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rarity: Literal["normal", "magic", "rare", "unique"]
    corrupted: bool
    mods: list[Text] = Field(max_length=20)
    implicit_mods: list[Text] | None = Field(default=None, max_length=20)
    rune_mods: list[Text] | None = Field(default=None, max_length=20)
    granted_skills: list[Text] | None = Field(default=None, max_length=20)
    level: int | None = Field(default=None, ge=1, le=100)
    sockets: int | None = Field(default=None, ge=0, le=12)
    rune_lines: int | None = Field(default=None, ge=0, le=20)
    stats: dict[Literal["pdps", "edps", "dps", "ar", "ev", "es", "aps", "block", "spirit", "ward"],
                Annotated[float, Field(gt=0, lt=1e9)]]

    def display_fields(self):
        groups = {k: getattr(self, k) for k in ("implicit_mods", "rune_mods", "granted_skills")
                  if getattr(self, k) is not None}
        return {"mods": self.mods + [line for group in groups.values() for line in group], **groups}


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,160}$")
    name: Text
    base: Text
    amount: int = Field(gt=0, le=10**9)
    currency: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    details: Details | None = None

    def display_fields(self, previous=None):
        if self.details:
            return self.details.display_fields()
        previous = previous or {}
        return {"mods": previous.get("mods", []),
                **{k: previous[k] for k in ("implicit_mods", "rune_mods", "granted_skills") if k in previous}}


class Listing(Item):
    indexed: Stamp


class Sale(Item):
    sold: Stamp
    visible: bool = False


def _same_item(full, sale):
    """The page title is localized separately from the account feed."""
    full = " ".join(full.casefold().split())
    name, base = sale["name"].casefold(), sale["base"].casefold()
    if full == " ".join(f"{name} {base}".split()):
        return True
    if not base:
        return False
    # In one language, never equate two differently named rare items.
    if name and full.isascii() == (name + base).isascii():
        return False
    canonical = (sale.get("profile") or {}).get("base") or market_text(base)
    return any(f" {label.casefold()} " in f" {full} " for label in (base, canonical) if label)


def reconcile_sales(sales):
    """A detailed receipt supersedes at most one line on the page, never another receipt."""
    if not any(s.get("visible") for s in sales.values()):
        return
    groups = {}
    for key, row in sales.items():
        stamp = (row["league"], row["sold"], row["amount"], row["currency"])
        pages, details = groups.setdefault(stamp, ([], []))
        (pages if row.get("visible") else details).append(key)
    for pages, details in groups.values():
        for key in pages:
            match = next((k for k in details if _same_item(sales[key]["name"], sales[k])), None)
            if match is not None:
                details.remove(match)
                sales[match].setdefault("page_receipt", key)
                del sales[key]


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    account: str = Field(pattern="^[a-f0-9]{64}$")
    league: Text = Field(min_length=1)
    listings: list[Listing] = Field(max_length=250)
    listing_total: int | None = Field(default=None, ge=0)
    listings_partial: bool | None = None
    listings_checked: bool = False
    sales: list[Sale] = Field(max_length=250)
    partial: bool = False
    history: bool = True
    history_partial: bool | None = None


def digest(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def receipt_history(data):
    """Project tentative links for display only. Never consume a listing or train on a guess."""
    from collections import defaultdict
    def key(row):
        name = " ".join((row.get("name", "") + " " + row.get("base", "")).casefold().split())
        return row["league"], name, row["currency"], row["amount"]

    offers = defaultdict(list)
    for period, row in data.get("offers", {}).items():
        if row.get("base"):
            offers[key(row)].append((period, row))
    sales = list(data.get("sales", {}).values())
    possible = defaultdict(list)
    for i, row in enumerate(sales):
        if row.get("elapsed") is not None:
            continue
        candidates = [(k, o) for k, o in offers.get(key(row), ())
                      if o["indexed"] <= row["sold"] and o["seen"] <= row["sold"] + 60
                      and o.get("first_seen", o["seen"]) <= row["sold"]
                      and (not row.get("profile") or not o.get("profile") or o["profile"] == row["profile"])]
        for k, o in candidates:
            possible[k].append((i, o, len(candidates)))
    projected = [{k: v for k, v in row.items() if k != "profile"} for row in sales]
    for matches in possible.values():
        i, offer, count = matches[0]
        if len(matches) == count == 1:
            projected[i].update(approximate_elapsed=sales[i]["sold"] - offer["indexed"],
                                first_seen=offer.get("first_seen", offer["seen"]),
                                prices=offer.get("prices", []), changed=bool(offer.get("changed")))
    from app.sale_outcome import classify
    now = time.time()
    for entry in projected:
        entry["outcome_24"] = classify(entry, now)[1]
    return projected


def price_history(previous, row, now):
    previous = previous or {}
    points = list(previous.get("prices", []))
    if previous and not points:
        points.append(dict(at=previous["seen"], amount=previous["amount"], currency=previous["currency"]))
    if not points or (points[-1]["amount"], points[-1]["currency"]) != (row.amount, row.currency):
        points.append(dict(at=now, amount=row.amount, currency=row.currency))
    return points[-12:]


class MerchantStore:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.monitor = None
        self.recheck_until = 0
        self.analysis = {}
        self.analysis_lock = threading.Lock()

    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            # Repair mixed-language 1.7 ledgers before displaying or counting them.
            # The next normal sync persists the repair atomically.
            reconcile_sales(data.get("sales", {}))
            return data
        except FileNotFoundError:
            return {}

    def write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def capture(self, league):
        # Serialize off-thread passes. A sync queued during startup must see the latest ledger.
        with self.analysis_lock:
            self._capture(league)

    def _capture(self, league):
        """Read the archive outside the ledger lock. Preserve intervening sales and unlinks."""
        from app.sale_ensemble import capture
        import sqlite3
        with self.lock:
            data = self.load()
        if not data.get("paired"):
            return
        todo = {(group,key):r for group in ("offers","sales") for key,r in data.get(group,{}).items()
                 if r.get("indexed") and r.get("league")==league
                and r.get("profile") and time.time()-r["indexed"] < 30*86400}
        try:
            from app import resale, price_training
            archive = price_training.collect(league,int(time.time()))
            # Recheck prior links too. A later sync can reveal a second identical item.
            for row in todo.values():
                if (row.get("anchor") or {}).get("source")=="appraisal":
                    row.pop("anchor")
            capture(list(todo.values()),overlay_hub.sale_history.evidence(),league,archive)
            reviews,results = resale.build(data,league,archive)
        except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):
            return
        with self.lock:
            latest = self.load()
            if not latest.get("paired") or latest.get("link")!=data.get("link"):
                return
            if latest.get("stash")==data.get("stash") and latest.get("synced")==data.get("synced"):
                self.analysis = dict(league=league,at=int(time.time()),stamp=(data.get("stash") or {}).get("at"),
                                     reviews=reviews,crafts=results)
            changed = False
            for (group,key),r in todo.items():
                dest = latest.get(group,{}).get(key)
                if (dest and dest.get("anchor") != r.get("anchor") and dest["indexed"]==r["indexed"]
                        and dest.get("profile")==r["profile"] and dest.get("changed")==r.get("changed")
                        and (not dest.get("anchor") or dest["anchor"].get("source")=="appraisal")):
                    if r.get("anchor"):
                        dest["anchor"] = r["anchor"]
                    else:
                        dest.pop("anchor",None)
                    changed = True
            for key,review in reviews.items():
                dest=latest.get("offers",{}).get(key)
                forecast = review.get("auto_forecast")
                if (forecast and not forecast.get("provisional") and dest and not dest.get("auto_forecast") and all(
                        dest.get(k) == data["offers"][key].get(k)
                        for k in ("indexed","amount","currency","profile","changed","gap","seen","missing"))
                        and not dest.get("missing")):
                    dest["auto_forecast"] = forecast
                    changed = True
                if (not dest or review["action"]=="stale" or not review.get("market")
                        or dest.get("seen")!=data["offers"][key]["seen"]):
                    continue
                # Preserve actual observation times. Never turn later checks into original anchors.
                snapshots=dest.setdefault("checks",[])
                stage=max(review["checkpoints"],default=0)
                if not snapshots or stage!=snapshots[-1]["stage"] or snapshots[-1]["changes"]!=review["changes"]:
                    snapshots.append({k:review.get(k) for k in ("at","observed","market","cheaper","count","changes","ask")}
                                     | dict(stage=stage))
                    dest["checks"]=snapshots[-12:]
                    changed=True
            if changed:
                self.write(latest)

    def feedback(self):
        with self.lock:
            data = self.load()
        from app.receipt_model import enrich
        return enrich(examples(data, int(time.time()))) if data.get("paired") else []

    def sync(self, key: str, batch: Batch | None, account: str | None = None):
        with self.lock:
            data = self.load()
            if not key or not secrets.compare_digest(data.get("link", ""), digest(key)):
                raise HTTPException(403)
            if account is not None and data.get("account", account) != account:
                raise HTTPException(409)
            if batch is None:
                return {"ready": True}
            if data.get("account", batch.account) != batch.account:
                raise HTTPException(409)
            now = int(time.time())
            if any(s.sold > now+300 for s in batch.sales) or any(r.indexed > now+300 for r in batch.listings):
                raise HTTPException(422)
            data["account"] = batch.account
            offers = data.setdefault("offers", {})
            sales = data.setdefault("sales", {})
            # Keep each observed index time separately, including the previous price period.
            by_item = {}
            for key, offer in offers.items():
                by_item.setdefault(key.split(":")[0], []).append((key, offer))
            before = len(sales)
            for row in sorted(batch.sales, key=lambda s: s.sold):
                ref = digest(batch.league + "\n" + row.id)
                receipt = ref + ":" + str(row.sold)
                if receipt in sales:
                    old = sales[receipt]
                    if row.details:
                        fields = row.details.display_fields()
                        grouped = len(fields) > 1 and not (old.get("profile") or {}).get("groups")
                        richer = len(fields["mods"]) > len(old.get("mods") or [])
                        if (not old.get("profile") or richer or grouped or
                                row.details.rune_lines is not None and "runes" not in old["profile"]):
                            old["profile"] = item_profile(row, old.get("profile")) or old.get("profile")
                        if richer or not old.get("mods") or grouped and len(fields["mods"]) >= len(old["mods"]):
                            old.update(fields)
                        for field in ("level", "sockets"):
                            if old.get(field) is None:
                                old[field] = getattr(row.details, field)
                    continue
                previous = [(k, o) for k, o in by_item.get(ref, []) if o["indexed"] <= row.sold
                            and o["seen"] <= row.sold + 60 and k in offers]
                offer = max((o for k, o in previous), key=lambda o: o["indexed"], default=None)
                start = offer["indexed"] if offer else None
                if start is not None:
                    for k, _ in previous:
                        offers.pop(k)
                profile = item_profile(row, (offer or {}).get("profile"))
                sales[receipt] = {**row.model_dump(exclude={"id", "details"}), "league": batch.league,
                                  "profile": profile,
                                  "indexed": start,
                                  **({"gap": True} if offer and offer.get("gap") else {}),
                                  **({"auto_forecast":offer["auto_forecast"]} if offer and offer.get("auto_forecast") else {}),
                                  **({"checks":offer["checks"]} if offer and offer.get("checks") else {}),
                                  **({"anchor":offer["anchor"]} if offer and offer.get("anchor") else {}),
                                  **row.display_fields(offer),
                                  "level": row.details.level if row.details else (offer or {}).get("level"),
                                  "sockets": row.details.sockets if row.details else (offer or {}).get("sockets"),
                                  "changed": bool(offer and (offer.get("changed") or
                                                   (offer["amount"], offer["currency"]) != (row.amount, row.currency))),
                                  **(dict(first_seen=offer.get("first_seen", offer["seen"]),
                                          prices=price_history(offer, row, row.sold)) if offer else {}),
                                  "elapsed": row.sold - start if start is not None else None}
            reconcile_sales(sales)
            added = len(sales) - before
            # A stale search window must not resurrect an already sold listing.
            last_sale = {}
            for receipt, sale in sales.items():
                ref = receipt.partition(":")[0]
                last_sale[ref] = max(last_sale.get(ref, 0), sale["sold"])
            # A previous completed sale of the exact item bounds the next listing.
            # Never infer a start from a missing search result or a name match.
            previous_sales = {}
            for receipt, sale in sorted(sales.items(), key=lambda pair: pair[1]["sold"]):
                if sale.get("visible"):
                    continue
                ref = receipt.partition(":")[0]
                if not sale.get("indexed") and ref in previous_sales:
                    sale["start_min"] = previous_sales[ref]
                previous_sales[ref] = sale["sold"]
            periods = {}
            for row in batch.listings:
                ref = digest(batch.league + "\n" + row.id)
                if last_sale.get(ref, 0) >= row.indexed:
                    continue
                if ref not in periods or periods[ref].indexed < row.indexed:
                    periods[ref] = row
            for ref, row in periods.items():
                period = ref + ":" + str(row.indexed)
                previous = offers.get(period)
                earlier = max((o for _, o in by_item.get(ref, []) if o["indexed"] < row.indexed),
                              key=lambda o: o["indexed"], default=None)
                prior = previous or earlier
                offers[period] = {
                    **({"anchor":previous["anchor"]} if previous and previous.get("anchor") else {}),
                    **({"auto_forecast":previous["auto_forecast"]} if previous and previous.get("auto_forecast") else {}),
                    **({"checks":previous["checks"]} if previous and previous.get("checks") else {}),
                    **({"gap": True, "continuous_since": now if previous.get("missing") else previous.get("continuous_since", now)}
                       if previous and (previous.get("gap") or previous.get("missing")) else {}),
                    "first_seen": (prior or {}).get("first_seen", (prior or {}).get("seen", now)),
                    "prices": price_history(prior, row, now),
                    "name": row.name, "base": row.base,
                    **row.display_fields(previous),
                    "league": batch.league, "profile": item_profile(row, (previous or {}).get("profile")),
                    "level": row.details.level if row.details else None,
                    "sockets": row.details.sockets if row.details else None,
                    "equipment": row.details.stats if row.details else {},
                    "changed": bool(prior and (prior.get("changed") or
                                    (prior["amount"], prior["currency"]) != (row.amount, row.currency))),
                    "indexed": row.indexed, "seen": now, "amount": row.amount, "currency": row.currency}
            if batch.listings or batch.listings_checked:
                # Only this batch was seen. Older offers may have expired or been removed.
                partial = batch.partial if batch.listings_partial is None else batch.listings_partial
                data["stash"] = {"league": batch.league, "at": now, "total": batch.listing_total,
                                 "partial": partial or (batch.listing_total or 0) > len(periods)
                                            or len(periods) < len(batch.listings),
                                 "periods": [ref + ":" + str(r.indexed) for ref, r in periods.items()]}
                if not data["stash"]["partial"] and batch.listings_checked:
                    present = set(data["stash"]["periods"])
                    for key, offer in offers.items():
                        # Legacy price-only periods carry no league. Keep them intact
                        # until their league-scoped item digest is observed again.
                        if offer.get("league") == batch.league and key not in present:
                            offer["missing"] = True
            if batch.history:
                partial = batch.partial if batch.history_partial is None else batch.history_partial
                data.update(synced=now, league=batch.league, history_partial=partial)
            data["paired"] = True
            data["partial"] = bool(data.get("history_partial") or (data.get("stash") or {}).get("partial"))
            data["sales"] = dict(sorted(sales.items(), key=lambda p: -p[1]["sold"])[:2000])
            data["offers"] = dict(sorted(offers.items(), key=lambda p: -p[1]["seen"])[:2000])
            self.write(data)
            return {"added": added}


store = MerchantStore(overlay_hub.sale_history.path.with_name("sale_history.merchant.json"))


def merchant_router(same_site):
    from fastapi import Depends
    local = [Depends(same_site)]
    router = APIRouter(prefix=PREFIX)

    @router.get("", dependencies=local)
    def summary(request: Request):
        guard_local(request)
        with store.lock:
            data = store.load()
            return {"linked": bool(data.get("link")), "paired": data.get("paired", False),
                    "synced": data.get("synced"), "listings_at": (data.get("stash") or {}).get("at"),
                    "monitor": store.monitor if data.get("paired") else None,
                    "history_partial": bool(data.get("history_partial")),
                    "listings_partial": bool((data.get("stash") or {}).get("partial")),
                    "league": data.get("league"), "partial": data.get("partial", False),
                    "sales": receipt_history(data)}

    @router.post("/recheck", dependencies=local)
    def recheck(request: Request):
        guard_local(request)
        with store.lock:
            if not store.load().get("paired"):
                raise HTTPException(409)
            store.recheck_until = time.time() + 150
        return {"queued": True}

    @router.post("/connect", dependencies=local)
    def connect(request: Request):
        guard_local(request)
        port = request.url.port or 8765
        if not 8765 <= port <= 8775:
            raise HTTPException(400)
        key = f"{port}." + secrets.token_urlsafe(24)
        with store.lock:
            data = store.load()
            store.monitor = None
            store.recheck_until = 0
            store.analysis = {}
            data["link"] = digest(key)
            data["paired"] = False
            store.write(data)
        from app.price_training import refresh
        refresh(forget=True)
        from app import model_registry
        model_registry.reset(overlay_hub.sale_history)
        return {"key": key}

    @router.delete("", dependencies=local)
    def disconnect(request: Request, erase: bool = False):
        guard_local(request)
        with store.lock:
            data = {} if erase else store.load()
            store.monitor = None
            store.recheck_until = 0
            store.analysis = {}
            data.pop("link", None)
            data.pop("paired", None)
            store.write(data)
        from app.price_training import refresh
        refresh(forget=True)
        from app import model_registry
        model_registry.reset(overlay_hub.sale_history)
        overlay_hub.publish("sale_history_changed", {})
        return {"ok": True}
    def extension_key(request):
        key = request.headers.get("x-poa-link", "")
        port = key.partition(".")[0]
        if (request.headers.get("origin") != ORIGIN or len(port) != 4 or not port.isdecimal()
                or not 8765 <= int(port) <= 8775 or request.headers.get("host") != f"127.0.0.1:{port}"):
            raise HTTPException(403)
        return key

    @router.post("/monitor")
    def monitor(request: Request, state: Monitor, background: BackgroundTasks):
        key = extension_key(request)
        with store.lock:
            data = store.load()
            if (not data.get("paired") or not secrets.compare_digest(data.get("link",""),digest(key))
                    or not data.get("account") or data["account"]!=request.headers.get("x-poa-account")):
                raise HTTPException(403)
            package = extension_package()
            store.monitor = dict(state.model_dump(exclude={"revision"}), received=int(time.time()),
                                 target=package["version"] if package else None,
                                 current=bool(package and state.version==package["version"]
                                              and state.revision==package["revision"]))
            league = (data.get("stash") or {}).get("league") or data.get("league")
            if league and time.time()-store.analysis.get("at",0)>900:
                background.add_task(store.capture,league)
            retry = store.recheck_until > time.time() and store.monitor["current"] and not state.blocked
            if retry:
                store.recheck_until = 0
        return {"ok": True, "extension": package, **({"recheck":True} if retry else {})}

    @router.post("/sync")
    def sync(request: Request, background: BackgroundTasks, batch: Batch | None = None):
        key = extension_key(request)
        result = store.sync(key, batch, request.headers.get("x-poa-account"))
        if batch is not None:
            if batch.listings or result.get("added"):
                background.add_task(store.capture,batch.league)
            if result.get("added"):
                from app.price_training import refresh
                refresh()
            overlay_hub.publish("sale_history_changed", {})
        return result

    return router


def guard_local(request: Request):
    host = request.headers.get("host", "").lower()
    if host.split(":")[0] not in ("localhost", "127.0.0.1", "testserver"):
        raise HTTPException(403)
    if request.headers.get("origin", "http://" + host) != "http://" + host:
        raise HTTPException(403)
