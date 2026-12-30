"""One local decision for Alt+Q. No network calls, currency spending or synthetic offers."""
from functools import lru_cache
import hashlib
import math

from app import craft_odds, poe2brain


@lru_cache(maxsize=1)
def _local_version():
    try:
        return hashlib.sha256(craft_odds.LOCAL_WEIGHTS.read_bytes()).hexdigest()[:10]
    except OSError:
        return None


def methods(item, parsed, space, card, odds):
    """Report only validated paths. A missing catalogue is distinct from an illegal action."""
    props = parsed.get("properties") or {}
    rarity = item.get("rarity")
    limited = item.get("type") in ("Charm", "Flask")
    lock = next((k for k in ("corrupted", "mirrored", "unidentified") if props.get(k)), None)
    if not lock:
        if item.get("craft_locked") or space["status"] == "locked":
            lock = "locked"
        elif not parsed.get("item_level"):
            lock = "level"
        elif item.get("type") == "Relic" or item.get("custom_limits"):
            lock = "rules"
    sim = card.get("simulator") or {}
    special = card.get("special") or {}
    equip = card.get("equipment") or {}
    options = sim.get("methods", [])
    rows = []

    def add(name, choices, reason, irreversible=False, *, verified=True):
        costs = [r["cost"] for r in choices if r.get("cost") is not None]
        rows.append(dict(name=name, state="blocked" if lock or reason else
                         "available" if choices and verified else "unverified",
                         reason=lock or reason or (None if choices and verified else "rules"),
                         cost=min(costs) if costs and not (lock or reason) else None,
                         irreversible=irreversible, variants=len(choices) if not lock else 0))

    def select(test):
        return [r for r in options if test(r["units"])]

    affixes = parsed.get("special_affixes") or parsed.get("rune_mods") or space["status"] == "unknown"
    ordinary = "affixes" if affixes else None
    for name, required in (("transmute","NORMAL"),("alch","NORMAL"),("aug","MAGIC"),
                           ("regal","MAGIC"),("exalted","RARE"),("chaos","RARE")):
        reason = None
        if limited and name not in ("aug","transmute"):
            reason = "limited"
        elif rarity != required:
            reason = required
        elif name in ("aug","exalted") and space["status"] == "full":
            reason = "full"
        add(name, select(lambda u: u == [name]), reason or ordinary, name=="chaos")
    direct = select(lambda u: len(u)==1 and u[0].startswith(("greater-", "perfect-")) and "essence" not in u[0])
    add("graded", direct, ordinary or ("level" if not direct and options and parsed.get("item_level",0)<35 else None),
        any(r.get("destructive") for r in direct))
    add("omen", select(lambda u:u[0].startswith("omen-")), "limited" if limited else
        "upgrade" if rarity not in ("RARE","MAGIC") else ordinary, rarity=="RARE")
    essences = select(lambda u:len(u)==1 and "essence-" in u[0])
    essences.extend(p for e in special.get("essences", []) for p in e["paths"])
    add("essence", essences, "limited" if limited else "upgrade" if rarity not in ("RARE","MAGIC") else None,
        rarity=="RARE")
    from app.craft_special import jewellery
    add("catalyst", special.get("catalysts", []), None if jewellery(item) else "jewellery", True)
    add("vaal", [special["vaal"]] if special.get("vaal") else [], "limited" if limited else None, True,
        verified=False)
    add("fracture", [special["fracture"]] if special.get("fracture") else [],
        "RARE" if rarity!="RARE" else "four" if odds and odds.prefixes+odds.suffixes<4 else ordinary, True)
    add("rune", [equip["rune"]] if equip.get("rune") else [],
        "socket" if parsed.get("empty_sockets")==0 else None, True)
    add("forge", [equip["forge"]] if equip.get("forge") else [], None, True, verified=False)
    add("abyss", (card.get("abyss") or {}).get("routes", []), "RARE" if rarity!="RARE" else None, True,
        verified=False)
    return rows


def distribution(sim):
    """Marginals for multiple draws overlap. Partition a single draw only."""
    groups = {}
    for i, method in enumerate(sim.get("methods", [])):
        units = method["units"]
        if len(units) == 1 and units[0] in ("aug", "exalted", "regal", "transmute"):
            groups[i] = []
    for idx, goal in enumerate(sim.get("goals", [])):
        for method, p in goal["paths"]:
            if method in groups and p is not None and 0 < p <= 1:
                groups[method].append((idx,p))
    result = []
    for method, rows in groups.items():
        total = math.fsum(p for _,p in rows)
        if not rows or abs(total-1) > 1e-7:
            continue
        top = sorted(rows, key=lambda x:-x[1])[:4]
        result.append(dict(method=method, top=top, rest=max(0.,1-math.fsum(p for _,p in top))))
    return result


def scenarios(base, cost, revenue, coverage, *, miss=None, max_cost=None, risky=False):
    """Revenue is probability-weighted over disjoint priced leaves, before fallback."""
    if not (base > 0 and cost >= 0 and 0 <= coverage <= 1+1e-8):
        return None
    remaining = max(0., 1-coverage)
    low = revenue-base-cost
    result = dict(base=base, cost=cost, coverage=min(1.,coverage), zero=low,
                  exposure=base+(cost if max_cost is None else max_cost))
    if remaining > 1e-9:
        result.update(required=max(0.,-low/remaining), half=low+remaining*base/2, retained=low+remaining*base)
        if miss is not None:
            result.update(miss=miss, observed=low+remaining*miss)
    result["risk"] = ("high" if risky or coverage < .35 else
                      "moderate" if coverage < .85 or low <= 0 else "low")
    return result


def annotate(card, item, parsed, space, odds=None):
    sim = card.get("simulator") or {}
    info = dict(methods=methods(item, parsed, space, card, odds),
                distribution=distribution(sim) if odds and not odds.missing else [],
                missing=getattr(odds, "missing", None), estimates=getattr(odds, "estimates", 0),
                known=len(getattr(odds,"rolls",())), level=parsed.get("item_level"))
    if odds:
        info.update(prefixes=odds.prefixes, suffixes=odds.suffixes,
                    versions=craft_odds.versions(odds, _local_version, poe2brain.BRAIN_SHA))
    card["review"] = info
    base = sim.get("base") or card.get("base_ex")
    if not base:
        return
    tree = sim.get("tree") or {}
    if "steps" in tree:
        tree["risk"] = scenarios(base,tree["cost"],tree["revenue"],tree["coverage"],
                                 max_cost=tree.get("max_cost"),risky=tree["estimated"])
    for row in sim.get("ranked", []):
        method = sim["methods"][row["method"]]
        cost = method.get("cost")
        if cost is None:
            continue
        coverage = row.get("coverage",row["probability"])
        revenue = row["ev"]+base+cost if row.get("outcomes") else row["price"]*coverage
        row["risk"] = scenarios(base,cost,revenue,coverage,miss=row.get("miss"),
                                risky=row.get("estimated") or row.get("profit_chance",row["probability"]) < .1)
    if odds and not odds.missing:
        for row in card["routes"]:
            if row.get("ev") is not None and row.get("hit") is not None and row.get("cost") is not None:
                row["risk"] = scenarios(base,row["cost"],row["ev"]+base+row["cost"],row["hit"],
                                        risky=not odds.complete or row.get("profit_chance",0) < .1)


def replacement_risks(rows, base):
    if not base:
        return
    for row in rows:
        for prefix in ("plain_", ""):
            if row.get(prefix+"ev") is not None:
                p = row[prefix+"chance"]
                row[prefix+"risk"] = scenarios(base, row[prefix+"cost"], p*row["price"], p, risky=True)
