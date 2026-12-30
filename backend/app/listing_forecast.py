"""One immutable local forecast per observed merchant listing, separate from Alt+E."""
from statistics import median

from app import receipt_model as rm
from app.sale_outcome import classify

DAY = 86400
EARLY = 900


def estimate(offer, records, samples, rates, now):
    start = offer["indexed"]
    if now < start or not 0 <= now-offer["seen"] <= 30*DAY:
        return None
    p = offer.get("profile") or {}
    league = offer["league"]
    unit = offer["currency"]
    ask = rates.get(unit, 0) * offer["amount"] or None
    anchor = offer.get("anchor") or {}
    price, source, n = None, None, 0
    if 0 < anchor.get("at", 0) < start and anchor.get("ex"):
        price, source, n = anchor["ex"], anchor["source"], anchor.get("count") or 1
    family = rm.family(rm.category(p["base"])) if p else None
    similar, broader, outcomes, close, known = [], [], [], [], []
    for row in records:
        if row["league"] != league or row["at"] >= start:
            continue
        q = row["profile"]
        same = p and p.get("unique") == q.get("unique") and p["base"] == q["base"]
        related = p and rm.family(rm.category(q["base"])) == family
        if row.get("sale_ex") and p and p["rarity"] == q["rarity"] and p["corrupted"] == q["corrupted"]:
            if same:
                similar.append(row["sale_ex"])
            if related and p["rarity"] in ("magic", "rare"):
                broader.append(row["sale_ex"])
        # Unsold examples are only known after a complete day of observation.
        if row["outcome"] is None or (not row["sold"] and row["at"] + DAY >= start):
            continue
        if row["currency"] == unit:
            ratio = row["amount"] / offer["amount"]
        elif ask and row.get("ask_ex"):
            ratio = row["ask_ex"] / ask
        else:
            continue
        known.append((ratio, row["outcome"]))
        if .5 <= ratio <= 2:
            outcomes.append(row["outcome"])
            if related and q["rarity"] == p["rarity"]:
                close.append(row["outcome"])
    if not price and p and p["rarity"] in ("magic", "rare") and not p["corrupted"]:
        predicted = rm.predict(league, "price", p)
        if predicted:
            price, source = predicted, "model"
        else:
            peers = [v for at, q, v in samples if 0 < start-at <= DAY and v > 0
                     and q["base"] == p["base"] and not q.get("corrupted")]
            if len(peers) >= 3:
                price, source, n = median(peers), "base", len(peers)
    if not price and (similar or len(broader) >= 3):
        pool = similar or broader
        price, source, n = median(pool), "sales" if similar else "family", len(pool)
    if not price and p and p["rarity"] in ("magic", "rare") and not p["corrupted"]:
        class_prices = sorted(v for at, q, v in samples if 0 < start-at <= 7*DAY and v > 0)
        if len(class_prices) >= 5 and class_prices[3*len(class_prices)//4] <= 5*class_prices[len(class_prices)//4]:
            price, source, n = median(class_prices), "category", len(class_prices)
    chance = rm.predict(league, "demand", p, ask) if ask and p and now-start <= EARLY else None
    method = "model" if chance is not None else "history"
    if chance is None and outcomes:
        # Smooth small family samples towards the seller's history at comparable asks.
        prior = (1 + sum(outcomes)) / (2 + len(outcomes))
        chance = (sum(close) + 4*prior) / (len(close) + 4)
    if chance is None and len(known) >= 5:
        # Very sparse price band. Display the nearest empirical baseline as such.
        outcomes = [y for _, y in sorted(known, key=lambda pair: max(pair[0], 1/pair[0]))[:10]]
        chance = (1 + sum(outcomes)) / (2 + len(outcomes))
        method = "broad"
    if now-offer["seen"] > 6*3600:
        chance = None
    if not price and chance is None:
        return None
    return dict(at=now, provisional=now-offer["seen"] > EARLY, indexed=start, amount=offer["amount"], currency=unit, ask_ex=ask,
                price=price, source=source, n=n, chance=chance, method=method, observations=len(outcomes),
                early=now-start <= EARLY and not offer.get("changed") and not offer.get("gap"))


def audit(events, league, since, now):
    errors, scores = [], []
    count = late = 0
    for row in events:
        f = row.get("auto_forecast")
        if not f or row.get("league") != league or not since <= f["at"] <= now:
            continue
        count += 1
        if not f["early"]:
            late += 1
            continue
        end = row.get("sold") or row.get("seen")
        if (row.get("indexed") != f["indexed"] or not end or not f["at"] < end <= now
                or row.get("changed") or row.get("gap") or any(row.get(k) for k in ("estimated", "visible", "manual", "imported"))
                or (row["amount"], row["currency"]) != (f["amount"], f["currency"])):
            continue
        if row.get("sold") and f["price"] and f["ask_ex"]:
            errors.append(abs(f["price"]/f["ask_ex"]-1))
        outcome, _ = classify(row, now)
        if outcome is not None and f["chance"] is not None:
            scores.append((f["chance"]-outcome)**2)
    return dict(count=count, late=late, prices=len(errors), demand=len(scores),
                median_error=median(errors) if errors else None, brier=sum(scores)/len(scores) if scores else None)
