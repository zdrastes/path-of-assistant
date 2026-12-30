"""Private, time-ordered models for completed sales and 24-hour listing outcomes."""
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
import math
import sqlite3
from statistics import median
import time

from app import craft_cache
from app.market_sources import DAY

current = {}
generation = 0


def clear():
    global current, generation
    generation += 1
    current = {}


@lru_cache(maxsize=1)
def classes():
    from app.craft_odds import _tables
    try:
        return {k.casefold(): options[0][0] for k, options in _tables()[0].items() if len(options) == 1}
    except (OSError, ValueError, KeyError):
        return {}


def category(base):
    return classes().get(base) or "base:" + base


def utility(rolls):
    from app.sale_demand import _resistances
    clean = {k:v for k,v in rolls.items() if isinstance(v,(float,int)) and 0 < v < 1e9}
    res = _resistances(clean)
    if res:
        for element in ("fire resistance","cold resistance","lightning resistance","all elemental resistances"):
            clean.pop("+#% to " + element,None)
        clean.setdefault("elemental_res",res)
    return clean


def similarity(peer, own, wanted):
    if (peer["rarity"] != own["rarity"] or peer["corrupted"] != own["corrupted"]
            or peer.get("unique") or own["unique"] or own["rarity"] not in ("rare","magic")
            or category(peer["base"]) != category(own["base"])):
        return 0
    values, rolls = utility(wanted), utility(peer["rolls"])
    if len(values) < 2:
        return 0
    scores = []
    for key,value in values.items():
        other = rolls.get(key,0)
        if not other or (key == "sockets" or "level of all" in key or "(implicit)" in key) and other < value:
            return 0
        ratio = min(other,value)/max(other,value)
        if ratio < .7:
            return 0
        scores.append(ratio)
    # Different inherent base bonuses and unobserved mods still carry risk.
    return .65 * math.prod(scores)**(1/len(scores)) if sum(scores)/len(scores) >= .83 else 0


def enrich(records):
    """Run on the existing feedback thread. Use only prices known at the event."""
    if not records:
        return []
    series = defaultdict(list)
    try:
        path = craft_cache._path().with_suffix(".training.sqlite3")
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.015)) as db:
            for league in {r["league"] for r in records}:
                for unit,at,ex,src in db.execute(
                        "SELECT name,at,ex,source FROM external_prices WHERE league=? AND "
                        "(source='scout' OR (source='ggg' AND volume>=10)) ORDER BY at", (league,)):
                    # An hourly aggregate is only observable at the end of its hour.
                    series[league,unit,src].append((at + (3600 if src=="ggg" else 0),ex))
    except (OSError,sqlite3.Error):
        pass

    def convert(row, stamp):
        if not stamp:
            return None
        if row["currency"] == "exalted":
            return row["amount"]
        for src,age in (("ggg",7200),("scout",30*3600)):
            rates = series[row["league"],row["currency"],src]
            i = bisect_right(rates,(stamp,math.inf))-1
            if i>=0 and stamp-rates[i][0] <= age and rates[i][1]>0:
                return row["amount"]*rates[i][1]
        return None

    classes()
    return [dict(r, sale_ex=convert(r,r["at"]) if r["sold"] else None,
                 ask_ex=convert(r,r.get("listed"))) for r in records]


def amount(row, unit, rates, field):
    ex = row.get(field)
    rate = 1 if unit == "exalted" else rates.get(unit)
    if ex and rate:
        return ex/rate
    # Without a historical conversion, compare native quotes only.
    return row["amount"] if unit == row["currency"] else None


def factor(center, prices, outcomes):
    # Sparse observations can move a quote slightly, never anchor it on a lone outlier.
    used = prices if len(prices)>=3 else [p for p in prices if .25 <= p[0]/center <= 4]
    mass = sum(w for _,w,_ in used)
    weight = min(.60, mass/(mass+4))
    ratio = 1.
    if used:
        cumulative = 0.
        for value,w,_ in sorted(used,key=lambda x:x[0]):
            cumulative += w
            if cumulative >= mass/2:
                ratio += weight*(value/center-1)
                break
    if outcomes:
        total = sum(w for _,w,_ in outcomes)
        wins = sum(w for won,w,_ in outcomes if won)
        if 3*wins <= total:
            ratio = min(ratio, 1-min(.10,.04*total))
    limit = .20 if len(used)>=3 or len(outcomes)>=3 else .05
    return max(1-limit,min(1+limit,ratio)),weight,used


def family(category):
    kind = category.split("_")[0]
    if kind in ("Rings","Amulets","Belts"):
        return "jewellery"
    if kind in ("Helmets","Gloves","Boots","Body","Shields"):
        return "armour"
    if category.startswith(("One_Hand_","Two_Hand_")) or kind in ("Daggers","Spears","Quarterstaves"):
        return "melee"
    if kind in ("Crossbows","Bows"):
        return "ranged"
    if kind in ("Wands","Staves","Sceptres","Foci"):
        return "caster"
    return category


def family_weight(label,groups,demand):
    """Only borrow support where both the target and its wider family beat the control."""
    from statistics import mean
    from app.sale_ensemble import weight
    local = groups[label]
    if not 2<=len(local)<(6 if demand else 5):
        return 0
    rarity,kind = label.split("/",1)
    if rarity=="unique" or mean(e for e,_,_ in local)>=.9*mean(c for _,c,_ in local):
        return 0
    pooled = [row for key,rows in groups.items() if key.startswith(rarity+"/")
              and family(key.split("/",1)[1])==family(kind) for row in rows]
    if len(pooled)<8:
        return 0
    err,ctrl,y = zip(*pooled)
    if demand:
        return .06 if len(set(y))==2 and mean(err)<=.24 and mean(err)<.9*mean(ctrl) else 0
    return min(.08,weight(err,ctrl)) if median([r[0] for r in local])<=.35 else 0


def features(profile, ask=None):
    raw = profile["rolls"]
    values = utility(raw)
    base = profile["base"]
    data = {"base:"+base:1, "class:"+category(base):1, "rarity:"+profile["rarity"]:1,
            "corrupted":int(profile["corrupted"]), "ilvl":profile.get("level") or 0,
            "rune_lines":profile.get("runes") or 0,
            "modifiable":int(not profile["corrupted"] and profile["rarity"] in ("normal","magic","rare"))}
    def total(*keys):
        return math.log1p(sum(values.get(key,0) for key in keys))
    life = total("+# to maximum life")
    defence = total("armour","evasion_rating","energy_shield")
    damage = total("pDPS","eDPS","DPS")
    data.update(defence=defence, life_res=life*total("elemental_res","+#% to chaos resistance"),
                life_defence=life*defence, damage_speed=damage*total("#% increased attack speed"),
                skill_levels=math.log1p(sum(v for k,v in values.items() if "level of all" in k)))
    data["family:"+family(category(base))] = 1
    if profile["unique"]:
        data["unique:"+profile["unique"]] = 1
    for k,v in values.items():
        data["roll:"+k] = math.log1p(v)
    # Model co-occurrence separately from individual rolls and tree interactions.
    keys = sorted(values)[:12]
    for i,k in enumerate(keys):
        for other in keys[i+1:]:
            data["pair:"+k+"|"+other] = min(data["roll:"+k],data["roll:"+other])
    if ask is not None:
        data["ask"] = math.log1p(ask)
    return data


def datasets(records, league, *, decisions=False):
    prices, demand = [], []
    for r in records:
        if r["league"] != league:
            continue
        if r["sold"] and r.get("sale_ex"):
            prices.append((r["at"],features(r["profile"]),math.log(r["sale_ex"])) + ((r.get("listed"),) if decisions else ()))
        if r["outcome"] is not None and r.get("ask_ex"):
            # Start of exposure is the decision time. Keep labels unavailable until observed.
            stamp = min(r["at"],r["listed"]+DAY) if r["sold"] else r["listed"]+DAY
            demand.append((stamp,features(r["profile"],r["ask_ex"]),int(r["outcome"])) + ((r["listed"],) if decisions else ()))
    return sorted(prices,key=lambda r:r[0]),sorted(demand,key=lambda r:r[0])


def folds(rows):
    # Expanding window, with all equal timestamps in the same validation block.
    i = 12
    step = max(1,math.ceil((len(rows)-12)/22))
    while i<len(rows) and rows[i-1][0]==rows[i][0]:
        i += 1
    while i<len(rows):
        end = min(len(rows),i+step)
        while end<len(rows) and rows[end-1][0]==rows[end][0]:
            end += 1
        yield rows[:i],rows[i:end]
        i = end


def prospective(rows):
    # Some labels arrive after later items have already been listed. A chronological
    # split on outcome timestamps alone would train on information from the future.
    for past,test in folds(rows):
        batch = [r for r in test if len(r)==3 or r[3] and 0<r[3]<=r[0]]
        if not batch:
            continue
        cutoff = min(r[3] if len(r)>3 else r[0] for r in batch)
        yield [r[:3] for r in past if r[0]<cutoff], [r[:3] for r in batch], cutoff


def fit_tree(sample, now, regressor, demand=False):
    if len(sample)<8 or len({r[2] for r in sample})<2:
        return None, []
    counts = Counter(k for _,f,_ in sample for k in f)
    keys = [k for k,n in counts.most_common(160) if n>=2]
    x = [[f.get(k,0) for k in keys] for _,f,_ in sample]
    if len(set(map(tuple,x)))<2:
        return None, keys
    model = regressor(iterations=45 if demand else 30,depth=3 if demand else 2,learning_rate=.07,
                      loss_function="RMSE" if demand else "MAE",thread_count=1,random_seed=42,
                      verbose=False,allow_writing_files=False)
    model.fit(x,[r[2] for r in sample],sample_weight=[.5**(max(0,now-r[0])/(14*DAY)) for r in sample])
    return model,keys


def train(rows, now, regressor, demand=False):
    from app.price_training import export_trees
    from app.sale_ensemble import weight
    from statistics import mean
    report = dict(count=len(rows), tested=0, active=False)
    if len(rows)<12:
        return report
    errors, controls, mistakes = [], [], []
    groups = defaultdict(list)
    for past,test,cutoff in prospective(rows):
        model,keys = fit_tree(past,cutoff,regressor,demand)
        if model is None:
            continue
        old = [r[2] for r in past]
        base = mean(old) if demand else median(old)
        preds = model.predict([[f.get(k,0) for k in keys] for _,f,_ in test],thread_count=1)
        for (stamp,values,actual),pred in zip(test,preds):
            def loss(p):
                return (min(1,max(0,p))-actual)**2 if demand else abs(math.exp(p-actual)-1)
            errors.append(float(loss(pred)))
            controls.append(float(loss(base)))

            label = next(k[7:] for k in values if k.startswith("rarity:")) + "/" + next(k[6:] for k in values if k.startswith("class:"))
            groups[label].append((errors[-1],controls[-1],actual))
            if not demand:
                # Diagnostics are out of sample. Zeroing one feature family is a sensitivity
                # check, not an assertion that the mod caused the observed sale price.
                base_name=next(k[5:] for k in values if k.startswith("base:"))
                cols=[k for k in keys if k.startswith("roll:") and k in values][:12]
                impact=[]
                if cols:
                    probes=[[values.get(k,0) if k!=col and not (k.startswith("pair:") and col[5:] in k)
                             else 0 for k in keys] for col in cols]
                    alternatives=model.predict(probes,thread_count=1)
                    impact=sorted(((abs(float(pred-v)),k[5:]) for v,k in zip(alternatives,cols)
                                   if abs(pred-v)>.001),reverse=True)
                mistakes.append(dict(base=base_name,at=stamp,predicted=round(math.exp(pred),4),
                                     actual=round(math.exp(actual),4),error=round(errors[-1],4),
                                     factors=[k for _,k in impact[:3]]))
    report["tested"] = len(errors)
    if errors:
        score = mean if demand else median
        report.update(error=round(score(errors),4),baseline=round(score(controls),4),
                      mean_error=round(mean(errors),4),mean_baseline=round(mean(controls),4))
    if mistakes:
        report["errors"] = sorted(mistakes,key=lambda r:-r["error"])[:10]
    weights,borrowed = {},set()
    for label,results in groups.items():
        err,ctrl,y = zip(*results)
        if demand:
            w = min(.35,len(y)/50) if len(y)>=6 and len(set(y))==2 and mean(err)<.9*mean(ctrl) and mean(err)<=.24 else 0
        else:
            w = weight(err,ctrl)
        if not w:
            w = family_weight(label,groups,demand)
            if w:
                borrowed.add(label)
        if w:
            weights[label] = round(w,4)
    model,keys = fit_tree([r[:3] for r in rows],now,regressor,demand)
    report["trained"] = model is not None
    report["groups"] = {k:dict(n=len(v),weight=weights.get(k,0),pooled=k in borrowed) for k,v in groups.items()}
    if weights and model is not None:
        report["active"] = True
        report["model"] = export_trees(model,keys)
        report["model"]["weights"] = weights
    return report


def learn(records, league, now, regressor, archive=None):
    from app import sale_ensemble
    records=[r for r in records if r.get("league")==league and not r.get("imported")
             and 0<r.get("at",0)<=now and (not r.get("listed") or r["listed"]<=now)]
    prices,demand = datasets(records,league,decisions=True)
    mix = sale_ensemble.learn([r for r in records if r["league"]==league],archive or {},now,regressor)
    return dict(league=league,at=now,price=train(prices,now,regressor),
                demand=train(demand,now,regressor,True),ensemble=mix,
                converted=sum(r["league"]==league and r["sold"] and bool(r.get("sale_ex"))
                              and r["currency"]!="exalted" for r in records))


def report(league):
    snapshot = current
    if snapshot.get("league") != league or not 0 <= time.time()-snapshot["at"] < DAY:
        return None
    return {**snapshot, **{k:{f:v for f,v in snapshot.get(k,{}).items() if f not in ("model","runtime")}
                           for k in ("price","demand","ensemble")}}


def influence(league, task, profile):
    from app.sale_ensemble import segment
    if current.get("league")!=league or not 0 <= time.time()-current.get("at",0)<DAY:
        return 0
    return current.get(task,{}).get("model",{}).get("weights",{}).get(segment(profile),0)


def predict(league, task, profile, ask=None):
    snapshot = current
    if snapshot.get("league") != league or not 0 <= time.time()-snapshot["at"] < DAY:
        return None
    model = snapshot.get(task,{}).get("model")
    if not model or ("weights" in model and not influence(league,task,profile)):
        return None
    value = score_tree(model,features(profile,ask))
    return math.exp(value) if task=="price" else max(0,min(1,value))


def score_tree(model, values):
    x = [values.get(k,0) for k in model["keys"]]
    total = sum(leaves[sum((x[k]>b)<<i for i,(k,b) in enumerate(splits))] for splits,leaves in model["trees"])
    return model["bias"] + model["scale"]*total
