"""Single CPU background challenger. Separate league, rarity and class; never deserialize Python objects."""
import asyncio
from collections import Counter, defaultdict
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
import time

from app import craft_cache, local_appraisal as knn, receipt_model
from app.market_sources import DAY, connect, prepare
from app.training_data import imported

BACKEND = Path(__file__).resolve().parents[1]
MIN_ROWS = 60
WAKE = asyncio.Event()
running = False
error = None


def collect(league, now):
    groups = defaultdict(dict)
    def add(category, rarity, base, at, features, ex):
        if not category or rarity not in ("rare", "magic") or not base or not features or not .001 <= ex < 1e9:
            return
        key = (base, tuple(sorted(features.items())))
        bucket = groups[category, rarity]
        if key not in bucket or bucket[key][0] < at:
            bucket[key] = (at, base, features, ex)

    path = craft_cache._path()
    if path.exists():
        with closing(sqlite3.connect(path, timeout=.2)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='samples'").fetchone():
                for base, rarity, query, at, batch in db.execute(
                        "SELECT base,rarity,query,at,rows FROM samples WHERE league=? AND at BETWEEN ? AND ? "
                        "ORDER BY at DESC LIMIT 5000", (league, now-30*DAY, now)):
                    spec = json.loads(query)
                    if spec.get("corrupted") is not False:
                        continue
                    for row in json.loads(batch):
                        features = knn._features(row.get("rolls"), row.get("equipment"), row.get("ranges"))
                        add(spec.get("category"), rarity, base, at, features, row["ex"])
    for kind, category, base, rarity, at, encoded, ex, _ in imported(league, now):
        if kind == "ask":
            add(category, rarity, base, at, json.loads(encoded), ex)
    return {k: sorted(v.values(), key=lambda row: row[0]) for k,v in groups.items()}


def vector(keys, base, features):
    return [int(base == key[5:]) if key.startswith("base:") else features.get(key, 0) for key in keys]


def fit(rows, now, regressor):
    # No snapshot or fingerprint can appear on both sides of the time split.
    report = {"count": len(rows), "tested": 0}
    if len(rows) < MIN_ROWS:
        return report
    cutoff = rows[int(.8*len(rows))][0]
    train = [r for r in rows if r[0] < cutoff][-3000:]
    test = [r for r in rows if r[0] >= cutoff][:80]
    if len(train) < 40 or len(test) < 10:
        return report
    counts = Counter(k for _,base,values,_ in train for k in [*values, "base:"+base])
    keys = [k for k,n in counts.most_common(100) if 3 <= n and not (k.startswith("base:") and n == len(train))]
    if not keys or len({r[3] for r in train}) < 2:
        return report
    x = [vector(keys,b,f) for _,b,f,_ in train]
    if len(set(map(tuple,x))) < 2:
        return report
    model = regressor(iterations=70, depth=4, thread_count=1, random_seed=42, verbose=False, allow_writing_files=False)
    model.fit(x, [math.log(row[3]) for row in train],
              sample_weight=[.5**((now-row[0])/(7*DAY)) for row in train])
    actual, challenger, baseline = [], [], []
    estimates = model.predict([vector(keys,b,f) for _,b,f,_ in test], thread_count=1)
    for (stamp, base, own, value), pred in zip(test, estimates):
        peers = []
        for at, b, features, price in train:
            if features.get("sockets",0) < own.get("sockets",0):
                continue
            if any(features.get(k, 0) < v*.75 for k,v in own.items() if k in knn._DPS.values() or "level of all" in k):
                continue
            score = knn.similarity(own, features)
            if score >= .5 and (sum(k in features for k in own) >= 2 or any(k in own for k in knn._DPS.values())):
                peers.append((score**3 * (.5**((stamp-at)/(2*DAY))) * (1 if b == base else .8), price))
        if len(peers) < knn.MIN_PEERS:
            continue
        band = [(p,w) for w,p in sorted(peers, reverse=True)[:25]]
        if knn._quantile(band,.8) > 8 * knn._quantile(band,.2):
            continue
        actual.append(value)
        challenger.append(abs(math.exp(pred)/value-1))
        baseline.append(abs(knn._quantile(band,.5)/value-1))
    report["tested"] = len(actual)
    if not actual:
        return report
    report.update(cat=round(100*median(challenger),2), knn=round(100*median(baseline),2))
    if len(actual) >= 15 and report["cat"] < .9*report["knn"] and report["cat"] <= 35:
        report["model"] = export_trees(model,keys)
    return report


def export_trees(model, keys):
    # Keep only numeric splits for fast dependency-free inference in the overlay.
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder)/"trees.json"
        model.save_model(str(out), format="json")
        data = json.loads(out.read_text(encoding="utf-8"))
    index = {x["feature_index"]: x["flat_feature_index"] for x in data["features_info"]["float_features"]}
    trees = [([(index[s["float_feature_index"]],s["border"]) for s in t["splits"] or []], t["leaf_values"])
             for t in data["oblivious_trees"]]
    scale, bias = data["scale_and_bias"]
    return dict(keys=keys, trees=trees, scale=scale, bias=bias[0])


def run_training(league):
    sys.path.insert(0, str(BACKEND/"ml-runtime"))
    from catboost import CatBoostRegressor
    now = int(time.time())
    from app.merchant import store
    archive = collect(league, now)
    from app.model_observations import training
    with store.lock:
        data = store.load()
    receipts, _ = training(data,now) if data.get("paired") else ([],{})
    personal = receipt_model.learn(receipts,league,now,CatBoostRegressor,archive)
    reports = []
    for (category, rarity), rows in archive.items():
        report = fit(rows, now, CatBoostRegressor)
        reports.append((league, category, rarity, now, json.dumps(report)))
    with closing(connect()) as db, db:
        prepare(db)
        db.execute("""CREATE TABLE IF NOT EXISTS models(league TEXT, category TEXT, rarity TEXT, at INT, data TEXT,
                   PRIMARY KEY(league,category,rarity))""")
        db.execute("DELETE FROM models WHERE league=? OR at<?", (league, now-30*DAY))
        db.executemany("INSERT INTO models VALUES (?,?,?,?,?)", reports)
    # Private models only cross the parent pipe, never the public market database.
    return personal


def adjust(result, category, rarity, base, now):
    try:
        with closing(connect()) as db:
            row = db.execute("SELECT data FROM models WHERE league=? AND category=? AND rarity=? AND at BETWEEN ? AND ?",
                             (result["league"], category, rarity, now-DAY, now)).fetchone()
        model = json.loads(row[0]).get("model") if row else None
        if not model:
            return result
        x = vector(model["keys"], base, result["_features"])
        if sum(v > 0 for v in x) < 2:
            return result
        total = sum(leaves[sum((x[k] > border) << i for i,(k,border) in enumerate(splits))]
                    for splits,leaves in model["trees"])
        value = math.exp(model["bias"] + model["scale"] * total)
        if result["low"] <= value <= result["high"]:
            return {**result, "median": round(value,3), "catboost": True}
    except (sqlite3.Error, OSError, KeyError, ValueError, IndexError, TypeError, ArithmeticError):
        pass
    return result


_loop = None


def refresh(*, forget=False):
    if forget:
        receipt_model.clear()
    if _loop and not _loop.is_closed():
        _loop.call_soon_threadsafe(WAKE.set)


async def watch(current_league):
    global running, error
    await asyncio.sleep(15)
    # Construct per event loop (the app can restart inside an existing interpreter).
    global WAKE, _loop
    _loop = asyncio.get_running_loop()
    WAKE = asyncio.Event()
    while True:
        WAKE.clear()
        proc = None
        try:
            league = await asyncio.to_thread(current_league)
            if league:
                from app.merchant import store
                from app.hot_priority import wait_for_idle
                await wait_for_idle()
                await asyncio.to_thread(store.capture,league)
                await wait_for_idle()
                running, error = True, None
                generation = receipt_model.generation
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "app.price_training", league, cwd=BACKEND,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    env={**os.environ, "OPENBLAS_NUM_THREADS":"1", "OMP_NUM_THREADS":"1", "PYTHONUTF8":"1"},
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                output, _ = await asyncio.wait_for(proc.communicate(), 180)
                code = proc.returncode
                if not code and generation == receipt_model.generation:
                    receipt_model.current = json.loads(output.splitlines()[-1] if output.strip() else b"{}")
                if code:
                    error = "missing" if code == 42 else "failed"
        except (OSError, ValueError, TimeoutError, sqlite3.Error):
            error = "failed"
        finally:
            running = False
            if proc and proc.returncode is None:
                proc.kill()
                await proc.wait()
        try:
            await asyncio.wait_for(WAKE.wait(), timeout=6*3600)
            await asyncio.sleep(10)
        except TimeoutError:
            pass


if __name__ == "__main__":
    try:
        print(json.dumps(run_training(sys.argv[1]),allow_nan=False))
    except ImportError:
        sys.exit(42)
