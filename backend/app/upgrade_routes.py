"""Evaluate short equipment paths in the isolated PoB worker, without trade I/O."""
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
import hashlib
import json
import threading

from pydantic import BaseModel, Field
from typing import Literal

from app import linked_items as li, loot, poe2brain
from app.build_guide import candidate_fit
from app.item_parser import parse_single_item
from app.pob_parser import POB_SLOT_MAP, POB_SWAP_SLOT_MAP

SLOTS = {**POB_SLOT_MAP, **{k:v[0] for k,v in POB_SWAP_SLOT_MAP.items()}}

class Candidate(BaseModel):
    text: str = Field(min_length=10,max_length=20000)
    source: Literal["found","buy","craft"]
    cost: float = Field(ge=0,le=1e9,allow_inf_nan=False)
    resale: float = Field(ge=0,le=1e9,allow_inf_nan=False)
    right: bool = False


class Plan(BaseModel):
    revision: str = Field(min_length=16,max_length=16)
    budget: float = Field(ge=0,le=1e9,allow_inf_nan=False)
    items: list[Candidate] = Field(min_length=1,max_length=3)


class Goals(BaseModel):
    revision: str = Field(min_length=16,max_length=16)
    targets: dict[str,str] = Field(max_length=3)


def paper(slot):
    return SLOTS[slot]


def equipment(build):
    v=(build.get("variants") or [{}])[0]
    items={i.get("slot"):i for i in [*v.get("items",[]),*v.get("swap_items",[])]}
    return items


extra=li.PobEngine()


class _TrialWorker:
    def __init__(self,engine):
        self.attacks=lru_cache(maxsize=24)(engine.attacks)
        self._equip=lru_cache(maxsize=24)(engine.equip_item)

    def equip_item(self,*args):
        # Weapon trials can update the selected attack in their own result.
        value=self._equip(*args)
        return value.copy() if value else value


class _Paths(dict):
    """Keep the original mapping API; retain evidence about rejected first steps."""
    def __init__(self):
        super().__init__()
        self.blocked={}


@lru_cache(maxsize=4)
def trials(xml,inputs):
    # All paths sharing a prefix use its first measured step. Serialize only
    # mutable PoB calls. The comparison, trade and craft workers stay independent.
    with li._gate:
        baseline=li.worker.attacks(xml)
        if not baseline:
            raise ValueError("PoB")
        level=int(li.ET.fromstring(xml).find("Build").get("level","0"))
        weapon_suffix = {1:"",2:" Swap",3:" Set 3"}.get(baseline.get("weaponSet") or 1)
        choices=[]
        blocked={}
        for text,right in inputs:
            comparison=li.worker.compare_item(xml,text) or {}
            slots=[] if comparison.get("unsupported") else [s["slot"] for s in comparison.get("slots",[])]
            names=["Ring 2" if right else "Ring 1","Helmet","Body Armour","Gloves","Boots","Belt","Amulet"]
            if weapon_suffix is not None:
                names.extend([f"Weapon {hand}{weapon_suffix}" for hand in (1,2)])
            choices.append(next((s for s in names if s in slots),None))
            if not choices[-1]:
                blocked[len(choices)-1]=dict(reason="unsupported" if comparison.get("unsupported") else "slot",short={})
        valid=[i for i,s in enumerate(choices) if s]
        def branch(pair):
            engine,starts=pair
            memo=_TrialWorker(engine)
            paths=_Paths()
            for n in range(len(valid),0,-1):
                for order in permutations(valid,n):
                    if order[0] not in starts or order in paths or len({choices[i] for i in order})!=n:
                        continue
                    steps=[(choices[i],inputs[i][0]) for i in order]
                    result=li.sequence(xml,steps,level,memo)
                    if not result["steps"]:
                        paths.blocked[order[0]]=dict(reason="pob",short={})
                    for k,step in enumerate(result["steps"],1):
                        if step["short"] or not step["dps"]:
                            if k==1:
                                paths.blocked[order[0]]=dict(reason="requirements" if step["short"] else "skill",
                                                              short=step["short"])
                            break
                        paths[order[:k]]=result["steps"][:k]
            return paths
        with ThreadPoolExecutor(max_workers=2) as pool:
            other=pool.submit(branch,(extra,valid[1::2]))
            paths=branch((li.worker,valid[::2]))
            alternate=other.result()
            paths.update(alternate)
            paths.blocked.update(alternate.blocked)
            paths.blocked.update(blocked)
        return li.summary(baseline),paths


def change(a,b):
    return 100*(b/a-1) if a and b is not None else None


def _steps(order,steps,paths,items):
    total=0
    result=[]
    for pos,(index,step) in enumerate(zip(order,steps)):
        total=round(total+items[index]["cost"],6)
        # Only dependencies demonstrated by existing PoB trials. Independent
        # earlier purchases can be skipped if a shorter viable prefix exists.
        prior=order[:pos]
        alternatives=[p[:-1] for p in paths if p[-1]==index and set(p[:-1])<=set(prior)]
        required=min(alternatives,key=lambda p:(len(p),sum(items[i]["cost"] for i in p),p),default=prior)
        result.append(dict(index=index,requires=list(required),total=total,short=step.get("short",{}),
                           skill=step["skill"],dps=step["dps"],lost=step.get("lost"),
                           changed=bool(step.get("changed")),stats=step["stats"]))
    return result


def rank(before,paths,items,cap,guide):
    modes=["balance","damage","defence"]+(["guide"] if guide else [])
    rows=[]
    for order,steps in paths.items():
        end=steps[-1]
        cost=round(sum(items[i]["cost"] for i in order),6)
        comparable=before["skill"]==end["skill"] and not any(s.get("changed") for s in steps)
        damage=change(before["dps"],end["dps"]) if comparable else None
        defence=change(before["stats"].get("TotalEHP"),end["stats"].get("TotalEHP"))
        losses={k:round(v-before["stats"][k],2) for k,v in end["stats"].items()
                if k in before["stats"] and v<before["stats"][k] and k!="TotalEHP"}
        known=sum(item["fit"] is not None for item in items)
        fit=(sum(items[i]["fit"] or 0 for i in order)/known if known and
             any(items[i]["fit"] is not None for i in order) and not any(s.get("lost") for s in steps) else None)
        scores=dict(damage=damage,defence=defence,guide=fit,
                    balance=(damage+defence)/2 if damage is not None and defence is not None else None)
        weaknesses={k:round(min(75,end["stats"][k])-min(75,v),2) for k,v in before["stats"].items()
                    if k.endswith("Resist") and k in end["stats"] and v<75 and end["stats"][k]>v}
        rows.append(dict(order=order, cost=cost, affordable=cost<=cap, scores=scores, losses=losses,
                         steps=_steps(order,steps,paths,items),weaknesses=weaknesses,
                         resale=sum(items[i]["resale"] for i in order), skill=end["skill"],dps=end["dps"],
                         lost=next((s["lost"] for s in steps if s.get("lost")),None)))
    routes=[]
    for mode in modes:
        candidates=[r for r in rows if r["scores"][mode] is not None]
        if not candidates:
            routes.append(dict(mode=mode))
            continue
        def score(r):
            return (r["affordable"] and r["scores"][mode]>0, r["scores"][mode],
                    sum(r["weaknesses"].values()),r["scores"]["guide"] or 0,-r["cost"],
                    -items[r["order"][0]]["cost"],-len(r["order"]))
        best=max(candidates,key=score)
        value=best["scores"][mode]
        routes.append(dict(best,mode=mode,gain=value,per_ex=value/best["cost"] if best["cost"] else None,
                           first=best["order"][0] if items[best["order"][0]]["cost"]<=cap else None))
    # Prefer a positive balanced gain. Never label an unmeasured trade-off as best.
    recommended=next((r["mode"] for r in routes if r.get("affordable") and r["gain"]>0
                      and r["scores"]["balance"] is not None and r["scores"]["balance"]>0),None)
    return dict(routes=routes,recommended=recommended,checked=len(rows),before=before,items=items)


def calculate(xml,build,guide,req,translate):
    if any(c.source!="found" and not c.cost for c in req.items):
        raise ValueError("cost")
    inputs=tuple((translate(i.text.strip()),i.right) for i in req.items)
    if not all(t for t,_ in inputs):
        raise ValueError("translation")
    before,paths=trials(xml,inputs)
    worn=equipment(build)
    items=[]
    for i,c in enumerate(req.items):
        parsed=parse_single_item(inputs[i][0])
        base=parsed.get("base_type") or parsed.get("name")
        slot=paper(paths[(i,)][0]["slot"]) if (i,) in paths else None
        if not slot:
            slot=next((paper(s["slot"]) for order,steps in paths.items()
                       for j,s in zip(order,steps) if i==j),None)
        current=worn.get(slot,{})
        fit=candidate_fit(guide,build,slot,parsed)
        old=candidate_fit(guide,build,slot,dict(name=current.get("name"),
              mods=[*(current.get("stats") or []),*(current.get("modifiers") or [])]))
        delta=None
        if fit and fit.get("percent") is not None and (not current or (old or {}).get("percent") is not None):
            delta=fit["percent"]-((old or {}).get("percent") or 0)
        items.append(dict(slot=slot,base=base,name=parsed.get("name"),source=c.source,
                          cost=c.cost,resale=c.resale,fit=delta,filterable=bool(base in poe2brain.bases() and
                          loot.BASE.fullmatch(base) and current.get("base_type")!=base)))
        if i in getattr(paths,"blocked",{}):
            items[-1]["blocked"]=paths.blocked[i]
    return rank(before,paths,items,req.budget,bool(guide and guide.get("stages")))


_lock=threading.Lock()


def goal_file(sid,league):
    key=hashlib.sha256((sid+"\n"+league).encode()).hexdigest()
    return poe2brain.DATA / ("route-"+key+".json")


class RouteStep(BaseModel):
    base: str = Field(min_length=1,max_length=180)
    slot: str = Field(min_length=1,max_length=32)
    source: Literal["found","buy","craft"]
    cost: float = Field(ge=0,le=1e9,allow_inf_nan=False)
    done: bool = False


class SavedRoute(BaseModel):
    revision: str = Field(pattern=r"^[a-f0-9]{16}$")
    league: str = Field(min_length=1,max_length=128)
    mode: Literal["balance","damage","defence","guide"]
    steps: list[RouteStep] = Field(max_length=3)


def selected(sid, league, revision, update=None):
    """One local checklist per hero, league and PoB snapshot. Never store clipboard text."""
    if not sid or not league or not revision:
        return None
    path = goal_file(sid,league).with_suffix(".plan.json")
    with _lock:
        if update is not None:
            if update.league!=league or update.revision!=revision or any(
                    step.slot not in SLOTS.values() for step in update.steps):
                raise ValueError("Invalid route")
            path.parent.mkdir(parents=True,exist_ok=True)
            loot._replace(path, update.model_dump_json().encode())
        try:
            plan = SavedRoute.model_validate_json(path.read_bytes())
        except (OSError,ValueError):
            return None
        if plan.league==league and plan.revision==revision and plan.steps:
            return plan.model_dump()
    return None


def save(sid,league,targets):
    if any(slot not in SLOTS.values() or base not in poe2brain.bases() or not loot.BASE.fullmatch(base)
           for slot,base in targets.items()):
        raise ValueError("base")
    with _lock:
        poe2brain.DATA.mkdir(parents=True,exist_ok=True)
        loot._replace(goal_file(sid,league),json.dumps(targets).encode())


def active(sid,league,build):
    if not sid or not league:
        return []
    with _lock:
        try:
            path=goal_file(sid,league)
            targets=json.loads(path.read_text(encoding="utf-8"))
            worn=equipment(build)
            if not isinstance(targets,dict):
                return []
            return sorted({base for slot,base in targets.items() if isinstance(base,str) and slot in SLOTS.values()
                           and base in poe2brain.bases() and loot.BASE.fullmatch(base)
                           and worn.get(slot,{}).get("base_type")!=base})
        except (OSError,ValueError):
            return []
