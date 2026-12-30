"""Bounded local shortlist. No polling trade, seller names or automatic purchases."""
from collections import defaultdict
from statistics import median_low
import time

from app import market_watch, market_journal, market_sources, merchant_learning
from app.functional_peers import close_enough


def comparable(a,b):
    if any(a[k]!=b[k] for k in ("base","rarity","implicit","traits","sockets")):
        return False
    if a.get("quality")!=b.get("quality") or not close_enough(a["equipment"],b["equipment"]) or not close_enough(b["equipment"],a["equipment"]):
        return False
    if a["rarity"]=="normal":
        return a["level"]==b["level"] and bool(a["level"])
    import re
    def fixed(row):
        return sorted(re.sub(r"\d+(?:\.\d+)?","#",line) if len(re.findall(r"\d+(?:\.\d+)?",line))==1 else line for line in row["mods"])
    if fixed(a)!=fixed(b):
        return False
    x,y=a["rolls"],b["rolls"]
    return (len(x)>=2 and x.keys()==y.keys() and len(a["mods"])==len(b["mods"])
            and all(abs(x[k]-v)<=.15*abs(v) for k,v in y.items())
            )


def suitable(a,profile,plan):
    groups=profile.get("groups") or {}
    rolls=profile.get("rolls") or {}
    if (not groups or profile.get("corrupted") or sorted(groups.get("implicit",[]))!=a["implicit"]
            or groups.get("rune") or rolls.get("sockets",0)!=a["sockets"]):
        return False
    from app.functional_peers import listing
    if (listing(dict(implicitMods=a["implicit"],grantedSkills=groups.get("skill",[]))) or [])!=a["traits"]:
        return False
    rarity=a["rarity"]
    if "outcome" in plan:
        rarity,k,low,high=plan["outcome"]
        if not low<=rolls.get(k,float("-inf"))<=high:
            return False
    return (profile.get("rarity")==rarity and len(groups.get("explicit",[]))==len(a["mods"])+int("outcome" in plan)
            and all(k in rolls and abs(rolls[k]-v)<=.2*abs(v) for k,v in a["rolls"].items()))


def bargains(windows, excluded, rates, recipes, demand, now):
    seen=set(excluded)
    for url,at,rows in windows:
        if not 0<=now-at<=900:
            continue
        prices={}
        for row in rows:
            cost=row["amount"]*rates.get(row["currency"],0)
            if cost and row["ref"] not in excluded:
                prices[row["ref"]]=cost
        for a in rows:
            key=a["ref"]
            if key in seen or key not in prices:
                continue
            seen.add(key)
            peers={}
            for b in rows:
                if b["ref"]==key or b["ref"] not in prices or b["seller"]==a["seller"] or not comparable(a,b):
                    continue
                peers[b["seller"]]=min(peers.get(b["seller"],float("inf")),prices[b["ref"]])
            if len(peers)<3:
                continue
            buy=prices[key]
            target=median_low(sorted(peers.values())[:max(3,len(peers)//2)])
            plans=[dict(kind="flip",target=target,cost=0,chance=1,miss=0)]
            for r in recipes:
                if (r.get("cost") and not r.get("estimated") and r.get("level") and 0<=now-r["at"]<=3600
                        and all(r[k]==a[k] for k in ("base","level","rarity","mods"))
                        and not a["quality"] and not a["traits"] and r.get("implicit")==a["implicit"]
                        and r.get("sockets")==a["sockets"] and r.get("outcome")):
                    plans.append(dict(kind="upgrade",target=r["hit"],cost=r["cost"],chance=r["chance"],
                                      miss=r["miss"],outcome=r["outcome"],units=r["units"],goal=r["target"]))
            best=None
            for plan in plans:
                p=plan["chance"]
                # Conservative reserve for undercutting. Never count the candidate as its own exit.
                net=.9*(p*plan["target"]+(1-p)*plan["miss"])-buy-plan["cost"]
                if net<=0 or (best and net<=best["profit"]):
                    continue
                outcomes=[won for price,won,profile in demand.get(a["base"].casefold(),[])
                          if .7*plan["target"]<=price<=1.3*plan["target"] and suitable(a,profile,plan)]
                if len(outcomes)<2 or not any(outcomes) or sum(outcomes)*2<len(outcomes):
                    continue
                best=dict(**plan,profit=round(net,4),buy=buy,amount=a["amount"],currency=a["currency"],
                          peers=len(peers),wins=sum(outcomes),n=len(outcomes),at=at,base=a["base"],
                          name=a["name"],url=url)
            if best:
                yield best


def dashboard(data,analysis,league,now=None,history=()):
    now=now or time.time()
    rates={**market_sources.cached(league),"exalted":1}
    receipts=[r for r in data.get("sales",{}).values() if r["league"]==league and 0<=now-r["sold"]<=86400]
    expenses=sum(c for at,_,c,_ in market_journal.expenses(league) if 0<=now-at<=86400)
    income=sum(r["amount"]*rates.get(r["currency"],0) for r in receipts)
    unknown=sum(not rates.get(r["currency"]) for r in receipts)
    demand=defaultdict(list)
    for row in merchant_learning.examples(data,now):
        if row["league"]==league and row.get("outcome") is not None:
            demand[row["profile"]["base"].casefold()].append((row["amount"]*rates.get(row["currency"],0),row["outcome"],row["profile"]))
    excluded={k.partition(":")[0] for group in ("sales","offers") for k in data.get(group,{})}
    newer={}
    for entry in history:
        if ((entry.get("sale") or {}).get("market") or {}).get("league")==league:
            base=entry.get("roll_base") or entry.get("base")
            newer[base]=max(newer.get(base,0),entry["at"])
    actions=list(bargains(market_watch.recent(league,now),excluded,rates,market_journal.recipes(league,now),demand,now))
    snap=data.get("stash") or {}
    fresh=bool(data.get("paired") and snap.get("league")==league and not snap.get("partial")
               and snap.get("at") and 0<=now-snap["at"]<=1800)
    if fresh and analysis.get("stamp")==snap["at"] and analysis.get("league")==league:
        for key in dict.fromkeys(snap.get("periods",[])):
            item=data["offers"].get(key)
            r=analysis.get("reviews",{}).get(key,{})
            if (not item or item.get("missing") or item["seen"]!=snap["at"]
                    or r.get("action") not in ("lower","raise","craft","remove")):
                continue
            d=(r.get("demand") or {}).get("24",{})
            actions.append(dict(kind=r["action"],name=item.get("name"),base=item["base"],at=r["at"],
                amount=r.get("amount"),currency=r.get("currency"),peers=r.get("count") or 0,
                wins=d.get("wins",0),n=d.get("n",0),units=r.get("units"),profit=r.get("margin"),
                gap=abs((r.get("ask") or 0)-(r.get("market") or 0))))
    def rank(r):
        value=r.get("profit") or r.get("gap") or .1
        return value*(1+r["wins"])/(2+r["n"])*min(1,(1+r["peers"])/5)*r.get("chance",1)/(1+(now-r["at"])/900)
    actions=[r for r in actions if r["at"]>=newer.get(r["base"],0)]
    actions.sort(key=rank,reverse=True)
    return dict(league=league,actions=actions[:5],income=income,expenses=expenses,unknown=unknown,
                sales=len(receipts),fresh=fresh,at=snap.get("at") if snap.get("league")==league else None)
