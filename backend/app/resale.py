"""Background appraisal of a merchant snapshot. No HTTP, CLI calls or game actions."""
from collections import defaultdict
from statistics import median
import math
import time

from app import market_journal, market_sources, receipt_model as rm, sale_ensemble as se
from app.item_profile import market_text
from app.tools.trade_price import _offer_rolls
from app.market_sources import DAY
from app import listing_priority


def normalized(mods):
    return _offer_rolls({"explicitMods":[market_text(s, True) for s in mods]})


def matches(row, item):
    p = row.get("profile") or {}
    if (not p or p.get("corrupted") or item.get("rarity","").lower()!=p["rarity"]
            or not item.get("level") or item["level"]!=row.get("level")
            or item["base"].casefold()!=p["base"]):
        return False
    if "rolls" in item:
        rolls = item["rolls"]
        return len(rolls)>=2 and all(p["rolls"].get(k)==v for k,v in rolls.items())
    # A previous craft idea is useful only for the same starting modifiers.
    mods = sorted(market_text(s,True).casefold() for s in item.get("mods",[]))
    return (mods or p["rarity"]=="normal") and mods==sorted(
        market_text(s,True).casefold() for s in (p.get("groups") or {}).get("explicit",row.get("mods",[])))


def crafted(attempts, receipts):
    """Match confirmed post-craft rolls, never a base or a tentative listing alone."""
    candidates = defaultdict(list)
    for a in attempts:
        hits = [i for i,r in enumerate(receipts) if r.get("indexed") and r.get("sale_ex")
                and a["at"]<=r["indexed"]<=r["sold"] and matches(r,a)]
        if len(hits)==1:
            candidates[hits[0]].append(a)
    results = []
    for i,group in candidates.items():
        if len(group)!=1:
            continue
        a, r = group[0], receipts[i]
        baseline = a.get("baseline")
        results.append(dict(base=a["base"],material=a["material"],cost=a["ex"],sold=r["sold"],
            revenue=r["sale_ex"],baseline=baseline, hours=round((r["sold"]-r["indexed"])/3600,2),
            profit=round(r["sale_ex"]-a["ex"]-baseline,4) if baseline is not None else None))
    return sorted(results,key=lambda r:-r["sold"])


def quote(value,ask,rates,action):
    options = []
    for unit in ("exalted","regal","chaos","divine"):
        rate = rates.get(unit)
        if not rate:
            continue
        amount = max(1,math.floor(value/rate+.5))
        ex = rate*amount
        if abs(ex-value)<=value*.15 and (ex<ask if action=="lower" else ex>ask):
            options.append((abs(ex-value),unit,amount))
    if options:
        _,currency,amount = min(options)
        return dict(currency=currency,amount=amount)
    return dict(action="review")


def review(o, peers, recipes, rates, now, special=None, outcomes=()):
    p = o.get("profile")
    periods = o.get("prices") or []
    start = max(o["indexed"],periods[-1]["at"] if len(periods)>1 else 0)
    age = max(0,o["seen"]-start)
    result = dict(at=now,action="review",changes=max(0,len(periods)-1),
                  checkpoints=[h for h in (24,48,72) if age>=h*3600])
    stale = not 0<=now-o["seen"]<=1800
    if stale:
        result["action"]="stale"
    if not p:
        return result
    rate = rates.get(o["currency"])
    ask = rate*o["amount"] if rate else None
    if ask:
        result["ask"]=ask
    if not p["corrupted"] and p["rarity"] in ("rare","magic"):
        # Exclude an identical roll vector at the seller's own price after indexing.
        pool = [(at,q,v) for at,q,v in peers if at<o["indexed"] or not (
                p["base"]==q["base"] and ask and abs(v/ask-1)<.01 and p["rolls"]==q["rolls"])]
        special = se.nearby(p,pool,now,ask=ask)
    elif p["corrupted"]:
        special = None
    if not special and not p["corrupted"] and p["rarity"] in ("rare","magic"):
        # A category price range is context only, never input to a repricing decision.
        recent = [(at,q,v) for at,q,v in pool if 0<now-at<=DAY]
        same = [v for _,q,v in recent if q["base"]==p["base"]]
        values = sorted(same if len(same)>=3 else [v for _,_,v in recent])
        if len(values)>=(3 if len(same)>=3 else 5):
            n = len(values)
            result["range"] = dict(low=values[n//4],high=values[3*n//4],n=n,base=len(same)>=3)
    if o.get("anchor"):
        result["original"]=o["anchor"]["ex"]
    if special:
        result.update(market=special["ex"],observed=special["at"],source=special["source"],
                      count=special.get("count"),cheaper=special.get("cheaper"))
    if ask:
        comparable = [r for r in outcomes if r.get("ask_ex") and .8<=r["ask_ex"]/ask<=1.2
                      and r["profile"]["base"]==p["base"] and r["profile"].get("unique")==p.get("unique")
                      and p["corrupted"]==r["profile"]["corrupted"]
                      and (p["rarity"] in ("normal","unique") or rm.similarity(r["profile"],p,p["rolls"]))]
        result["demand"] = {}
        for h in ("24","48","72"):
            y=[r["horizons"][h] for r in comparable if h in r.get("horizons",{})]
            if y:
                result["demand"][h] = dict(wins=sum(y),n=len(y))
    if stale:
        return result
    if len(periods)>1 and (age<DAY or not special or special["at"]<=periods[-1]["at"]):
        result.update(action="keep",cooldown=True)
        return result
    recipe = next((r for r in recipes if r["margin"]>0 and not r.get("estimated") and matches(o,r)),None)
    if recipe:
        result.update(action="craft",margin=recipe["margin"],units=recipe["units"])
    elif special and ask and 0<=now-special["at"]<=6*3600:
        value = special["ex"]
        floor = rates.get("regal")
        if (floor and age>=7*DAY and ask<=floor and value<=floor and (special.get("count") or 0)>=5
                and not (result.get("demand",{}).get("24") or {}).get("wins")):
            result["action"]="remove"
        elif ask<.8*value or (ask>1.2*value and age>=DAY):
            result["action"]="raise" if ask<.8*value else "lower"
            result.update(quote(value,ask,rates,result["action"]))
        else:
            result["action"]="keep"
    return result


def build(data, league, archive, now=None):
    from app.merchant_learning import examples
    now = now or int(time.time())
    snapshot = data.get("stash") or {}
    rows = {k:data["offers"][k] for k in listing_priority.current(data,snapshot.get("periods",[]),league)}
    samples = defaultdict(list)
    for sample in se.corpus(archive):
        samples[se.segment(sample[1])].append(sample)
    specials = {k:{**o,"anchor":None,"indexed":now} for k,o in rows.items()
                if (o.get("profile") or {}).get("rarity") in ("unique","normal")}
    se.special_prices(list(specials.values()),league)
    rates = {**market_sources.cached(league),"exalted":1}
    recipes = market_journal.recipes(league,now)
    trials = defaultdict(list)
    sold = []
    sales = [r for r in data.get("sales",{}).values() if r["league"]==league and 0<=now-r["sold"]<30*DAY]
    for r in rm.enrich(examples(data,now)):
        if r["league"]==league:
            trials[se.segment(r["profile"])].append(r)
    attempts = market_journal.craft_steps(league,now)
    if attempts:
        for r in rm.enrich([dict(s,sold=True,at=s["sold"],listed=s.get("indexed")) for s in sales]):
            sold.append({**r,"sold":r["at"]})
    from app import listing_forecast, listing_reference, model_observations, market_library
    market_library.remember(data, league, now, rates)
    records = model_observations.training(data, now)[0] if any(not (o.get("auto_forecast") or {}).get("price") for o in rows.values()) else []
    index = None
    reviews = {}
    for key,o in rows.items():
        label = se.segment(o["profile"]) if o.get("profile") else ""
        reviews[key] = review(o,samples[label],recipes,rates,now,specials.get(key,{}).get("anchor"),trials[label])
        forecast = o.get("auto_forecast") or listing_forecast.estimate(o, records, samples[label], rates, now)
        if forecast:
            reviews[key]["auto_forecast"] = forecast
        if not (forecast or {}).get("price"):
            if index is None:
                index = listing_reference.Index(league, now, records, samples)
            reviews[key]["reference"] = index.lookup(o)
        if snapshot.get("partial"):
            reviews[key]["action"]="stale"
        listing_priority.priority(reviews[key],o,key)
    return dict(sorted(reviews.items(),key=lambda entry:-entry[1]["priority"])),crafted(attempts,sold)
