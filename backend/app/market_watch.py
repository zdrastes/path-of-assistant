"""Short-lived, local observation of a query. A missing listing never confirms a sale."""
import asyncio
import hashlib
import logging
import secrets
import time
from collections import OrderedDict
from threading import RLock

from pydantic import BaseModel, Field

from app.tools import trade_price

_lock = RLock()
_windows = OrderedDict()
_watches = {}
_salt = secrets.token_bytes(16)


class Follow(BaseModel):
    token: str = Field(max_length=48)
    enable: bool


def delta(before, after):
    common = before.keys() & after.keys()
    return dict(added=len(after.keys()-common), gone=len(before.keys()-common),
                changed=sum(before[k] != after[k] for k in common),
                cheaper=sum(before[k][0] == after[k][0] and before[k][1] > after[k][1] for k in common))


def _rarity(item):
    # The trade feed can carry an explicit rarity instead of a numeric frame.
    name = item.get("rarity")
    named = name.strip().casefold() if isinstance(name, str) else None
    frame = item.get("frameType")
    if frame in ("0", "1", "2"):
        frame = int(frame)
    names = ("normal", "magic", "rare")
    if type(frame) is int and frame in (0, 1, 2):
        return names[frame] if not named or named == names[frame] else None
    return named if frame is None and named in names else None


def capture(link, items, total, partial, stamp):
    """Keep anonymous identity and item stats in RAM only. The shared disk cache never gets these."""
    key = link.get("url")
    if not key or partial or (not items and total):
        return
    ids, trials, offers = {}, [], []
    for row in items:
        if not isinstance(row, dict):
            continue
        item = row.get("item") or {}
        listing_info = row.get("listing") or {}
        if not isinstance(item,dict) or not isinstance(listing_info,dict):
            continue
        price = listing_info.get("price") or {}
        if not isinstance(price,dict):
            continue
        unit, amount = price.get("currency"), price.get("amount")
        try:
            amount = float(amount) if type(amount) in (str,int,float) else 0
        except (ValueError, OverflowError):
            continue
        if not isinstance(unit,str) or not 0 < amount < 1e10:
            continue
        uid = item.get("id") or row.get("id")
        if uid:
            ids[hashlib.blake2s(str(uid).encode(), key=_salt, digest_size=16).digest()] = (unit,amount)
        account = listing_info.get("account")
        seller = account.get("name") if isinstance(account,dict) else None
        rarity = _rarity(item)
        if (isinstance(item.get("id"),str) and item["id"] and isinstance(seller, str) and seller.strip() and rarity
                and isinstance(item.get("baseType"),str) and item["baseType"] and item.get("identified") is not False
                and (rarity != "normal" or isinstance(item.get("sockets"),list)) and not any(
                    item.get(k) for k in ("corrupted","mirrored","unidentified","fracturedMods","desecratedMods","runeMods","enchantMods","craftedMods","sanctified","mutated"))):
            from app.functional_peers import listing
            from app.item_equipment import offer_measures
            def lines(field):
                values = item.get(field) or []
                if not isinstance(values,list):
                    raise ValueError("invalid modifiers")
                result = [x if isinstance(x,str) else x.get("description") if isinstance(x,dict) else None
                          for x in values]
                if not all(isinstance(x,str) and x for x in result):
                    raise ValueError("invalid modifier")
                return sorted(result)
            try:
                offers.append(dict(ref=hashlib.sha256((str(link.get("league"))+"\n"+item["id"]).encode()).hexdigest(),
                    seller=hashlib.blake2s(seller.strip().casefold().encode(),key=_salt,digest_size=16).digest(),
                    account_tag=hashlib.sha256(("poa-merchant:"+seller.strip()).encode()).hexdigest(),
                    name=item.get("name"),base=item["baseType"],rarity=rarity,
                    level=item.get("ilvl"),mods=lines("explicitMods"),
                    implicit=lines("implicitMods"),quality=[p.get("values") for p in item.get("properties") or [] if isinstance(p,dict) and p.get("type")==6],traits=listing(item) or [],
                    sockets=len(item.get("sockets") or []),equipment=offer_measures(item) or {},
                    rolls=trade_price._offer_rolls(item),currency=unit,amount=amount))
            except (TypeError,ValueError,AttributeError,KeyError,OverflowError):
                continue  # One malformed peer does not discard the entire completed window.
        if (item.get("frameType") == 2 and item.get("identified") is not False and
                not any(item.get(k) for k in ("corrupted","mirrored","unidentified","desecratedMods"))):
            fields = ("baseType","name","implicitMods","explicitMods","fracturedMods","runeMods","properties")
            trials.append(dict(item={k:item.get(k) for k in fields}, currency=unit, amount=amount))
    if total and not ids and not trials:
        return
    with _lock:
        old = _windows.get(key, {})
        changes = None
        valid = len(ids) == len(items) and len(items) <= total
        if valid and old.get("valid") and 0 < stamp-old["at"] <= 86400:
            changes = dict(**delta(old["ids"], ids), seconds=int(stamp-old["at"]),
                           sampled=total>len(ids) or old["sampled"])
        _windows[key] = dict(ids=ids, valid=valid, sampled=total>len(ids), at=stamp, trials=trials, offers=offers,
                             total=total, changes=changes, league=link.get("league"))
        _windows.move_to_end(key)
        while len(_windows)>160:
            _windows.popitem(last=False)


def recent(league, now):
    with _lock:
        return [(url, w["at"], w.get("offers", [])) for url,w in reversed(_windows.items())
                if w["league"] == league and 0 <= now-w["at"] <= 900][:24]


def trials(raw):
    with _lock:
        window = _windows.get(raw.get("url"), {})
        return window.get("trials", []) if window.get("at") == raw.get("observed_at") else []


def describe(raw):
    with _lock:
        w = _windows.get(raw.get("url"))
        if w and w["at"] == raw.get("observed_at"):
            return w["changes"]


def follow(req):
    from app.price_desk import _sessions
    if not req.enable:
        _watches.pop(req.token, None)
        return {"ok": True}
    stamp, ctx = _sessions.get(req.token, (0,None))
    if not ctx or time.monotonic()-stamp>1800:
        return {"error":"expired"}
    if not trade_price.price_check_enabled() or not ctx.get("watch"):
        return {"error":"unavailable"}
    if len(_watches)>=6 and req.token not in _watches:
        return {"error":"full"}
    spec, url = ctx["watch"]
    now = time.time()
    _watches[req.token] = dict(spec=spec, url=url, name=ctx.get("base") or spec.get("item_name") or spec.get("category"),
                               due=now+1200, end=now+86400)
    return {"ok":True}


def status(league):
    rows = []
    with _lock:
        for token, job in list(_watches.items()):
            if job["end"]<=time.time() or job["spec"].get("league") != league:
                continue
            w = _windows.get(job["url"], {})
            rows.append(dict(token=token, name=job["name"], due=job["due"], at=w.get("at"),
                             count=w.get("total"), changes=w.get("changes"), error=job.get("error")))
    return rows


async def run():
    while True:
        await asyncio.sleep(60)
        now = time.time()
        for key in list(_watches):
            if _watches[key]["end"] <= now:
                del _watches[key]
        if not trade_price.price_check_enabled() or trade_price._lock.locked():
            continue
        job = min(_watches.values(),key=lambda j:j["due"],default=None)
        if not job or job["due"]>now:
            try:
                from app import market_backfill, merchant
                await market_backfill.tick(merchant.store)
            except Exception:
                logging.getLogger(__name__).debug("Background market catalogue unavailable")
            continue
        job["due"] = now+1200
        try:
            from app.trade_queue import background
            token = background.set(True)
            try:
                raw = await trade_price.price_check(job["spec"])
            finally:
                background.reset(token)
            job["error"] = raw.get("error") or ("partial" if raw.get("partial_limit") else None)
            if raw.get("url") and not job["error"]:
                job["url"] = raw["url"]
            job["due"] = max(job["due"], now+(raw.get("retry_after_seconds") or 0))
            if not job["error"]:
                from app import craft_cache, sale_market
                rates = await sale_market.rates_for(job["spec"]["league"])
                await asyncio.to_thread(craft_cache.remember, job["spec"], raw, rates)
        except Exception:
            job["error"] = "unavailable"
            logging.getLogger(__name__).debug("Watch unavailable")
