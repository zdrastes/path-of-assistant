"""Private sale-to-market comparisons. No live queries or seller identifiers."""
from collections import defaultdict
import math
import time
from statistics import median, mean

from app import receipt_model as rm
from app.market_sources import DAY


def segment(profile):
    return profile["rarity"] + "/" + rm.category(profile["base"])


def from_history(offer, history):
    p = offer["profile"]
    # A name alone (especially an unnamed normal base) is not an item fingerprint.
    for row in history:
        at = max(row["at"],row.get("observed_at",0))
        if not 0 < offer["indexed"]-at <= DAY:
            continue
        if (row.get("roll_base") or row.get("base","")).casefold()!=p["base"]:
            continue
        rolls = row.get("roll_key") or {}
        if len(rolls)<2 or not all(p["rolls"].get(k)==v for k,v in rolls.items()):
            continue
        sale = row["sale"]
        group = (sale.get("outlook") or {}).get("group")
        if group and (str(group[1]).lower()!=p["rarity"] or bool(group[3])!=p["corrupted"]):
            continue
        if p.get("unique") and (not group or str(group[2]).casefold()!=p["unique"]):
            continue
        market = sale.get("market") or {}
        if market.get("league")!=offer["league"] or any(market.get(k) for k in
                ("error","broad","similar","saved_age","reference_count")):
            continue
        price = market.get("price") or {}
        quote = (market.get("plans") or {}).get((sale.get("outlook") or {}).get("pick") or "market")
        rates = (sale.get("outlook") or {}).get("rates",{})
        rate = 1 if price.get("currency")=="exalted" else rates.get(price.get("currency"))
        if rate and price.get("median") and price.get("listings",0)>=5 and quote:
            return dict(ex=price["median"]*rate, at=at, suggested=quote, source="appraisal")


def normal_price(profile, rows):
    level = profile.get("level")
    if not level:
        return None
    sockets = profile["rolls"].get("sockets",0)
    prices = sorted(row["ex"] for row in rows if row.get("item_level") and
                    abs(row["item_level"]-level)<=4 and row.get("ex",0)>0 and
                    (row.get("equipment") or {}).get("sockets",0)>=sockets)
    if len(prices)>=4 and prices[3*len(prices)//4]<=5*prices[len(prices)//4]:
        return median(prices)


def special_prices(pending,league):
    """Match normal bases by level and unique items by both name and base."""
    import sqlite3
    import json
    from contextlib import closing
    from app import craft_cache
    path = craft_cache._path()
    for rarity in ("normal","unique"):
        pool = [o for o in pending if not o.get("anchor") and o["profile"]["rarity"]==rarity
                and not o["profile"]["corrupted"]]
        source = path if rarity=="normal" else path.with_suffix(".training.sqlite3")
        if not pool or not source.exists():
            continue
        try:
            with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True,timeout=.1)) as db:
                if rarity=="unique":
                    for o in pool:
                        p,stamp = o["profile"],o["indexed"]
                        if not p.get("unique"):
                            continue
                        row = db.execute("SELECT at,ex FROM external_prices WHERE league=? AND source='unique' "
                                         "AND name=? AND base=? AND at>=? AND at<? AND ex>0 ORDER BY at DESC LIMIT 1",
                                         (league,p["unique"],p["base"],stamp-DAY,stamp)).fetchone()
                        if row:
                            o["anchor"] = dict(at=row[0],ex=row[1],source="scout")
                else:
                    by_base = defaultdict(list)
                    for o in pool:
                        by_base[o["profile"]["base"]].append(o)
                    for base,at,query,batch in db.execute(
                            "SELECT base,at,query,rows FROM samples WHERE league=? AND rarity='normal' "
                            "AND at>=? ORDER BY at DESC LIMIT 1000",(league,min(o["indexed"] for o in pool)-DAY)):
                        group = by_base.get(base.casefold())
                        if not group or json.loads(query).get("corrupted") is not False:
                            continue
                        rows = json.loads(batch)
                        for o in group:
                            if not o.get("anchor") and 0<o["indexed"]-at<=DAY:
                                price = normal_price(o["profile"],rows)
                                if price:
                                    o["anchor"] = dict(at=at,ex=price,source="archive")
        except sqlite3.Error:
            continue


def nearby(profile, samples, stamp, ask=None):
    from app.local_appraisal import similarity
    own = rm.utility(profile["rolls"])
    peers = []
    for at, other, price in samples:
        if not 0 < stamp-at <= DAY or segment(other)!=segment(profile):
            continue
        if profile["base"]!=other["base"] and not rm.similarity(other,profile,own):
            continue
        values = rm.utility(other["rolls"])
        if any(values.get(k,0)<v for k,v in own.items() if k=="sockets" or "(implicit)" in k):
            continue
        score = similarity(own,values)
        if score>=.6 and (len(own)>=2 or any(k.endswith("DPS") for k in own)):
            peers.append((score,at,price))
    if len(peers)<3:
        return None
    best = sorted(peers,reverse=True)[:12]
    prices = sorted(p for _,_,p in best)
    if prices[3*len(prices)//4]>5*prices[len(prices)//4]:
        return None
    return dict(ex=median(prices),at=max(at for _,at,_ in best),source="archive",count=len(best),
                cheaper=sum(v<ask for v in prices) if ask else None)


def capture(offers, history, league, archive=None):
    """Freeze available references once. Missing evidence is never replaced with the seller's ask."""
    from app.price_training import collect
    pending = [row for row in offers if row.get("profile") and row["league"]==league
               and not row.get("anchor") and row.get("indexed")]
    if not pending:
        return
    for offer in pending:
        anchor = from_history(offer,history)
        if anchor:
            offer["anchor"] = anchor
    special_prices(pending,league)
    pending = [o for o in pending if not o.get("anchor") and o["profile"]["rarity"] in ("rare","magic")]
    if not pending:
        return
    # Look up only pre-listing observations, grouped once per merchant sync.
    groups = defaultdict(list)
    for sample in corpus(archive if archive is not None else collect(league, time.time())):
        groups[segment(sample[1])].append(sample)
    for offer in pending:
        p = offer["profile"]
        if not offer.get("anchor") and not p["corrupted"] and not p.get("unique"):
            anchor = nearby(p,groups[segment(p)],offer["indexed"])
            if anchor:
                offer["anchor"] = anchor


def corpus(groups):
    result = []
    for (_,rarity), rows in groups.items():
        for at,base,rolls,ex in rows:
            profile = dict(base=base.casefold(),rarity=rarity,rolls=rolls,unique="",corrupted=False)
            result.append((at,profile,ex))
    return sorted(result,key=lambda r:r[0])[-6000:]


def before(rows, cutoff):
    return [r for r in rows if r[0]<cutoff]


def reference(row):
    anchor = row.get("anchor") or {}
    if row.get("listed") and 0 < row["listed"]-anchor.get("at",0) <= DAY and anchor.get("ex",0)>0:
        return anchor["ex"]


def relative_rows(records):
    return [(r["at"],rm.features(r["profile"]),math.log(r["sale_ex"]/ref))
            for r in records if r["sold"] and r.get("sale_ex") and (ref:=reference(r))]


def weight(errors, control):
    """A low median cannot excuse catastrophic misses on expensive or cheap items."""
    if len(errors)<5 or median(errors)>.35 or mean(errors)>mean(control) or median(errors)>=.9*median(control):
        return 0.
    gain = 1-median(errors)/max(1e-8,median(control))
    return min(.35, len(errors)/50)*gain


def estimates(profile, stamp, archive, deals, anchor):
    own = segment(profile)
    result = {}
    archive = () if profile["corrupted"] or profile.get("unique") else archive
    near = nearby(profile,archive,stamp)
    if near:
        result["nearest"] = near["ex"]
    same = [value for at,p,value in archive if 0<stamp-at<=DAY and p["base"]==profile["base"]
            and p["rarity"]==profile["rarity"]]
    if len(same)>=4:
        result["base"] = median(same)
    peers = [r for r in deals if r["at"]<stamp and segment(r["profile"])==own and
             r["profile"].get("unique")==profile.get("unique") and r["profile"]["corrupted"]==profile["corrupted"]
             and (r["profile"]["base"]==profile["base"] or rm.similarity(r["profile"],profile,profile["rolls"]))]
    if peers:
        result["sales"] = median(r["sale_ex"] for r in peers)
        ratios = [r["sale_ex"]/ref for r in peers if (ref:=reference(r))]
        if ratios:
            result["ratio"] = anchor*median(ratios)
    return result

def learn(records, groups, now, regressor):
    """Validate each expert against a historical market quote, then freeze a small per-segment blend."""
    from app.price_training import export_trees
    archive = corpus(groups)
    sold = sorted((r for r in records if r["sold"] and r.get("sale_ex")),key=lambda r:r["at"])
    anchored = [r for r in sold if reference(r)]
    relative = relative_rows(anchored)
    scores = defaultdict(list)

    def fitted(pool,cutoff):
        model, keys = rm.fit_tree(pool,cutoff,regressor)
        return export_trees(model,keys) if model is not None else None

    # Archive labels are asks only. Never count them as sales or use an ask from after the forecast.
    asks = [(at,rm.features(p),math.log(price)) for at,p,price in archive]
    validation = sorted(anchored,key=lambda r:r["listed"])[-120:]
    step = max(1,math.ceil(len(validation)/10))
    for start in range(0,len(validation),step):
        batch = validation[start:start+step]
        cutoff = batch[0]["listed"]
        prior = before(archive,cutoff)
        pre = fitted(before(asks,cutoff),cutoff)
        correction = fitted(before(relative,cutoff),cutoff)
        for row in batch:
            p,ref,y = row["profile"],reference(row),row["sale_ex"]
            candidates = estimates(p,row["listed"],prior,sold,ref)
            if pre and not p["corrupted"] and any(segment(q)==segment(p) for _,q,_ in prior):
                candidates["attributes"] = math.exp(rm.score_tree(pre,rm.features(p)))
            if correction:
                candidates["adjustment"] = ref*math.exp(rm.score_tree(correction,rm.features(p)))
            for method,value in candidates.items():
                scores[segment(p),method].append((abs(value/y-1),abs(ref/y-1)))
    weights = defaultdict(dict)
    for (group,method),results in scores.items():
        w = weight(*zip(*results))
        if w:
            weights[group][method] = round(w,4)
    pre = fitted(asks,now)
    correction = fitted(relative,now)
    runtime = dict(attributes=pre,adjustment=correction,archive={},sold={})
    # No disk scans on Alt+E/Alt+Q. Only retain peers for groups with useful experts.
    for sample in archive:
        label = segment(sample[1])
        if label in weights:
            runtime["archive"].setdefault(label,[]).append(sample)
    for r in sold:
        label = segment(r["profile"])
        if label in weights:
            runtime["sold"].setdefault(label,[]).append(r)
    for table in ("sold","archive"):
        for key in runtime[table]:
            runtime[table][key] = runtime[table][key][-100:]
    return dict(asks=len(asks),paired=len(anchored),pretrained=bool(pre),relative=bool(correction),
                weights=dict(weights),runtime=runtime)


def blend(league,profile,center):
    state = rm.current
    if state.get("league")!=league or not 0 <= time.time()-state.get("at",0)<DAY or center<=0:
        return None, []
    mix = state.get("ensemble",{})
    label = segment(profile)
    weights = mix.get("weights",{}).get(label,{})
    runtime = mix.get("runtime",{})
    candidates = {}
    if weights:
        candidates = estimates(profile,time.time(),runtime["archive"].get(label,()),runtime["sold"].get(label,()),center)
        for method in ("attributes","adjustment"):
            if method in weights and runtime.get(method) and (method!="attributes" or not profile["corrupted"]):
                candidates[method] = math.exp(rm.score_tree(runtime[method],rm.features(profile)))
                if method=="adjustment":
                    candidates[method] *= center
    absolute = rm.predict(league,"price",profile)
    if absolute:
        candidates["tree"] = absolute
        weights = {**weights,"tree":rm.influence(league,"price",profile)}
    votes = [(k,weights[k],v/center) for k,v in candidates.items() if weights.get(k) and .5<=v/center<=2]
    if not votes:
        return None, []
    mass = sum(w for _,w,_ in votes)
    # Live evidence retains at least 60% of the vote, even if every expert qualifies.
    estimate = 1+min(.40,mass)*sum(w*(r-1) for _,w,r in votes)/mass
    return estimate,[k for k,_,_ in votes]
