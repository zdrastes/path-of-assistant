"""Compare the existing bounded simulator's paths, without another market call."""
from functools import lru_cache
from time import perf_counter

from app.craft_review import scenarios


@lru_cache(maxsize=256)
def one_roll(base, cost, chance, hit, miss=None):
    """Gross conditional hit price. Unobserved failures have zero guaranteed proceeds."""
    if not 0 <= chance <= 1 or hit < 0:
        return None
    return scenarios(base, cost, chance*hit, chance, miss=miss)


def compare(card, *, seconds=.012):
    sim = card.get("simulator") or {}
    base = sim.get("base") or card.get("base_ex")
    if not base:
        return None
    deadline = perf_counter()+seconds
    rows = {}
    expired = False

    def add(kind, units, risk, target="", *, conditional=False, first=None, misses=0):
        nonlocal expired
        if perf_counter() >= deadline:
            expired = True
            return
        if not risk or not units:
            return
        cost = risk["cost"]
        observed = misses >= 3 and "observed" in risk
        value = risk["observed"] if observed else risk["zero"]
        row = dict(kind=kind, units=units, unit=units[0], target=target or "",
                   firstCost=cost if len(units)==1 else first, cost=cost,
                   exposure=risk["exposure"], coverage=risk["coverage"], ev=value,
                   conditional=bool(conditional), misses=misses if observed else 0,
                   zero=risk["zero"], half=risk.get("half"), retained=risk.get("retained"),
                   required=None if observed else risk.get("required"))
        key = tuple(units)
        previous = rows.get(key)
        if not previous or (not conditional, value) > (not previous["conditional"], previous["ev"]):
            rows[key] = row

    rune = (card.get("equipment") or {}).get("rune")
    if rune and rune.get("cost") is not None and rune.get("median") and (rune.get("count") or 0)>=3:
        add("rune", ["rune"], one_roll(base,rune["cost"],1,rune["median"]),
            rune["name"]+" · "+rune["effect"])
    tree = sim.get("tree") or {}
    if tree.get("steps"):
        steps = tree["steps"]
        add("tree",[s["unit"] for s in steps],tree.get("risk"),
            sim["goals"][steps[0]["goal"]]["label"],conditional=tree.get("estimated"),
            first=steps[0]["cost"])
    for row in sim.get("ranked", [])[:5]:
        method = sim["methods"][row["method"]]
        add("method",method["units"],row.get("risk"),sim["goals"][row["goal"]]["label"],
            conditional=row.get("estimated") or not method.get("complete"),misses=row.get("misses",0))
    for row in card.get("routes", [])[:12]:
        risk = row.get("risk")
        if not risk and row.get("chance") and row.get("price") and row.get("cost"):
            risk = one_roll(base,row["cost"],row["chance"],row["price"])
        add("orb",[row["unit"]],risk,row.get("target"),conditional=not card.get("complete"))
    for row in card.get("replacements", [])[:2]:
        if not row.get("strong"):
            side = "sinistral" if row["side"]=="Prefix" else "dextral"
            for units,key in [(["chaos"],"plain_risk"),(["omen-of-"+side+"-erasure","chaos"],"risk")]:
                add("replace",units,row.get(key),row.get("target"),conditional=not row.get("complete"))
    return dict(base=base, truncated=expired or tree.get("reason")=="timeout", demand=card.get("demand") or "unknown",
                rows=sorted(rows.values(),key=lambda r:-r["ev"]))


def attach(card):
    try:
        if result := compare(card):
            card["alternatives"] = result
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
        # A partial archived simulation cannot invalidate the original price card.
        pass
