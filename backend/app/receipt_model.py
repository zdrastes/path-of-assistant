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


def features(profile, ask=None):
    raw = profile["rolls"]
    values = utility(raw)
    base = profile["base"]
    data = {"base:"+base:1, "class:"+category(base):1, "rarity:"+profile["rarity"]:1,
            "corrupted":int(profile["corrupted"]), "mods":len(values)}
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


def datasets(records, league):
    prices, demand = [], []
    for r in records:
        if r["league"] != league:
            continue
        if r["sold"] and r.get("sale_ex"):
            prices.append((r["at"],features(r["profile"]),math.log(r["sale_ex"])))
        if r["outcome"] is not None and r.get("ask_ex"):
            # Start of exposure is the decision time. Keep labels unavailable until observed.
            stamp = min(r["at"],r["listed"]+DAY) if r["sold"] else r["listed"]+DAY
            demand.append((stamp,features(r["profile"],r["ask_ex"]),int(r["outcome"])))
    return sorted(prices,key=lambda r:r[0]),sorted(demand,key=lambda r:r[0])


def train(rows, now, regressor, demand=False):
    from app.price_training import export_trees
    report = dict(count=len(rows), tested=0, active=False)
    if len(rows)<12 or len({r[2] for r in rows})<2:
        return report
    split = rows[int(.8*len(rows))][0]
    train_rows = [r for r in rows if r[0] < split]
    test_rows = [r for r in rows if r[0] >= split]

    def fit(sample):
        counts = Counter(k for _,f,_ in sample for k in f)
        keys = [k for k,n in counts.most_common(160) if n>=2]
        x = [[f.get(k,0) for k in keys] for _,f,_ in sample]
        if len(set(map(tuple,x)))<2 or len({r[2] for r in sample})<2:
            return None, keys
        model = regressor(iterations=60,depth=4,learning_rate=.07,thread_count=1,random_seed=42,
                          verbose=False,allow_writing_files=False)
        model.fit(x,[r[2] for r in sample],sample_weight=[.5**(max(0,now-r[0])/(14*DAY)) for r in sample])
        return model,keys

    model,keys = fit(train_rows)
    if model is not None and len(train_rows)>=8:
        predictions = model.predict([[f.get(k,0) for k in keys] for _,f,_ in test_rows],thread_count=1)
        actual = [r[2] for r in test_rows]
        past = [r[2] for r in train_rows]
        baseline = sum(past)/len(past) if demand else median(past)

        def score(pred):
            if demand:
                return sum((min(1,max(0,p))-y)**2 for p,y in zip(pred,actual))/len(actual)
            return median(abs(math.exp(p-y)-1) for p,y in zip(pred,actual))

        error, control = score(predictions), score([baseline]*len(actual))
        report.update(tested=len(actual),error=round(error,4),baseline=round(control,4))
        report["active"] = (len(actual)>=15 and error < .9*control and error <= (.24 if demand else .35)
                            and (not demand or len(set(actual))==2))
    model,keys = fit(rows)
    report["trained"] = model is not None
    if report["active"] and model is not None:
        report["model"] = export_trees(model,keys)
        report["model"]["classes"] = [k for k in keys if k.startswith("class:")]
    return report


def learn(records, league, now, regressor):
    prices,demand = datasets(records,league)
    return dict(league=league,at=now,price=train(prices,now,regressor),
                demand=train(demand,now,regressor,True),
                converted=sum(r["league"]==league and r["sold"] and bool(r.get("sale_ex"))
                              and r["currency"]!="exalted" for r in records))


def report(league):
    snapshot = current
    if snapshot.get("league") != league or not 0 <= time.time()-snapshot["at"] < DAY:
        return None
    return {**snapshot, **{k:{f:v for f,v in snapshot[k].items() if f!="model"} for k in ("price","demand")}}


def predict(league, task, profile, ask=None):
    snapshot = current
    if snapshot.get("league") != league or not 0 <= time.time()-snapshot["at"] < DAY:
        return None
    model = snapshot.get(task,{}).get("model")
    if not model:
        return None
    values = features(profile,ask)
    if "classes" in model and "class:"+category(profile["base"]) not in model["classes"]:
        return None
    x = [values.get(k,0) for k in model["keys"]]
    total = sum(leaves[sum((x[k]>b)<<i for i,(k,b) in enumerate(splits))] for splits,leaves in model["trees"])
    value = model["bias"] + model["scale"]*total
    return math.exp(value) if task=="price" else max(0,min(1,value))
