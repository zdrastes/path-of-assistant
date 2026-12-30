"""Audit previously frozen quotes and reconcile recorded crafting costs with sales."""
from collections import defaultdict
import hashlib
import json

from app import market_journal, receipt_model, resale, sale_outcome


def signature(groups, sockets):
    if not groups or not groups.get("explicit"):
        return None
    parts = [sorted(resale.market_text(line,True).casefold() for line in groups.get(key,[]))
             for key in ("explicit","implicit","rune","skill")]
    return hashlib.sha256(json.dumps([parts,int(sockets or 0)]).encode()).hexdigest()


def audit(receipts, links, league, since, now):
    rows = []
    for sale, (entry, reason) in zip(receipts, links):
        if sale.get("league") != league or not since <= sale["sold"] <= now:
            continue
        _, outcome = sale_outcome.classify(sale, now)
        row = dict(base=sale.get("base"), name=sale.get("name"), at=sale["sold"],
                   amount=sale["amount"], currency=sale["currency"], reason=reason, outcome=outcome)
        if entry:
            forecast = entry["sale"]
            outlook = forecast.get("outlook") or {}
            pick = outlook.get("pick") or "market"
            price = ((forecast.get("market") or {}).get("plans") or {}).get(pick) or {}
            unit, actual = price.get("currency"), sale["currency"]
            rates = {**(outlook.get("rates") or {}), "exalted":1}
            if unit == actual:
                rates[unit] = 1
            if price.get("amount") and unit:
                row.update(quote=price["amount"], unit=unit, source=entry.get("source","legacy"),
                           observed=entry.get("observed_at") or entry["at"],
                           chance=((outlook.get("tiers") or {}).get(pick) or {}).get("chance"))
                if rates.get(unit) and rates.get(actual):
                    ratio = price["amount"]*rates[unit]/(sale["amount"]*rates[actual])
                    row["error"] = round(100*(ratio-1),2)
                else:
                    row["reason"] = "no_rate"
            else:
                row["reason"] = "no_forecast"
        rows.append(row)
    return sorted(rows, key=lambda x:-x["at"])


def craft_report(receipts, costs, league, since, now):
    # Match across the full observation horizon first. A period boundary cannot
    # turn an ambiguous attribution into a unique one.
    attempts = market_journal.craft_steps(league,now)
    candidates = [s for s in receipts if attempts and s.get("league")==league and s.get("indexed")
                  and not s.get("visible") and not s.get("gap") and s["sold"]<=now]
    signatures = [signature((s.get("profile") or {}).get("groups"),
                            (s.get("profile") or {}).get("rolls",{}).get("sockets")) for s in candidates]
    matches = defaultdict(list)
    for step in attempts:
        hits = [i for i,s in enumerate(candidates)
                if step["at"]<=s["indexed"]<=s["sold"] and signatures[i] and signatures[i]==step.get("signature")
                and resale.matches(s,step)]
        if len(hits)==1:
            matches[hits[0]].append(step)
        elif hits:
            for i in hits:
                matches[i].append(None)
    indices = [i for i,steps in matches.items() if len(steps)==1 and steps[0]]
    enriched = receipt_model.enrich([dict(candidates[i],sold=True,at=candidates[i]["sold"]) for i in indices])
    rows = []
    allocated = 0
    for i,record in zip(indices,enriched):
        step, sale = matches[i][0], candidates[i]
        if step["at"]>=since:
            allocated += step["ex"]
        if sale["sold"]<since:
            continue
        revenue, baseline = record.get("sale_ex"), step.get("baseline")
        net = revenue-step["ex"] if revenue is not None else None
        profit = net-baseline if net is not None and baseline is not None else None
        rows.append(dict(base=sale.get("base") or step["base"],name=sale.get("name"), at=sale["sold"],
                         amount=sale["amount"], currency=sale["currency"], material=step["material"],
                         cost=step["ex"], cost_at=step["at"], baseline=baseline, revenue=revenue,
                         net=net, profit=profit))
    complete = [r["profit"] for r in rows if r["profit"] is not None]
    spent = sum(cost for at,_,cost,_ in costs if since<=at<=now)
    return dict(rows=sorted(rows,key=lambda x:-x["at"]), complete=len(complete),
                profit=sum(complete) if complete else None, unmatched=max(0,spent-allocated))
