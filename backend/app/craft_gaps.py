"""Attribute unexplained outflows without ever adding another wallet debit."""
from collections import defaultdict
import hashlib
import json
import math


def intervals(events):
    previous, incoming, outgoing = {}, defaultdict(float), defaultdict(float)
    steps = defaultdict(dict)
    for row in reversed(events):
        k = row["currency"]
        if k=="craft-ex":
            continue  # Ex-equivalent, never a physical stack.
        if row["kind"]!="balance":
            incoming[k] += max(0,row["amount"])
            outgoing[k] += max(0,-row["amount"])
            if row["kind"]=="craft" and row["item"]:
                steps[k][row["id"]] = row["item"]
            continue
        start = previous.get(k)
        if start:
            missing = start["amount"] + incoming[k] - outgoing[k] - row["amount"]
            key = hashlib.sha256(json.dumps([start["id"],row["id"]]).encode()).hexdigest()
            yield dict(id=key,currency=k,start=start["at"],at=row["at"],before=start["amount"],
                       after=row["amount"],income=incoming[k],known=outgoing[k],
                       amount=max(0,round(missing,9)),rate=row["rate"],steps=steps[k])
        previous[k] = row
        incoming[k] = outgoing[k] = 0
        steps[k] = {}


def reconcile(db, league, events, chain_ids, edit):
    db.execute("""CREATE TABLE IF NOT EXISTS gap_shares(
        league TEXT, gap TEXT, revision INTEGER, shares TEXT, PRIMARY KEY(league,gap))""")
    saved = {k:(v,json.loads(s)) for k,v,s in db.execute(
        "SELECT gap,revision,shares FROM gap_shares WHERE league=?",(league,))}
    result, rows = [], []
    for gap in intervals(events):
        key = gap["id"]
        revision, record = saved.get(key,(0,{}))
        shares = record.get("shares",{})
        known = set(record.get("steps",[]))
        steps = gap.pop("steps")
        if edit and edit.gap==key:
            proposed = {k:v for k,v in edit.shares.items() if v}
            if (edit.revision!=revision or not set(proposed).issubset(chain_ids)
                    or math.fsum(proposed.values())>gap["amount"]+1e-9):
                raise ValueError("stale or excessive allocation")
            revision, shares = revision+1,proposed
            known = set(steps)
            db.execute("INSERT OR REPLACE INTO gap_shares VALUES(?,?,?,?)",
                       (league,key,revision,json.dumps(dict(shares=shares,steps=sorted(known)))))
            edit = None
        if not gap["amount"] and not shares:
            continue
        remaining = gap["amount"]-math.fsum(shares.values())
        # Late itemized costs can invalidate an attribution. Keep the draft
        # visible but don't count any part of it again until corrected.
        conflict = remaining < -1e-9 or any(k not in known and item in shares for k,item in steps.items())
        result.append(dict(gap,shares=shares,remaining=max(0,remaining),
                           revision=revision,conflict=conflict))
        for item,amount in shares.items():
            rate = gap["rate"]
            rows.append(dict(item=item,id=key+":"+item,at=gap["at"],currency=gap["currency"],
                             amount=amount,ex=amount*rate if rate and not conflict else None))
    if edit:
        raise ValueError("unknown gap")
    return result[::-1],rows
