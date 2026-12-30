"""Rank a snapshot once, without fetching or writing to the trade site."""
from collections import defaultdict


def current(data, keys, league):
    sold = defaultdict(int)
    for key, row in data.get("sales", {}).items():
        if row.get("league") == league:
            ref = key.partition(":")[0]
            sold[ref] = max(sold[ref], row.get("sold") or 0)
    latest = {}
    for key in keys:
        ref = key.partition(":")[0]
        offer = data.get("offers", {}).get(key)
        if not offer or offer.get("missing") or offer.get("league") != league:
            continue
        stamp = offer.get("indexed") or 0
        if ref in sold and sold[ref] >= stamp:
            continue
        if ref not in latest or stamp > latest[ref][0]:
            latest[ref] = (stamp, key)
    return [key for _,key in latest.values()]


def priority(review, offer, key):
    """Expected daily turnover, distinct from the indicative ranking score."""
    action = review["action"]
    ask = review.get("ask")
    demand = review.get("demand", {}).get("24") or {}
    n = demand.get("n", 0)
    p = (demand.get("wins", 0)+1)/(n+2)
    if ask and n >= 5:
        review["daily"] = ask*p
    prices = offer.get("prices") or []
    start = max(offer["indexed"], prices[-1]["at"] if len(prices)>1 else 0)
    hours = max(0,offer["seen"]-start)/3600
    review.update(period=key, hours=round(hours,1))
    if len(prices)>1:
        review["previous"] = prices[-2]
    gap = abs(ask-review["market"]) if ask and review.get("market") else 0
    confidence = min(1, (review.get("count") or 1)/5)
    if action=="lower":
        score = gap*(1-p)*min(1,hours/72)*confidence
    elif action=="raise":
        score = gap*p*confidence
    elif action=="remove":
        score = (ask or 0)*(1-p)*confidence
    elif action=="craft":
        score = (review.get("margin") or 0)*p
    else:
        score = 0
    review["priority"] = round(score,5)
