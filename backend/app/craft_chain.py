"""One opt-in local journal per item, independent of mutable name and rolls."""
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
import sqlite3
import time
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app import poe2brain, receipt_model
from app.economy_details import signature

Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,96}$")]
Text = Annotated[str, Field(min_length=1, max_length=400)]
Money = Annotated[float, Field(ge=0, lt=1e12, allow_inf_nan=False)]


class Source(BaseModel):
    base: Text
    level: int | None = Field(default=None, ge=1, le=100)
    rarity: Text
    mods: list[Text] = Field(max_length=40)
    sockets: int | None = Field(default=None, ge=0, le=20)
    implicit: list[Text] | None = Field(default=None, max_length=20)
    runes: list[Text] | None = Field(default=None, max_length=20)
    name: str | None = Field(default=None, max_length=240)
    signature: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    budget_key: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Option(BaseModel):
    material: Text
    ex: Money | None = None


class Change(BaseModel):
    id: Key
    action: Literal["start","observe","confirm","dismiss","sale"]
    chain: Key | None = None
    version: int | None = Field(default=None, ge=0)
    source: Source | None = None
    estimate: Money | None = None
    purchase: Money | None = None
    covered: bool = False
    options: list[Option] = Field(default_factory=list, max_length=250)
    recommended: Text | None = None
    material: Text | None = None
    ex: Money | None = None
    receipt: Text | None = None


def _snapshot(req):
    if not req.source:
        raise ValueError("source")
    return dict(source=req.source.model_dump(), current=req.estimate,
                options=[o.model_dump() for o in req.options], recommended=req.recommended)


def _same_base(a,b):
    return a["base"].casefold()==b["base"].casefold() and a.get("level")==b.get("level")


def _rolls(src):
    return Counter(" ".join(line.casefold().split()) for line in src["mods"])


def _propose(chain, after, peers):
    before = chain["source"]
    old,new = _rolls(before),_rolls(after)
    plus,minus = sum((new-old).values()),sum((old-new).values())
    previous,current = before["rarity"].lower(),after["rarity"].lower()
    shape = (previous,current,plus,minus)
    if (previous==current and old==new and before.get("sockets")==after.get("sockets")
            and before.get("signature")==after.get("signature") and before.get("implicit")==after.get("implicit")
            and before.get("runes")==after.get("runes") and before.get("name")==after.get("name")):
        return None
    unit = {("normal","magic",1,0):"transmute", ("magic","magic",1,0):"aug",
            ("magic","rare",1,0):"regal", ("rare","rare",1,0):"exalted",
            ("rare","rare",1,1):"chaos", ("rare","rare",0,1):"annul",
            ("normal","rare",4,0):"alch"}.get(shape)
    def compatible(name):
        return unit and (name==unit or unit in name.lower() or
            (unit=="transmute" and "transmutation" in name) or
            (previous=="magic" and current=="rare" and "essence" in name))
    options = [o for o in chain["options"] if compatible(o["material"])]
    materials = list(dict.fromkeys(o["material"] for o in options or chain["options"]))
    intact = (before.get("level") and before.get("sockets") is not None
              and before["sockets"]==after.get("sockets") and before.get("implicit") is not None
              and before["implicit"]==after.get("implicit") and before.get("name")
              and before.get("runes")==after.get("runes")
              and before["name"]==after.get("name") and sum((old&new).values())>=2)
    if not intact or peers!=1:
        return dict(reason="identity", materials=materials)
    if not unit:
        return dict(reason="multiple", materials=materials)
    if (unit!="exalted" or len(options)!=1 or options[0]["material"]!=chain["recommended"]
            or "+" in options[0]["material"]):
        return dict(reason="ambiguous", materials=materials)
    if not options[0]["ex"]:
        return dict(reason="price", materials=materials)
    return dict(auto=options[0])


def _change(chains, req, now, gaps):
    if req.action=="start":
        snap = _snapshot(req)
        chains[req.id] = dict(id=req.id,base=req.source.base,version=1,at=now,start=req.source.model_dump(),
                              covered=req.covered,purchase=req.purchase,estimate=req.estimate,steps=[],pending=None,sale=None,**snap)
        return
    c = chains.get(req.chain)
    if not c or c["version"]!=req.version or c["sale"]:
        raise ValueError("stale")
    if req.action=="observe" and c["pending"]:
        raise ValueError("pending")
    c["version"] += 1
    if req.action=="dismiss":
        c["pending"] = None
        return
    if req.action=="confirm" and c["pending"]:
        pending = c["pending"]
        if req.source and req.source.model_dump()!=pending["source"]:
            raise ValueError("stale")
        snap = {k:pending[k] for k in ("source","current","options","recommended")}
        now = pending["at"]
    else:
        snap = _snapshot(req)
    if not _same_base(c["source"],snap["source"]):
        raise ValueError("base")
    peers = sum(not other["sale"] and _same_base(other["source"],c["source"]) for other in chains.values())
    proposal = _propose(c,snap["source"],peers)
    if not proposal:
        if req.action=="confirm":
            raise ValueError("unchanged")
        c.update(snap,pending=None,last=now)
        return
    if req.action=="observe" and "auto" in proposal:
        # A suggested orb is not evidence of payment. Require one unclaimed
        # outflow between this item's observations, with no competing chain.
        since = c.get("last",c["at"])
        used = {s.get("gap") for other in chains.values() for s in other["steps"]}
        candidates = [g for g in gaps if since<=g["start"]<g["at"]<=now and g["amount"]]
        if (len(candidates)==1 and candidates[0]["currency"]=="exalted"
                and candidates[0]["amount"]==1 and not candidates[0]["shares"]
                and candidates[0]["id"] not in used and proposal["auto"]["ex"]==1
                and sum(not x["sale"] for x in chains.values())==1):
            proposal["auto"].update(gap=candidates[0]["id"])
            now = candidates[0]["at"]
        else:
            proposal = dict(reason="ambiguous",materials=["exalted"])
    if req.action=="observe" and "auto" not in proposal:
        c["pending"] = dict(**proposal,**snap,at=now)
        return
    operation = proposal["auto"] if req.action=="observe" else dict(material=req.material,ex=req.ex)
    if req.action=="confirm" and req.material!="exalted" and not any(
            o["material"]==req.material and o["ex"]==req.ex for o in c["options"]):
        operation["material"] = "manual"
    if not operation.get("material") or not operation.get("ex"):
        raise ValueError("cost")
    c["steps"].append(dict(id=req.id,at=now,before=c["source"],after=snap["source"],
                           before_ex=c["current"],after_ex=snap["current"],
                           covered=req.covered,auto=req.action=="observe",**operation))
    c.update(snap,pending=None,last=now)


def _matches(c, sale, manual):
    src = c["source"]
    stamp = c["steps"][-1]["at"] if c["steps"] else c["at"]
    if sale["sold"]<stamp or sale.get("indexed") and sale["indexed"]<stamp:
        return False
    profile = sale.get("profile") or {}
    base = profile.get("base") or sale.get("base") or ""
    if base.casefold()!=c["base"].casefold() or sale.get("level") and sale["level"]!=src["level"]:
        return False
    if profile.get("rarity") and profile["rarity"].casefold()!=src["rarity"].casefold():
        return False
    sig = signature(profile.get("groups"),(profile.get("rolls") or {}).get("sockets",sale.get("sockets")))
    if sig and src.get("signature") and src["signature"]!=sig:
        return False
    return manual or bool(sale.get("indexed") and not sale.get("gap") and sale.get("level")
                          and src.get("signature") and sig)


def _close(chains, sales, req):
    used = {c["sale"]["id"] for c in chains.values() if c["sale"]}
    pairs = []
    if req and req.action=="sale":
        c = chains.get(req.chain)
        sale = sales.get(req.receipt)
        if (not c or c["version"]!=req.version or c["pending"] or c["sale"] or not sale
                or req.receipt in used or not _matches(c,sale,True)):
            raise ValueError("receipt")
        pairs.append((c,req.receipt))
        used.add(req.receipt)
    links = defaultdict(list)
    uncertain = set()
    for c in chains.values():
        if c["sale"] or pairs and c is pairs[0][0]:
            continue
        for key,row in sales.items():
            if key in used:
                continue
            if c["pending"]:
                # Another open journal could still claim the same sale after a manual correction.
                if _matches(c,row,True) or _matches({**c,"source":c["pending"]["source"]},row,True):
                    uncertain.add(key)
            elif _matches(c,row,False):
                links[c["id"]].append(key)
            elif not c["source"].get("signature") and _matches(c,row,True):
                uncertain.add(key)
    counts = Counter(k for keys in links.values() for k in keys)
    for cid,keys in links.items():
        if len(keys)==1 and counts[keys[0]]==1 and keys[0] not in uncertain:
            pairs.append((chains[cid],keys[0]))
            used.add(keys[0])
    if pairs:
        rows = receipt_model.enrich([dict(sales[k],at=sales[k]["sold"],sold=True) for _,k in pairs])
        for (c,k),row in zip(pairs,rows):
            c["sale"] = dict(id=k,at=row["at"],ex=row.get("sale_ex"),amount=row["amount"],currency=row["currency"])
            c["version"] += 1
    return used


def outcomes(chains, sales, now):
    """Only recorded operations backed by a current receipt, never simulated EV."""
    from collections import Counter
    excluded=Counter()
    amounts=[]
    for c in chains:
        sale=c["sale"]
        receipt=sales.get(sale["id"]) if sale else None
        if c["pending"]:
            excluded["pending"]+=1
        elif not sale:
            excluded["open"]+=1
        elif (not receipt or sale["at"]>now or sale["at"]!=receipt["sold"]
              or receipt["amount"]!=sale["amount"] or receipt["currency"]!=sale["currency"]):
            c.update(profit=None,gain=None,review="receipt")
            excluded["receipt"]+=1
        elif not c["steps"] and not c["allocations"]:
            excluded["no_step"]+=1
        elif c["purchase"] is None:
            excluded["purchase"]+=1
        elif any(not c["at"]<=r["at"]<=sale["at"] for r in c["allocations"]):
            c.update(profit=None,gain=None,review="interval")
            excluded["interval"]+=1
        elif c["cost"] is None or sale["ex"] is None:
            excluded["unknown"]+=1
        else:
            amounts.append(c["profit"])
    return dict(total=len(chains),usable=len(amounts),excluded=dict(excluded),
                gains=sum(x for x in amounts if x>0),losses=sum(x for x in amounts if x<0),
                net=sum(amounts) if amounts else None)


def report(league,data,change=None,allocations=None,*,now=None):
    if not league:
        raise ValueError("league")
    now = time.time() if now is None else now
    sales = {k:r for k,r in data.get("sales",{}).items() if r.get("league")==league and not r.get("visible")
             and 0<r.get("sold",0)<=now and r.get("amount",0)>0 and r.get("currency")}
    poe2brain.DATA.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(poe2brain.DATA/"craft_chains.sqlite3",timeout=3)) as db,db:
        db.execute("CREATE TABLE IF NOT EXISTS chains(league TEXT,id TEXT,body TEXT,PRIMARY KEY(league,id))")
        db.execute("CREATE TABLE IF NOT EXISTS requests(league TEXT,id TEXT,digest TEXT,PRIMARY KEY(league,id))")
        db.execute("BEGIN IMMEDIATE")
        stored = dict(db.execute("SELECT id,body FROM chains WHERE league=?",(league,)))
        chains = {k:json.loads(v) for k,v in stored.items()}
        if change:
            digest = hashlib.sha256(change.model_dump_json().encode()).hexdigest()
            old = db.execute("SELECT digest FROM requests WHERE league=? AND id=?",(league,change.id)).fetchone()
            if old:
                if old[0]!=digest:
                    raise ValueError("duplicate")
                change = None
            else:
                db.execute("INSERT INTO requests VALUES(?,?,?)",(league,change.id,digest))
                if change.action!="sale":
                    _change(chains,change,now,data.get("wallet_gaps",[]))
        used = _close(chains,sales,change)
        for key,c in chains.items():
            body = json.dumps(c,ensure_ascii=False,allow_nan=False)
            if stored.get(key)!=body:
                db.execute("INSERT OR REPLACE INTO chains VALUES(?,?,?)",(league,key,body))
    extra = defaultdict(list)
    for row in allocations or []:
        extra[row["item"]].append(row)
    expenses,purchases = [],[]
    for key,c in chains.items():
        if c["purchase"]:
            purchases.append(dict(id=key,at=c["at"],ex=c["purchase"],item=key,covered=c.get("covered",False)))
        expenses.extend(dict(id=s["id"],at=s["at"],ex=s["ex"],item=key,material=s["material"],covered=s.get("covered",False)) for s in c["steps"])
        c["allocations"] = extra[key]
        costs = [row["ex"] for row in c["steps"]+extra[key]]
        c["cost"] = None if None in costs else sum(costs)
        revenue = (c["sale"] or {}).get("ex")
        net = revenue-c["cost"] if revenue is not None and c["cost"] is not None else None
        for name,base in (("profit","purchase"),("gain","estimate")):
            c[name] = net-c[base] if net is not None and c[base] is not None else None
    receipts = [dict(id=k,at=r["sold"],name=r.get("name"),base=r.get("base"),amount=r["amount"],currency=r["currency"])
                for k,r in sales.items() if k not in used]
    return dict(chains=sorted(chains.values(),key=lambda c:c["at"],reverse=True),chain_ids=list(chains),
                craft_expenses=expenses,purchases=purchases,receipts=receipts,
                outcomes=outcomes(chains.values(),sales,now))
