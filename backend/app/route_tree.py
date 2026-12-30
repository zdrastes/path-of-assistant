"""Bounded backward induction on add-only crafts. Stop after any roll; no credit for unpriced leaves."""
from collections import defaultdict
from functools import lru_cache
from itertools import combinations
import time

from app.craft_market import retained
from app.sale_market import outcome_price


def prices(item, batches, index):
    result = {}
    seen = set()
    for rarity, query, stamp, offers in sorted(batches, key=lambda x:-x[2]):
        if not 0 <= time.time()-stamp <= 21600 or rarity not in ("rare","magic") or query.get("corrupted") is not False:
            continue
        grouped = defaultdict(list)
        for row in offers:
            added = retained(item, row)
            if (not added or len(added)>4 or not row.get("ex") or
                    len(added)+len(item.get("explicits") or [])!=row.get("explicit_lines")):
                continue
            goals = []
            for name, value in added.items():
                matches = [i for lo,hi,i in index.get(name,[]) if lo<=value<=hi]
                if len(matches)!=1:
                    break
                goals.append(matches[0])
            else:
                grouped[rarity,tuple(sorted(goals))].append(row["ex"])
        for key, values in grouped.items():
            if key in seen:
                continue
            seen.add(key)
            if price := outcome_price(values):
                result[key] = (price,len(values))
    return result


def solve(pool, rarity, tiers, asks, rates, base, limited=False, *, seconds=.045):
    if not pool or pool.missing or not base or not asks:
        return
    deadline = time.perf_counter()+seconds
    # Only expand prefixes of a priced outcome. Every other legal roll remains in the denominator.
    targets=set()
    for _, goals in asks:
        if time.perf_counter() >= deadline or len(targets)>800:
            return {"reason":"timeout"}
        if len(goals)>4:
            continue
        for n in range(1,len(goals)+1):
            targets.update(combinations(goals,n))
    if len(targets)>800:
        return
    candidates = {i:tiers[i] for state in targets for i in state}
    weights = defaultdict(float)
    for side,group,w,*_ in pool.rolls:
        weights[side,group] += w

    @lru_cache(None)
    def visit(kind, state):
        if time.perf_counter() >= deadline:
            raise TimeoutError
        quote, peers = asks.get((kind,state),(0,0))
        stop = dict(net=quote, revenue=quote, cost=0., coverage=float(bool(quote)), steps=[], peers=peers,
                    max_cost=0., branches=[])
        if len(state)>=4:
            return stop
        occupied = {candidates[i][1] for i in state}
        p = pool.prefixes + sum(candidates[i][0]=="p" for i in state)
        s = pool.suffixes + sum(candidates[i][0]=="s" for i in state)
        actions = []
        if kind=="normal":
            actions.append(("transmute","magic",1))
        if kind=="magic":
            if p+s<2:
                actions.append(("aug","magic",1))
            if not limited:
                actions.append(("regal","rare",3))
        if kind=="rare" and not limited and p+s<6:
            actions.append(("exalted","rare",3))
        best = stop if state else None
        for unit, after, cap in actions:
            if not rates.get(unit):
                continue
            def fits(side, group):
                return group not in occupied and (p if side=="p" else s)<cap
            total = sum(w for (side,group),w in weights.items() if fits(side, group))
            if not total:
                continue
            branches = []
            for goal, (side,group,w) in candidates.items():
                if not fits(side,group):
                    continue
                nxt = tuple(sorted((*state,goal)))
                if nxt not in targets:
                    continue
                child = visit(after,nxt)
                if child and child["net"]>0:
                    branches.append((goal,w/total,child))
            if not branches or sum(b[1] for b in branches)>1.000001:
                continue
            cost = rates[unit]+sum(prob*r["cost"] for _,prob,r in branches)
            revenue = sum(prob*r["revenue"] for _,prob,r in branches)
            coverage = sum(prob*r["coverage"] for _,prob,r in branches)
            # Present a representative branch; EV includes every disjoint continuation.
            i,chance,child = max(branches,key=lambda b:b[1]*b[2]["net"])
            step = dict(unit=unit, cost=rates[unit], goal=i, chance=chance, alternatives=len(branches)-1,
                        ask=child["revenue"] if not child["steps"] else None, peers=child["peers"])
            choices = []
            for idx, prob, next_plan in branches:
                next_state = tuple(sorted((*state, idx)))
                ask = asks.get((after, next_state), (None, 0))[0]
                following = next_plan["steps"]
                choices.append(dict(goal=idx, chance=prob, sell=ask,
                                    unit=following[0]["unit"] if following else None,
                                    cost=following[0]["cost"] if following else 0,
                                    net=next_plan["net"], children=next_plan["branches"]))
            choices.sort(key=lambda c:-c["chance"]*c["net"])
            plan = dict(net=revenue-cost, cost=cost, revenue=revenue, coverage=min(1.,coverage),
                        max_cost=rates[unit]+max(r["max_cost"] for _,_,r in branches),
                        branches=choices, steps=[step,*child["steps"]], peers=peers)
            if best is None or plan["net"]>best["net"]:
                best=plan
        return best
    try:
        result = visit(rarity,())
    except TimeoutError:
        return {"reason":"timeout"}
    if result and result["steps"]:
        # Bound the UI payload independently of the exact calculation. Only
        # expand the most valuable branches. Omitted branches still count in EV.
        def display(choices):
            return [dict(c, children=display(c["children"]), omitted=max(0,len(c["children"])-3))
                    for c in choices[:3]]
        return dict(result, ev=result["net"]-base, base=base, estimated=bool(pool.estimates),
                    branches=display(result["branches"]), omitted=max(0,len(result["branches"])-3),
                    depth=4, states=visit.cache_info().currsize)


def plan(sim, item, pool, batches, rates, base):
    if not pool or pool.missing or not getattr(pool,"rolls",None):
        return {"reason":"weights"}
    from app.craft_simulator import _line
    tiers, index = {}, defaultdict(list)
    for i, g in enumerate(sim["goals"]):
        line = _line(g["mod"])
        if not line or not pool.covers(line[0]):
            continue
        matches = [(s,grp,w) for s,grp,w,*values in pool.rolls if tuple(values)==line and w>0]
        if len(matches)==1:
            tiers[i]=matches[0]
            index[line[0]].append((*line[1:],i))
    # Compact pool for the interactive branch calculator. Keep all alternative weights, even hybrid mods.
    grouped = defaultdict(float)
    for side,group,w,*_ in pool.rolls:
        grouped[side,group] += w
    sim["pool"] = dict(p=pool.prefixes, s=pool.suffixes, tiers=tiers, rarity=item["rarity"].lower(),
                       groups=[(s,g,w) for (s,g),w in grouped.items()],
                       costs={k:rates[k] for k in ("transmute","aug","regal","exalted") if rates.get(k)})
    asks = prices(item,batches,index)
    if not base:
        return {"reason":"base"}
    result = solve(pool, item["rarity"].lower(), tiers, asks, rates, base, sim["limited"])
    return result or {"reason":"prices" if not asks else "route"}
