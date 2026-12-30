"""Local panel observations. Only derived counts and geometry cross the loopback API."""
from collections import Counter
import json
from pathlib import Path
import threading
import time
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app import poe2brain

Amount = Annotated[int, Field(strict=True, ge=0, le=99999999)]
Name = Annotated[str, Field(min_length=1, max_length=96, pattern=r"^[\w '’.-]+$")]
_lock = threading.Lock()
_recent = {}


class Box(BaseModel):
    base: Name | None = None
    x: int = Field(ge=0, lt=32)
    y: int = Field(ge=0, lt=32)
    w: int = Field(ge=1, le=32)
    h: int = Field(ge=1, le=32)


class Change(BaseModel):
    scope: str = Field(max_length=64)
    action: Literal["stash", "merchant", "edit", "dismiss"]
    version: int = Field(ge=0)
    layout: str = Field(default="manual", max_length=64)
    balances: dict[Name, Amount] = Field(default_factory=dict, max_length=150)
    rejected: int = Field(default=0, ge=0, le=10000)
    grid: list[Annotated[str, Field(pattern=r"^[.#?]{1,32}$")]] = Field(default_factory=list, max_length=32)
    items: list[Box] = Field(default_factory=list, max_length=1024)
    stream: str = Field(default="", max_length=100)
    elapsed: int = Field(default=0, ge=0, le=30000)

    @model_validator(mode="after")
    def check_grid(self):
        if self.grid and len(set(map(len, self.grid))) != 1:
            raise ValueError("ragged")
        if self.action in ("edit", "dismiss") and not self.balances:
            raise ValueError("empty")
        return self


def load(path):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return dict(version=0, balances={}, pending={}, disputed={}, at={}, history=[])


def proceeds(sales, league, since, now):
    codes = {"exalted":"Exalted Orb", "regal":"Regal Orb", "chaos":"Chaos Orb",
             "divine":"Divine Orb", "alch":"Orb of Alchemy", "transmute":"Orb of Transmutation", "vaal":"Vaal Orb", "aug":"Orb of Augmentation"}
    totals = Counter()
    for sale in sales:
        name = codes.get(sale.get("currency"))
        if name and sale.get("league")==league and since < sale.get("sold",0) <= now:
            totals[name] += sale.get("amount",0)
    return totals


def reconcile(state, obs, sales, league, now):
    values = state["balances"]
    pending = state["pending"]
    disputed = state["disputed"]
    manual = obs.action in ("edit", "dismiss")
    for name, value in obs.balances.items():
        old = values.get(name)
        if obs.action=="dismiss":
            if pending.get(name)!=value:
                raise ValueError("stale")
            disputed[name] = value
            pending.pop(name)
        elif manual:
            pending.pop(name,None)
            disputed.pop(name,None)
            values[name] = value
            state["at"][name] = now
        elif old==value:
            pending.pop(name,None)
            disputed.pop(name,None)
            state["at"][name] = now
        elif disputed.get(name)==value:
            continue
        else:
            income = proceeds(sales,league,state["at"].get(name,now),now)[name]
            if old is not None and value != old+income:
                pending[name] = value
                continue
            values[name] = value
            state["at"][name] = now
            pending.pop(name,None)
            disputed.pop(name,None)
        if old!=value or manual:
            state["history"].append(dict(name=name, old=old, value=value, observed=now,
                action=obs.action, proposal=pending.get(name) if not manual else None))
    state["history"] = state["history"][-300:]


def apply(scope, league, data, obs=None, *, now=None, folder: Path | None=None):
    now = time.time() if now is None else now
    path = (folder or poe2brain.DATA) / ("panels-"+scope+".json")
    with _lock:
        state = load(path)
        view = dict(scope=scope, league=league)
        if obs is None:
            # Previously captured geometry is historical, not a current active tab.
            if state.get("merchant"):
                state["merchant"] = {**state["merchant"], "historical": True}
            return {**view, **state}
        if obs.scope!=scope or obs.version!=state["version"]:
            raise ValueError("stale")
        if obs.action in ("merchant","stash"):
            signature = (scope,obs.action,obs.stream,obs.layout,obs.balances,obs.grid,obs.items)
            previous = _recent.get(obs.action)
            _recent[obs.action] = (signature,now)
            if not previous or signature!=previous[0] or not 0 < now-previous[1] < 8:
                return {**view, **state}
            saved = state.get(obs.action,{})
            income = proceeds(data.get("sales",{}).values(),league,saved.get("seen",now),now)
            if (saved.get("layout")==obs.layout and saved.get("rejected")==obs.rejected
                    and now-saved["seen"]<30 and (obs.action=="stash" and not income and not state["disputed"] and all(
                        state["pending"].get(k,state["balances"].get(k))==v for k,v in obs.balances.items())
                    or obs.action=="merchant" and saved.get("grid")==obs.grid
                    and saved.get("boxes")==[o.model_dump() for o in obs.items])):
                return {**view, **state}
            state[obs.action] = dict(layout=obs.layout, rejected=obs.rejected, seen=now, elapsed=obs.elapsed)
        else:
            _recent.pop("stash",None)
        if obs.action=="merchant":
            from app.panel_reader import fits, match_offers
            stash = data.get("stash") or {}
            offers = []
            if stash.get("league")==league and not stash.get("partial") and 0<=now-stash.get("at",0)<1200:
                offers = [dict(data["offers"][key],id=key) for key in stash.get("periods",[])
                          if key in data.get("offers",{}) and not data["offers"][key].get("missing")]
            matches = match_offers([o.model_dump() for o in obs.items], offers, now)
            state["merchant"].update(boxes=[o.model_dump() for o in obs.items],grid=obs.grid, fits=bool(obs.grid and fits(obs.grid,2,3)),
                items=[{k:v for k,v in item.items() if k in ("x","y","w","h","match","base","offer_id")} for item in matches])
        else:
            reconcile(state,obs,data.get("sales",{}).values(),league,now)
        state["version"] += 1
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state,ensure_ascii=False),encoding="utf-8")
        tmp.replace(path)
        return {**view, **state}
