"""One selected upgrade path per character, league and weapon set."""
from contextlib import closing
import hashlib
import json
import sqlite3
import time
import uuid

from pydantic import Field
from app import upgrade_routes as routes, wallet, poe2brain, loot


class Step(routes.RouteStep):
    requires: list[int] = Field(default_factory=list,max_length=2)
    priority: bool = True
    paid: bool = False


class Plan(routes.SavedRoute):
    steps: list[Step] = Field(max_length=3)
    token: str | None = Field(default=None,max_length=40)
    pay: int | None = Field(default=None,ge=0,le=2)


def context(sid,league,build):
    if not sid or not league:
        return None
    variant=(build.get("variants") or [{}])[0]
    key=[sid,league,build.get("pob_character"),variant.get("weapon_set") or
         (variant.get("passives") or {}).get("active_weapon_set") or 1]
    scope=hashlib.sha256(json.dumps(key).encode()).hexdigest()
    worn={slot:item.get("base_type") for slot,item in routes.equipment(build).items()}
    return scope,worn


def _read(db,ctx):
    if not ctx or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hero_paths'").fetchone():
        return None
    row=db.execute("SELECT body FROM hero_paths WHERE scope=?",(ctx[0],)).fetchone()
    if not row:
        return None
    plan=json.loads(row[0])
    return plan


def reserves(db,ctx):
    plan=_read(db,ctx)
    if not plan:
        return []
    steps=plan["steps"]
    needed=set()
    for i in reversed(range(len(steps))):
        s=steps[i]
        if not s["done"] and (s["priority"] or i in needed):
            needed.add(i)
            needed.update(s["requires"])
    return [dict(base=s["base"],slot=s["slot"],cost=s["cost"],source=s["source"],
                 needs=[x["base"] for j,x in enumerate(steps) if j in needed and i in x["requires"]])
            for i,s in enumerate(steps) if i in needed and not s["done"] and s["cost"]>0]


def selected(sid,league,revision,build,change=None):
    ctx=context(sid,league,build)
    if not ctx or not revision:
        return None
    path=poe2brain.DATA/"wallet.sqlite3"
    if change is not None:
        poe2brain.DATA.mkdir(exist_ok=True,parents=True)
    if path.exists() or change is not None:
        with closing(sqlite3.connect(path,timeout=3)) as db,db:
            if change is not None:
                db.execute("BEGIN IMMEDIATE")
                wallet._journal(db)
                db.execute("CREATE TABLE IF NOT EXISTS hero_paths(scope TEXT PRIMARY KEY,body TEXT)")
            plan=_read(db,ctx)
            if change is not None:
                if change.league!=league or change.revision!=revision or change.token!=(plan or {}).get("token"):
                    raise ValueError("stale")
                rows=[s.model_dump() for s in change.steps]
                if len({s["slot"] for s in rows})!=len(rows):
                    raise ValueError("duplicate slot")
                for i,s in enumerate(rows):
                    if (s["slot"] not in routes.SLOTS.values() or any(j<0 or j>=i for j in s["requires"])
                            or (s["source"]=="found" and s["cost"])):
                        raise ValueError("step")
                    previous=next((x for x in (plan or {}).get("steps",[]) if x["slot"]==s["slot"] and x["base"]==s["base"]),None)
                    s["original"]=previous.get("original") if previous else ctx[1].get(s["slot"])
                    if previous and previous["paid"]:
                        s.update(done=True,paid=True,cost=previous["cost"],source=previous["source"])
                    if s["paid"] and not any(old["paid"] and all(old[k]==s[k] for k in ("slot","base","cost","done","source"))
                                             for old in (plan or {}).get("steps",[])):
                        raise ValueError("payment")
                if change.pay is not None:
                    i=change.pay
                    if not plan or i>=len(rows) or rows!=plan["steps"] or change.mode!=plan["mode"]:
                        raise ValueError("payment")
                    s=rows[i]
                    if s["done"] or s["source"]!="buy" or not s["cost"]:
                        raise ValueError("payment")
                    now=time.time()
                    wallet._add(db,league,"hero:"+plan["token"],"hero","purchase","exalted",-s["cost"],now,now,1,s["slot"])
                    s["done"]=s["paid"]=True
                plan=dict(league=league,revision=revision,steps=rows,mode=change.mode,
                          token=uuid.uuid4().hex if rows else None)
                db.execute("INSERT OR REPLACE INTO hero_paths VALUES (?,?)",(ctx[0],json.dumps(plan)))
            if plan is not None:
                if plan["steps"]:
                    for step in plan["steps"]:
                        step["matches_base"]=step["base"]==ctx[1].get(step["slot"])
                    return plan
                return None
    legacy=routes.selected(sid,league,revision)
    if legacy:
        return selected(sid,league,revision,build,Plan.model_validate(legacy))
    return None


def targets(sid,league,build):
    ctx=context(sid,league,build)
    path=poe2brain.DATA/"wallet.sqlite3"
    if not ctx or not path.exists():
        return None
    with closing(sqlite3.connect(path,timeout=3)) as db:
        plan=_read(db,ctx)
    if not plan or not plan["steps"]:
        return None
    return sorted({s["base"] for s in plan["steps"] if not s["done"] and s["source"]!="found"
                   and ctx[1].get(s["slot"])!=s["base"] and loot.BASE.fullmatch(s["base"])
                   and s["base"] in poe2brain.bases()})
