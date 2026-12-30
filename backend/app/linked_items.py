"""Two equip orders on isolated PoB snapshots. No session or XML writes."""
from functools import lru_cache
from threading import Lock
from xml.etree import ElementTree as ET

from app import weapon_trial as wt
from app.pob_engine import PobEngine

worker=PobEngine()
_gate=Lock()
KEYS=("TotalEHP","Life","EnergyShield","BlockChance","FireResist","ColdResist","LightningResist","ChaosResist")


def summary(state):
    row=next((r for r in state["attacks"] if r["main"]),None)
    raw=state["raw"]
    short={k:round(raw["Req"+k]-raw.get(k,0)) for k in ("Str","Dex","Int")
           if raw.get("Req"+k,0)>raw.get(k,0)}
    for key in ("SpiritUnreserved","LifeUnreserved","ManaUnreserved"):
        if raw.get(key,0)<0:
            short[key]=-raw[key]
    return dict(skill=row["name"] if row else None,dps=(wt._dps(row) or None) if row and not short else None,
                short=short,stats={k:round(raw[k],1) for k in KEYS if k in raw})


def sequence(xml,steps,level,engine=None):
    engine=engine or worker
    result=[]
    worn={}
    level_gap=0
    for slot,text in steps:
        report={}
        if slot.startswith("Weapon 1"):
            state=engine.attacks(xml)
            trial=wt._trial(xml,text,slot,state,engine) if state else None
            if not trial:
                return dict(steps=result,failed=slot)
            equipped,report=trial
        else:
            equipped=engine.equip_item(xml,text,slot)
        if not equipped:
            return dict(steps=result,failed=slot)
        xml=equipped["xml"]
        items=ET.fromstring(xml).find("Items")
        active=next((x for x in items.findall("ItemSet") if x.get("id")==items.get("activeItemSet")),items)
        slots={s.get("name"):s.get("itemId") for s in active.findall("Slot")}
        if slots.get(slot) in (None,"0") or any(slots.get(k)!=v for k,v in worn.items()):
            return dict(steps=result,failed=slot)
        worn[slot]=slots[slot]
        after=engine.attacks(xml)
        if not after:
            return dict(steps=result,failed=slot)
        row=summary(after)
        needed=equipped.get("requiredLevel") or 0
        level_gap=max(level_gap,needed-level)
        if level_gap:
            row["short"]["Level"]=level_gap
        if row["short"] or (report and not report.get("after")):
            row["dps"]=None
        result.append(dict(**row,slot=slot,lost=report.get("lost_offhand"),changed=bool(report.get("changed")),
                           supports=report.get("supports",[]),rejected=report.get("rejected",[])))
    return dict(steps=result,ready=all(s["dps"] and not s["short"] for s in result))


@lru_cache(maxsize=4)
def _compare(xml,texts,right):
    root=ET.fromstring(xml)
    items=root.find("Items")
    level=int(root.find("Build").get("level","0"))
    before=worker.attacks(xml)
    if not before:
        raise ValueError()
    from app.pob_parser import _active_weapon_set
    active=next((x for x in items.findall("ItemSet") if x.get("id")==items.get("activeItemSet")),items)
    number=before.get("weaponSet") or _active_weapon_set(active.attrib)
    weapon={1:"Weapon 1",2:"Weapon 1 Swap",3:"Weapon 1 Set 3"}.get(number)
    if not weapon:
        raise ValueError()
    offhand=weapon.replace("1","2")
    ring="Ring 2" if right else "Ring 1"
    steps=[]
    for text in texts:
        choices={s["slot"] for s in (worker.compare_item(xml,text) or {}).get("slots",[])}
        slots=[s for s in (ring,weapon,offhand,"Helmet","Body Armour","Gloves","Boots","Belt","Amulet") if s in choices]
        if not slots or slots[0] in [t[0] for t in steps]:
            raise ValueError()
        steps.append((slots[0],text))
    orders=[sequence(xml,order,level) for order in (steps,steps[::-1])]
    orders.sort(key=lambda o:not o.get("ready"))
    return dict(level=level,weapon_set=number,before=summary(before),orders=orders)


def compare(xml,texts,right=False):
    with _gate:
        return _compare(xml,texts,right)
