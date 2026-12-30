"""Prospective paired trials. Only constant-size arithmetic runs on the appraisal path."""
import asyncio
from collections import defaultdict
import json
import logging
import math
import os
import statistics
import threading
import time

from app import forecast_journal, model_observations
from app.sale_outcome import classify

BASE, NEXT, SIMPLE = "v1", "v2", "simple"
VERSIONS = (BASE, NEXT, SIMPLE)
MIN_DEV, MIN_TEST, BUDGET_MS = 12, 8, 5
_state = {}
_lock = threading.Lock()
_generation = 0


def key(league, task, group):
    return json.dumps([league, task, group], ensure_ascii=False)


def active(league, task, group):
    return _state.get(key(league, task, group), {}).get("active", BASE)


def offer(market, signals, basis):
    """Compare the executable central ask against a bounded competition adjustment."""
    from app.merchant_learning import _adjust
    from app.sale_demand import evidence
    raw, rates, item, parsed, spec = basis
    league = market.get("league")
    group = " · ".join(str(x) for x in signals["group"][:2] if x)
    if not league or not group or not market.get("plans") or not (market.get("price") or {}).get("median"):
        return market, signals
    start = time.perf_counter()
    center = signals["tiers"]["market"]
    share = center["at_or_below"] / max(1, signals["sample"])
    edge = (signals["ahead"] - signals["behind"]) / max(1, signals["compared"])
    factor = 1 + .10 * edge + .15 * (.5 - share)
    alternative = _adjust(market, signals, factor, rates)
    updated = None
    failed = False
    if alternative is not market:
        updated = evidence(raw, alternative, rates, item, parsed, spec)
        if not updated:
            failed = True
    price_version = active(league, "price", group)
    demand_version = active(league, "demand", group)
    trial = dict(group=group, versions=list(VERSIONS), price_version=price_version, demand_version=demand_version,
                 price={BASE: market["plans"]["market"], NEXT: None if failed else alternative["plans"]["market"],
                        SIMPLE: dict(amount=market["price"]["median"], currency=market["price"]["currency"])},
                 ms=round((time.perf_counter()-start)*1000))
    if price_version == NEXT and updated:
        market, signals = alternative, updated
    return market, {**signals, "trial": trial}


def demand(tier, signals, p, ceiling):
    """Shrink the competition correction with growing confirmed history."""
    share = tier["at_or_below"] / max(1, signals["sample"])
    old = signals["old"] / max(1, signals["dated"])
    adjustment = (.5 - share - .35 * old) / (4 + tier["trials"] / 5)
    return min(ceiling, max(.01, min(.99, p + adjustment)))


def _values(task, trial, event, entry):
    if not trial or trial.get("versions") != list(VERSIONS):
        return {}
    if task == "price":
        rates = {**entry["sale"]["outlook"]["rates"], "exalted": 1}
        def ratio(q):
            a, b = q["currency"], event["currency"]
            if a == b:
                return q["amount"]/event["amount"]
            if rates.get(a) and rates.get(b):
                return q["amount"]*rates[a]/(event["amount"]*rates[b])
        return {v: ratio(q) for v, q in trial["price"].items() if q}
    for q in trial.get("demand", []):
        if (q["currency"], q["amount"]) == (event["currency"], event["amount"]):
            return q["predictions"]
    return {}


def samples(data, history, now):
    # The merchant digest is per league and item. Relistings cannot span folds.
    events, selected, _ = model_observations.observations(data,now)
    groups, counts = defaultdict(list), defaultdict(lambda: dict(total=0, linked=0))
    for i, (entry, _) in enumerate(forecast_journal.links(history, events)):
        if i not in selected:
            continue
        event = events[i]
        trial = (entry or {}).get("trial")
        if entry:
            stamp = entry.get("observed_at",0)
            basis = (entry["sale"].get("market") or {}).get("quote_basis") or {}
            if not 0<stamp<=now or any(t and t>stamp for t in (basis.get("times") or {}).values()):
                continue
        outcome, _ = classify(event, now)
        for task in ("price", "demand"):
            if task == "price" and not event.get("sold") or task == "demand" and outcome is None:
                continue
            league = event["league"]
            tally = counts[league,task]
            tally["total"] += 1
            if not entry or not trial:
                continue
            values = _values(task, trial, event, entry)
            # Item identity alone does not provide a demand prediction at the asking price.
            if any(valid({"values": values}, task, version) for version in VERSIONS):
                tally["linked"] += 1
            groups[key(league, task, trial["group"])].append(dict(
                predicted=entry["observed_at"], at=event.get("sold") or event["seen"],
                values=values, outcome=outcome, ms=trial["ms"]))
    return groups, counts


def valid(row, task, version):
    value = row["values"].get(version)
    return type(value) in (float, int) and math.isfinite(value) and (
        value > 0 if task == "price" else 0 <= value <= 1)


def loss(task, row, version):
    value = row["values"][version]
    return abs(value-1) if task == "price" else (value-row["outcome"])**2


def metrics(task, rows):
    scores = {}
    for v in VERSIONS:
        losses = [loss(task, r, v) for r in rows]
        if task == "price":
            scores[v] = dict(error=statistics.median(losses), large=sum(x > .5 for x in losses))
        else:
            scores[v] = dict(error=statistics.mean(losses),calibration=abs(
                statistics.mean(r["values"][v]-r["outcome"] for r in rows)))
    return scores


def evaluate(task, rows, prior, now):
    rows = [r for r in rows if 0 < r["predicted"] < r["at"] <= now]
    usable = sorted((r for r in rows if all(valid(r, task, v) for v in VERSIONS)), key=lambda r:r["at"])
    counts = {v: sum(valid(r, task, v) for r in rows) for v in VERSIONS}
    missing = any(valid(r, task, BASE) and not valid(r, task, NEXT) for r in rows)
    slow = any(r["ms"] > BUDGET_MS or not math.isfinite(r["ms"]) for r in rows)
    result = dict(active=prior.get("active", BASE), previous=prior.get("previous"), since=prior.get("since", 0),
                  reason=prior.get("reason", "collecting"), counts=counts, total=len(rows), paired=len(usable),
                  scores=metrics(task, usable) if usable else {}, bins=[], validated=0)
    latencies = sorted(r["ms"] for r in rows if math.isfinite(r["ms"]))
    result.update(coverage=len(usable)/len(rows) if rows else 0,
                  p95_ms=latencies[math.ceil(.95*len(latencies))-1] if latencies else None,
                  actual=dict(wins=sum(r["outcome"] is True for r in usable),
                              misses=sum(r["outcome"] is False for r in usable)))
    if task == "demand":
        for v in (BASE, NEXT):
            for lo, hi in ((0,.35),(.35,.65),(.65,1.01)):
                part = [r for r in usable if lo <= r["values"][v] < hi]
                if part:
                    result["bins"].append(dict(version=v, expected=statistics.mean(r["values"][v] for r in part),
                                               wins=sum(r["outcome"] for r in part), n=len(part)))
    if result["active"] == NEXT:
        # Never let the same background poll count as a second degradation.
        fresh = [r for r in usable if r["predicted"] > result["since"]]
        worse = len(fresh) >= 8 and all(
            (m:=metrics(task, batch))[NEXT]["error"] > m[BASE]["error"] + prior["threshold"]
            for batch in (fresh[-8:-4], fresh[-4:]))
        result.update(threshold=prior["threshold"], validated=prior["validated"])
        if len(usable) < MIN_DEV + MIN_TEST:
            result.update(active=BASE, previous=NEXT, since=now, reason="expired")
        elif worse or missing or slow:
            result.update(active=BASE, previous=NEXT, since=now, reason="rollback")
        return result
    after = [r for r in usable if r["predicted"] > result["since"]]
    if len(after) < MIN_DEV:
        if result["reason"] not in ("expired", "rollback"):
            result["reason"] = "collecting"
        return result
    dev = after[:MIN_DEV]
    # The threshold and the holdout boundary depend only on earlier observations.
    result["threshold"] = threshold = max(.01, .15*statistics.pstdev(loss(task,r,BASE) for r in dev))
    test = [r for r in after[MIN_DEV:] if r["predicted"] > dev[-1]["at"]]
    result["validated"] = len(test)
    if missing or slow:
        result["reason"] = "coverage" if missing else "latency"
    elif len(test) < MIN_TEST:
        result["reason"] = "validation"
    else:
        def wins(batch):
            scores = metrics(task, batch)
            return all(scores[NEXT]["error"] + threshold < scores[v]["error"]
                       and scores[NEXT].get("large",0) <= scores[v].get("large",0) for v in (BASE,SIMPLE))
        # A low Brier score must not hide a materially biased probability.
        def calibrated(batch):
            m=metrics(task,batch)
            return task!="demand" or (len({r["outcome"] for r in batch})==2
                   and m[NEXT]["calibration"]<=m[BASE]["calibration"]+.02)
        if wins(dev) and wins(test) and calibrated(dev) and calibrated(test):
            result.update(active=NEXT, previous=BASE, reason="improved", since=now)
        else:
            result["reason"] = "baseline"
    return result


def read(path):
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload["versions"] != list(VERSIONS):
        raise ValueError("unsupported model versions")
    for k, item in payload["groups"].items():
        league, task, group = json.loads(k)
        if task not in ("price","demand") or item["active"] not in (BASE,NEXT):
            raise ValueError("invalid registry")
        if item["active"] == NEXT and not (item["previous"] == BASE and item["validated"] >= MIN_TEST
                                          and .01 <= item["threshold"] < math.inf and item["since"] > 0):
            raise ValueError("unvalidated model")
    return payload["groups"]


def save(path, groups):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(dict(versions=list(VERSIONS),groups=groups), allow_nan=False),encoding="utf-8")
    os.replace(tmp, path)


_counts = {}
_audit = {}
_error = False


def report(league):
    return dict(fallback=_error, minimum=MIN_DEV+MIN_TEST,audit=_audit.get(league),
                counts={task:c for (name,task),c in _counts.items() if name == league},
                groups=[dict(task=task, group=group, **item) for k,item in _state.items()
                        for name,task,group in [json.loads(k)] if name == league])


def reset(history):
    global _state, _counts, _generation, _error, _audit
    with _lock:
        _generation += 1
        _state, _counts, _error, _audit = {}, {}, False, {}
        history.path.with_suffix(".models.json").unlink(missing_ok=True)


def refresh(history, merchant):
    global _state, _counts, _error, _audit
    epoch = _generation
    path = history.path.with_suffix(".models.json")
    try:
        prior = read(path)
        with merchant.lock:
            data = merchant.load()
        if not data.get("paired"):
            with _lock:
                if epoch == _generation:
                    _state, _counts, _error, _audit = {}, {}, False, {}
            return
        now = time.time()
        entries = history.evidence()
        groups, counts = samples(data, entries, now)
        _, audit = model_observations.training(data, now, entries)
        result = {}
        for k in sorted(groups.keys() | prior.keys()):
            result[k] = evaluate(json.loads(k)[1], groups.get(k, []), prior.get(k, {}), now)
        with _lock:
            if epoch == _generation:
                if result != prior:
                    save(path, result)
                _state, _counts, _error, _audit = result, counts, False, audit
    except Exception:
        logging.getLogger(__name__).warning("Model comparison unavailable, using v1", exc_info=True)
        with _lock:
            if epoch == _generation:
                _state, _counts, _error, _audit = {}, {}, True, {}


async def watch(history, merchant):
    from app.hot_priority import wait_for_idle
    while True:
        await wait_for_idle()
        await asyncio.to_thread(refresh, history, merchant)
        await asyncio.sleep(120)
