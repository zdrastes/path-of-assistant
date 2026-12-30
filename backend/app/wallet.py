"""League cash journal. No network calls, listing values or cross-league conversion."""
from collections import defaultdict
from contextlib import closing
import hashlib
import math
import sqlite3
import time
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app import craft_gaps, poe2brain

Currency = Annotated[str, Field(min_length=1, max_length=96, pattern=r"^[\w '’.-]+$")]
Money = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]


class Change(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    kind: Literal["balance","correction","purchase","craft","exchange","settings","income","allocate"]
    gap: str | None = Field(default=None,max_length=64)
    shares: dict[Annotated[str,Field(min_length=1,max_length=128)],Money] = Field(default_factory=dict,max_length=100)
    revision: int | None = Field(default=None,ge=0)
    currency: Currency = "exalted"
    amount: float = Field(default=0, ge=-1e12, le=1e12, allow_inf_nan=False)
    item: str = Field(default="", max_length=256)
    reserve: Money | None = None
    goal: Money | None = None
    to_currency: Currency | None = None
    to_amount: Money | None = None

    @model_validator(mode="after")
    def check(self):
        if not self.currency.strip() or not self.id.strip():
            raise ValueError("empty")
        if self.kind=="allocate":
            if not self.gap or self.revision is None:
                raise ValueError("gap")
        elif self.kind=="settings":
            if self.reserve is None and self.goal is None:
                raise ValueError("settings")
        elif self.kind!="correction" and (self.amount<0 or (not self.amount and self.kind!="balance")):
            raise ValueError("amount")
        if self.kind=="exchange" and (not self.to_amount or not self.to_currency
                or not self.to_currency.strip() or unit(self.currency)==unit(self.to_currency)):
            raise ValueError("exchange")
        return self


_ALIASES = {
    "exalted orb":"exalted", "ex":"exalted", "divine orb":"divine", "div":"divine",
    "regal orb":"regal", "chaos orb":"chaos", "orb of alchemy":"alch", "alchemy":"alch",
    "orb of transmutation":"transmute", "orb of augmentation":"aug", "vaal orb":"vaal",
    "orb of annulment":"annul", "orb of chance":"chance", "orb of scouring":"scour",
    "сфера возвышения":"exalted","сфера царей":"regal","божественная сфера":"divine",
}


def unit(name):
    key = name.strip().casefold()
    return _ALIASES.get(key,key)


def _journal(db):
    db.execute("""CREATE TABLE IF NOT EXISTS wallet (
        league TEXT, id TEXT, source TEXT, kind TEXT, currency TEXT, amount REAL,
        at REAL, received REAL, rate REAL, item TEXT, PRIMARY KEY (league,id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS preferences (
        league TEXT PRIMARY KEY, reserve REAL, goal REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS requests (
        league TEXT, id TEXT, digest TEXT, PRIMARY KEY (league,id))""")


def _add(db, league, key, src, kind, currency, amount, stamp, now, rate, item=""):
    db.execute("INSERT OR IGNORE INTO wallet VALUES (?,?,?,?,?,?,?,?,?,?)",
               (league,key,src,kind,currency,amount,stamp,now,rate,item))


def _sync(db, league, data, panel, now, book, stamps):
    # Persist intermediate confirmed observations even if the wallet was closed.
    snapshots = [(h["name"],h["value"],h["observed"]) for h in panel.get("history",[])
                 if h.get("action")!="dismiss" and h.get("proposal") is None
                 and {"name","value","observed"}<=h.keys()]
    snapshots.extend((name,value,panel.get("at",{}).get(name)) for name,value in panel.get("balances",{}).items())
    for name,value,stamp in snapshots:
        if not stamp or stamp>now:
            continue
        currency = unit(name)
        key = f"panel:{currency}:{stamp}"
        quoted = stamps.get(currency)
        rate = 1 if currency=="exalted" else book.get(currency) if quoted and quoted<=stamp else None
        _add(db,league,key,"panel","balance",currency,value,stamp,now,rate)
    def stamp_for(row,currency):
        if not row.get("covered"):
            return row["at"]
        return db.execute("SELECT max(at) FROM wallet WHERE league=? AND kind='balance' AND currency=? AND at<=?",
                          (league,currency,row["at"])).fetchone()[0]
    for row in data.get("purchases",[]):
        if row.get("id") and 0<row.get("at",0)<=now and 0<row.get("ex",0)<math.inf:
            when = stamp_for(row,"exalted")
            if when is None:
                continue
            _add(db,league,"buy:"+str(row["id"]),"craft_log","purchase","exalted",
                 -row["ex"],when,now,1,row.get("item") or "")
    for row in data.get("craft_expenses",[]):
        if row.get("id") and 0<row.get("at",0)<=now and 0<row.get("ex",0)<math.inf:
            material = row.get("material")
            single = material and material!="manual" and "+" not in material
            currency = unit(material) if single else "craft-ex"
            if "covered" in row and (not single or material=="exalted"):
                currency,single = "exalted",False
            when = stamp_for(row,currency)
            if when is None:
                continue
            _add(db,league,"craft:"+str(row["id"]),"craft_log","craft",currency,
                 -1 if single else -row["ex"],when,now,row["ex"] if single else 1,row.get("item") or "")
    seen = {r[0] for r in db.execute("SELECT id FROM wallet WHERE league=? AND source='merchant'",(league,))}
    sales = []
    for key, row in data.get("sales",{}).items():
        sid = "sale:"+key
        if row.get("page_receipt") and row.get("league")==league:
            old = "sale:"+row["page_receipt"]
            if old in seen and sid not in seen:
                db.execute("UPDATE wallet SET id=? WHERE league=? AND id=?",(sid,league,old))
                seen.remove(old)
                seen.add(sid)
        if sid in seen or row.get("league")!=league or not 0<row.get("sold",0)<=now or not row.get("amount",0)>0:
            continue
        sales.append(dict(id=sid, league=league, currency=unit(row["currency"]), amount=row["amount"],
                          at=row["sold"], sold=True))
    if sales:
        from app.receipt_model import enrich
        for row in enrich(sales):
            rate = row["sale_ex"]/row["amount"] if row["sale_ex"] else None
            _add(db,league,row["id"],"merchant","sale",row["currency"],row["amount"],row["at"],now,rate)



def _manual(db, league, change, rates, now):
    # Keep idempotency keys for existing, pre-allocation requests.
    digest = hashlib.sha256(change.model_dump_json(exclude={"gap","shares","revision"}
        if change.kind!="allocate" else set()).encode()).hexdigest()
    old = db.execute("SELECT digest FROM requests WHERE league=? AND id=?",(league,change.id)).fetchone()
    if old:
        if old[0]!=digest:
            raise ValueError("duplicate")
        return
    db.execute("INSERT INTO requests VALUES (?,?,?)",(league,change.id,digest))
    if change.kind=="allocate":
        return change
    if change.kind=="settings":
        db.execute("""UPDATE preferences SET reserve=coalesce(?,reserve), goal=coalesce(?,goal)
                      WHERE league=?""",(change.reserve,change.goal,league))
        return
    name = unit(change.currency)
    amount = -change.amount if change.kind in ("purchase","craft","exchange") else change.amount
    _add(db,league,"manual:"+change.id,"manual",change.kind,name,amount,now,now,rates.get(name),change.item)
    if change.kind=="exchange":
        other = unit(change.to_currency)
        _add(db,league,"credit:"+change.id,"manual","exchange",other,change.to_amount,now,now,rates.get(other))


def report(league, data, panel, rates, change=None, *, now=None):
    """Absolute readings replace only their own denomination, including delayed receipts."""
    if not league:
        raise ValueError("league")
    now = time.time() if now is None else now
    if panel.get("league",league)!=league:
        panel = {}
    stamps = getattr(rates,"timestamps",{}) or {}
    book = {unit(k):float(v) for k,v in rates.items() if isinstance(v,(int,float))
            and math.isfinite(v) and v>0 and (stamps.get(k) or 0)<=now}
    book["exalted"] = book["craft-ex"] = 1
    poe2brain.DATA.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(poe2brain.DATA / "wallet.sqlite3", timeout=3)) as db, db:
        db.row_factory = sqlite3.Row
        _journal(db)
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO preferences VALUES (?,0,0)",(league,))
        _sync(db,league,data,panel,now,book,stamps)
        edit = _manual(db,league,change,book,now) if change is not None else None
        from app.hero_budget import reserves
        reserved = reserves(db,data.get("hero_context"))
        reserve,goal = db.execute("SELECT reserve,goal FROM preferences WHERE league=?",(league,)).fetchone()
        events = [dict(r) for r in db.execute("""SELECT id,source,kind,currency,amount,at,received,rate,item
            FROM wallet WHERE league=? AND at<=? ORDER BY at DESC, (source='manual') DESC,
            (kind='balance' AND source='panel') DESC, rowid DESC""",(league,now))]
        gaps,allocation_rows = craft_gaps.reconcile(db,league,events,data.get("chain_ids",[]),edit)
    anchors = {}
    amounts, spent, latest = defaultdict(float), {}, {}
    for e in events:
        k, amount, item = e["currency"],e["amount"],e["item"]
        e["ex"] = amount*e["rate"] if e["rate"] else None
        e["covered"] = k in anchors
        if k not in anchors:
            latest.setdefault(k,e["at"])
            amounts[k] += amount
            if e["kind"]=="balance":
                anchors[k] = e
        if item and e["kind"]=="craft":
            previous = spent.get(item,0)
            spent[item] = None if previous is None or e["ex"] is None else previous-e["ex"]

    for row in allocation_rows:
        item = row["item"]
        previous = spent.get(item,0)
        spent[item] = None if previous is None or row["ex"] is None else previous+row["ex"]
    disputes = {unit(k):v for k,v in {**panel.get("disputed",{}),**panel.get("pending",{})}.items()}
    balances,unknown = [],[]
    total = lower = 0
    partial = False
    for name,amount in sorted(amounts.items()):
        rate = book.get(name)
        anchor = anchors.get(name)
        conflict = disputes.get(name) if (not anchor or anchor["source"]=="panel" or
            (panel.get("stash") or {}).get("seen",0)>anchor["at"]) else None
        low = min(amount,conflict) if conflict is not None else amount
        if not anchor:
            low = min(0,low)
        if not rate and amount:
            unknown.append(name)
        if not anchor or conflict is not None or amount<0:
            partial = True
        if rate:
            total += amount*rate
            lower += low*rate
        balances.append(dict(currency=name,amount=amount,lower=low,disputed=conflict,rate=rate,
                             ex=amount*rate if rate else None,at=latest[name],confirmed=bool(anchor),
                             rate_at=stamps.get(name) if rate else None))
    if any(not row["rate"] and row["lower"]<0 for row in balances):
        lower = 0
    return dict(league=league,at=now,total_ex=total,lower_ex=max(0,lower),reserve=reserve+sum(s["cost"] for s in reserved),goal=goal,
                manual_reserve=reserve,route_reserve=reserved,
                spent=spent,partial=partial or bool(unknown) or not balances,balances=balances,
                events=events,unknown=unknown,gaps=gaps,allocation_rows=allocation_rows)
