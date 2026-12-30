"""Choose a displayed reference without altering market tiers or feeding AI votes into prices."""
import time


def explain(card, basis=None, previous=None):
    market = card.get("market") or {}
    price = market.get("price") or {}
    model = card.get("prediction") or {}
    outlook = card.get("outlook") or {}
    plans = market.get("plans") or {}
    quote = plans.get(outlook.get("pick") or "market") or plans.get("market") or market.get("quick_sale")
    issue = market.get("reference_issue")
    quote = {} if issue else quote or dict(amount=price.get("median"), currency=price.get("currency"))
    flags = market.get("reliability") or {}
    sellers = flags.get("sellers") or 0
    count = price.get("listings") or 0
    peers = min(sellers, count)
    raw = basis[0] if basis else {}
    rates = {**(basis[1] if basis else {}), "exalted":1}
    base = (basis[2] or {}).get("base_name") if basis else None
    offers = raw.get("observations") or []
    alternatives = len({o["base"] for o in offers if o.get("base") and base and o["base"] != base})
    age = market.get("saved_age")
    if age is None and raw.get("observed_at"):
        age = max(0, int(time.time() - raw["observed_at"]))
    spread = (price.get("max") or 0) / (price.get("min") or 1)
    sales = (outlook.get("personal") or {}).get("sales") or 0
    # A thin, stale or very broad sample is not a reason to discard a fresh local estimate.
    score = min(peers, 10) + min(sales, 3) + (2 if market.get("screened") else 0)
    if market.get("broad") or market.get("similar") or flags.get("partial"):
        score *= .4
    if spread > 4 or flags.get("mixed_currency"):
        score *= .6
    if age and age > 3600:
        score *= .6
    trust = min(model.get("count", 0), 10) * (.7 if model.get("confidence") == "medium" else .3)
    if model.get("relaxed") or model.get("age", 0) > 86400:
        trust *= .5
    # Do not let an uncertain archive of asks replace a disputed market with
    # another confident number. Independently observed sales can still be shown.
    local_supported = (not issue or (not model.get("from_live") and
                       (issue == "missing_rates" or model.get("receipts_only") and model.get("count", 0) >= 3)))
    use_local = bool(model.get("median") and local_supported and (not quote.get("amount") or
                     (not plans and trust > score and not model.get("from_live")
                      and model.get("age", 0) <= max(3600, age or 0) and peers < 5)))
    if not use_local and not quote.get("amount") and not issue:
        return
    chosen = dict(amount=model["median"], currency="exalted") if use_local else quote
    unit = chosen.get("currency")
    previous_ex = previous and previous.get("ex")
    current_ex = chosen["amount"] * rates[unit] if chosen.get("amount") and rates.get(unit) else None
    changed = bool(previous_ex and current_ex and abs(previous_ex-current_ex) > .05*previous_ex)
    return dict(local=use_local, sellers=sellers, count=count, alternatives=alternatives,
                sales=sales, wide=spread>4, age=age, weak=bool(issue) or score<4, ex=current_ex,
                previous_ex=previous_ex if changed else None)
