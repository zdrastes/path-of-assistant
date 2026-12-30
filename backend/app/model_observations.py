"""Shared point-in-time selection for personal training and registry diagnostics."""
from collections import Counter, defaultdict

from app import receipt_model
from app.sale_outcome import classify

DAY = 86400


def observations(data, now):
    """Deduplicate by league and merchant identity, never by name or mod rolls."""
    events, latest = [], {}
    excluded = defaultdict(Counter)
    for table, field in (("offers","indexed"), ("sales","sold")):
        for ref, row in data.get(table, {}).items():
            league, stamp = row.get("league"), row.get(field)
            if not league or not stamp:
                continue
            if stamp < now-30*DAY:
                # A quote near the cutoff may also match this older listing.
                # Retain it for ambiguity checks, never for fitting or scoring.
                if (not any(row.get(k) for k in ("visible","imported","estimated","manual"))
                        and (row.get("seen") or 0)<=now and (row.get("indexed") or 0)<=now):
                    events.append(row)
                continue
            if stamp>now or (row.get("seen") or 0)>now or (row.get("indexed") or 0)>now:
                excluded[league]["future"] += 1
                continue
            if (row.get("visible") or row.get("imported") or row.get("estimated") or row.get("manual")
                    or not row.get("currency") or not row.get("amount",0)>0):
                excluded[league]["unconfirmed"] += 1
                continue
            # Keep competing listings in links() so a shared quote is never ambiguous by omission.
            events.append(row)
            ident = league, ref.partition(":")[0]
            if ident in latest:
                excluded[league]["duplicate"] += 1
            if stamp>=latest.get(ident,(0,))[0]:
                latest[ident]=stamp,len(events)-1
    return events,{i for _,i in latest.values()},excluded


def training(data, now, history=()):
    from app.merchant_learning import examples
    events, selected, excluded = observations(data,now)
    audit = {}
    def task():
        return dict(total=0,usable=0,wins=0,misses=0,excluded=Counter())
    for league in {events[i]["league"] for i in selected} | set(excluded):
        audit[league]=dict(price=task(),demand=task(),manual=0,forecasts=0)
        for label in ("price","demand"):
            stats=audit[league][label]
            stats["excluded"].update(excluded[league])
            stats["total"]=sum(stats["excluded"].values())
    forecasts=defaultdict(set)
    for entry in history:
        league=entry.get("league") or ((entry.get("sale") or {}).get("market") or {}).get("league")
        if not league or not now-30*DAY<=entry.get("observed_at",entry.get("at",0))<=now:
            continue
        if league not in audit:
            audit[league]=dict(price=task(),demand=task(),manual=0,forecasts=0)
        if entry.get("outcome"):
            audit[league]["manual"]+=1
        elif entry.get("journal_id"):
            forecasts[league].add(entry["journal_id"])
    for league, ids in forecasts.items():
        audit[league]["forecasts"]=len(ids)
    # Use the same normalisation as interactive estimates, with the original profile.
    candidates={"sales":{},"offers":{}}
    for i in sorted(selected):
        row=events[i]
        outcome, reason=classify(row,now)
        for label in ("price","demand"):
            stats=audit[row["league"]][label]
            stats["total"]+=1
            if label=="price" and not row.get("sold"):
                stats["excluded"]["unsold"]+=1
            elif label=="demand" and outcome is None:
                stats["excluded"][reason]+=1
            elif not row.get("profile"):
                stats["excluded"]["no_profile"]+=1
        candidates["sales" if row.get("sold") else "offers"][str(i)]=row
    records=receipt_model.enrich(examples(candidates,now))
    for row in records:
        info=audit[row["league"]]
        for label,field,eligible in (("price","sale_ex",row["sold"]),("demand","ask_ex",row["outcome"] is not None)):
            if not eligible:
                continue
            if not row.get(field):
                info[label]["excluded"]["no_rate"]+=1
                continue
            info[label]["usable"]+=1
            if label=="demand":
                info[label]["wins" if row["outcome"] else "misses"]+=1
    return records,audit
