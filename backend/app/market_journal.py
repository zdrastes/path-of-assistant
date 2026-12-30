"""Local thirty-day market samples and confirmed expenses. No clipboard or seller identifiers."""
from collections import Counter, defaultdict
from contextlib import closing
import json
import sqlite3
import statistics
import time

from app import craft_cache

DAY = 86400


def archive(db, league, spec, at, rows, rates):
    if not rows or spec.get("corrupted") is not False:
        return
    db.execute("CREATE TABLE IF NOT EXISTS samples(league TEXT, base TEXT, rarity TEXT, query TEXT,"
               " at REAL, rows TEXT, PRIMARY KEY(league, base, query, at))")
    db.execute("CREATE INDEX IF NOT EXISTS recent_samples ON samples(league,base,at DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS training_samples ON samples(league,rarity,at DESC)")
    grouped = defaultdict(list)
    for row in rows:
        base = row.get("base") or spec.get("base_type")
        unit = row.get("currency")
        price = row.get("amount", 0) * (1 if unit == "exalted" else rates.get(unit, 0))
        if base and 0 < price < 1e12:
            grouped[base].append({k: row.get(k) for k in ("explicit_lines", "rolls", "ranges", "item_level", "equipment", "traits")}
                                 | {"ex": price})
    for base, offers in grouped.items():
        db.execute("INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?)",
                   (league, base, spec["rarity"], craft_cache._key(spec), at, json.dumps(offers, allow_nan=False)))
    db.execute("DELETE FROM samples WHERE at<? OR rowid IN (SELECT rowid FROM samples ORDER BY at DESC LIMIT -1 OFFSET 20000)",
               (time.time() - 30*DAY,))


def load(league, base, now=None):
    now = now or time.time()
    path = craft_cache._path()
    if not league or not base or not path.exists():
        return []
    try:
        with closing(sqlite3.connect(path, timeout=.08)) as db:
            rows = db.execute("SELECT rarity, query, at, rows FROM samples WHERE league=? AND base=? "
                              "AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 200", (league, base, now-7*DAY, now))
            return [(rarity, json.loads(q), at, json.loads(data)) for rarity, q, at, data in rows]
    except (sqlite3.Error, ValueError, TypeError):
        return []


def trend(samples, spec, now=None):
    now = now or time.time()
    key = craft_cache._key(spec)
    prices = [(at, statistics.median(r["ex"] for r in rows)) for _, query, at, rows in samples
              if len(rows) >= 3 and craft_cache._key(query) == key]
    if not prices:
        return None
    latest, price = prices[0]
    changes = {}
    for days in (1, 3, 7):
        # A nearby snapshot of this exact query, not a different set of filters.
        old = min(prices[1:], key=lambda row: abs(latest-row[0]-days*DAY), default=None)
        if old and abs(latest-old[0]-days*DAY) <= days*DAY*.2:
            changes[str(days)] = round(100*(price/old[1]-1), 1)
    return dict(at=latest, median=price, changes=changes, samples=len(prices))


def remember_margin(card):
    source = card.get("source") or {}
    base, league = source.get("base"), card.get("league")
    if not base or not league or not card.get("price") or card.get("saved_age") is not None:
        return
    preferred = (card.get("simulator") or {}).get("preferred") or {}
    margin = max([preferred.get("ev") or 0, 0] + [r.get("ev") or 0 for r in card.get("routes", [])])
    if (card.get("action") != "craft" or card.get("archive_age") is not None or not margin
            or card.get("estimated") or preferred.get("estimated")):
        return
    with closing(sqlite3.connect(craft_cache._path(), timeout=.05)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS profitable(league TEXT, base TEXT, at REAL, PRIMARY KEY(league,base))")
        db.execute("DELETE FROM profitable WHERE at<?", (time.time()-21600,))
        now = time.time()
        db.execute("INSERT OR REPLACE INTO profitable VALUES(?,?,?)", (league, base, now))
        sim = card.get("simulator") or {}
        if preferred:
            units = sim["methods"][preferred["method"]]["units"]
            label = sim["goals"][preferred["goal"]]["label"]
        else:
            top = max(card.get("routes", []), key=lambda r: r.get("ev") or 0)
            units, label = [top.get("unit")], top.get("target")
        if not source.get("rarity") or not units[0]:
            return
        recipe = dict(base=base, rarity=source["rarity"].lower(), mods=sorted(source.get("mods") or []),
                      level=source.get("level"), units=units, target=label, margin=margin,
                      window=sim.get("window"), estimated=bool(card.get("estimated")))
        if preferred.get("outcome_filter") and not preferred.get("estimated") and "implicit" in source:
            method = sim["methods"][preferred["method"]]
            if method.get("cost") and preferred.get("probability") and preferred.get("price"):
                recipe.update(implicit=source["implicit"], sockets=source["sockets"], outcome=preferred["outcome_filter"],
                              cost=method["cost"], chance=preferred["probability"], hit=preferred["price"],
                              miss=preferred.get("miss",0), at=now)
        db.execute("CREATE TABLE IF NOT EXISTS recipes(league TEXT, base TEXT, rarity TEXT, at REAL,"
                   " data TEXT, PRIMARY KEY(league,base,rarity))")
        db.execute("DELETE FROM recipes WHERE at<?", (now-21600,))
        db.execute("INSERT OR REPLACE INTO recipes VALUES(?,?,?,?,?)",
                   (league, base, recipe["rarity"], now, json.dumps(recipe, allow_nan=False)))


def recipes(league, now):
    if not league or not craft_cache._path().is_file():
        return []
    try:
        with closing(sqlite3.connect(craft_cache._path(), timeout=.05)) as db:
            return [json.loads(r[0]) for r in db.execute(
                "SELECT data FROM recipes WHERE league=? AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 100",
                (league, now-21600, now))]
    except (sqlite3.Error, ValueError):
        return []


def profitable_bases(league, now):
    path = craft_cache._path()
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path, timeout=.05)) as db:
            return [r[0] for r in db.execute("SELECT base FROM profitable WHERE league=? AND at BETWEEN ? AND ?",
                                            (league, now-21600, now))]
    except sqlite3.Error:
        return []


def finishing_samples(league, now):
    """Bounded public comparables for the stash. Imports never leave the browser."""
    if not league or not craft_cache._path().is_file():
        return []
    try:
        with closing(sqlite3.connect(craft_cache._path(), timeout=.08)) as db:
            rows = db.execute("SELECT base, rarity, query, rows FROM samples WHERE league=? AND at BETWEEN ? AND ? "
                              "AND rarity IN ('magic','rare') ORDER BY at DESC LIMIT 200", (league, now-21600, now))
            seen, result = set(), []
            for base, rarity, query, encoded in rows:
                if (base, query) in seen:
                    continue
                seen.add((base, query))
                offers = []
                for row in json.loads(encoded):
                    rolls = {k: v for k, v in (row.get("rolls") or {}).items() if "#" in k and k != "has # charm slot"}
                    if rolls and len(rolls) == row.get("explicit_lines") and 0 < row.get("ex", 0):
                        offers.append(dict(rolls=rolls, ex=row["ex"], equipment=row.get("equipment") or {},
                                           dps=(row.get("rolls") or {}).get("DPS")))
                if len(offers) >= 3:
                    result.append(dict(base=base, rarity=rarity, offers=offers))
            return result
    except (sqlite3.Error, ValueError, TypeError):
        return []


def expenses(league, entry=None):
    path = craft_cache._path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS costs(id TEXT PRIMARY KEY, league TEXT, base TEXT,"
                   " at REAL, ex REAL, material TEXT)")
        if entry:
            inserted = db.execute("INSERT OR IGNORE INTO costs VALUES(?,?,?,?,?,?)",
                                  (entry.id, league, entry.base, time.time(), entry.ex, entry.material))
            output = getattr(entry,"output",None)
            if inserted.rowcount and getattr(entry,"item",None):
                db.execute("CREATE TABLE IF NOT EXISTS craft_keys(id TEXT PRIMARY KEY, item TEXT)")
                db.execute("INSERT INTO craft_keys VALUES(?,?)",(entry.id,entry.item))
            if inserted.rowcount and output:
                from app.resale import normalized
                db.execute("CREATE TABLE IF NOT EXISTS craft_outputs(id TEXT PRIMARY KEY, result TEXT)")
                value = dict(level=output.level,rarity=output.rarity,baseline=output.baseline,
                             signature=getattr(output,"signature",None), rolls=normalized(output.mods))
                db.execute("INSERT INTO craft_outputs VALUES(?,?)",(entry.id,json.dumps(value,allow_nan=False)))
        return db.execute("SELECT at, base, ex, material FROM costs WHERE league=? AND at>=? ORDER BY at DESC",
                          (league, time.time()-30*DAY)).fetchall()


def wallet_costs(league):
    path = craft_cache._path()
    if not path.exists():
        return []
    with closing(sqlite3.connect(path,timeout=1)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "costs" not in tables:
            return []
        query = ("SELECT c.id,c.at,c.ex,k.item,c.material FROM costs c LEFT JOIN craft_keys k ON c.id=k.id WHERE c.league=?"
                 if "craft_keys" in tables else "SELECT id,at,ex,NULL,material FROM costs WHERE league=?")
        return [dict(id=i,at=at,ex=ex,item=item or "",material=m) for i,at,ex,item,m in db.execute(query,(league,))]


def craft_steps(league,now):
    path = craft_cache._path()
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.1)) as db:
            return [dict(json.loads(result),at=at,base=base.casefold(),ex=ex,material=mat)
                    for result,at,base,ex,mat in db.execute(
                        "SELECT result,at,base,ex,material FROM costs JOIN craft_outputs USING(id) "
                        "WHERE league=? AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 500",
                        (league,now-30*DAY,now))]
    except (sqlite3.Error,ValueError):
        return []


def accuracy(history, league, since, rates, sales, *, matched=None, now=None, audit=None):
    from app.forecast_journal import links
    now = time.time() if now is None else now
    errors, predictions = [], []
    groups = defaultdict(list)
    observed_counts = Counter()
    if matched is None:
        matched = links(history, sales)
    pairs = []
    for row,(entry,_) in zip(sales,matched):
        stamp = row.get("sold") or row.get("seen") or 0
        if row.get("league",league)==league and since<=stamp<=now:
            from app.sale_outcome import classify
            observed, reason = classify(row, now)
            if row.get("missing") and not row.get("sold") and observed is None:
                reason = "missing"
            observed_counts[reason] += 1
            if not entry:
                continue
            pairs.append((entry,dict(status="sold" if row.get("sold") else "unsold", confirmed=observed,
                                     amount=row["amount"], currency=row["currency"])))
    automatic = {entry.get("journal_id") for entry,_ in pairs if entry.get("journal_id")}
    for entry in history:
        if (since<=entry["at"]<=now and entry.get("outcome") and entry.get("journal_id") not in automatic
                and (entry["sale"].get("market") or {}).get("league")==league):
            pairs.append((entry,entry["outcome"]))
    for entry,outcome in pairs:
        sale = entry["sale"]
        outlook = sale.get("outlook") or {}
        choice = outlook.get("pick") or "market"
        price = ((sale.get("market") or {}).get("plans") or {}).get(choice) or {}
        # Without a historical exchange rate only a same-currency comparison is possible.
        frozen = {**(outlook.get("rates") or {}),"exalted":1}
        if price.get("currency") and price.get("currency")==outcome.get("currency"):
            frozen[price["currency"]] = 1
        expected = price.get("amount",0)*frozen.get(price.get("currency"),0)
        actual = (outcome.get("amount") or 0)*frozen.get(outcome.get("currency"),0)
        if not expected or not actual:
            continue
        status = outcome.get("status")
        if status=="sold":
            errors.append(abs(expected-actual)/actual)
        hours = outcome.get("hours")
        chance = ((outlook.get("tiers") or {}).get(choice) or {}).get("chance")
        observed = outcome.get("confirmed") if "confirmed" in outcome else (
            status == "sold" and hours <= 24 if hours is not None and (status == "sold" or hours >= 24) else None)
        if observed is not None and abs(actual-expected)<.1*expected:
            if chance in ("high","low"):
                predictions.append((chance=="high") == observed)
            if chance in ("high","medium","low"):
                groups[chance].append(observed)
    if audit is not None:
        audit.update(counts=dict(observed_counts), median_error=statistics.median(errors)*100 if errors else None,
                     bands={k:dict(n=len(v),sold=sum(v)) for k,v in groups.items()})
    return dict(price_n=len(errors), error=statistics.mean(errors)*100 if errors else None,
                demand_n=len(predictions), correct=sum(predictions))


def summary(league, receipts, history, rates, costs, days, now=None, *, offers=(), recent=(), snapshot_at=None):
    from app.forecast_journal import links, quality, legacy_candidates
    now = now or time.time()
    since = now-days*DAY
    rates = {**rates, "exalted": 1}
    totals, categories = Counter(), Counter()
    elapsed, unknown = [], 0
    sales = [s for s in receipts if s.get("league") == league and since <= s["sold"] <= now]
    events = [*receipts, *offers]
    all_matches = list(links(history, events))
    matches = all_matches[:len(receipts)]
    coverage = quality(league, since, receipts, history, matches, now)
    from app import listing_forecast
    coverage["auto"] = listing_forecast.audit(events, league, since, now)
    coverage["legacy_possible"] = legacy_candidates(recent, receipts, league, since, now)
    coverage["listed_matches"] = sum(
        1 for offer, (entry, _) in zip(events[len(receipts):], all_matches[len(receipts):])
        if entry and offer.get("league") == league and not offer.get("sold")
        and snapshot_at and offer.get("seen") == snapshot_at and snapshot_at <= now
    )
    validation = {}
    for s in sales:
        currency = s["currency"]
        totals[currency] += s["amount"]
        if rates.get(currency):
            categories[s["base"]] += s["amount"]*rates[currency]
        else:
            unknown += 1
        if s.get("elapsed") is not None:
            elapsed.append(s["elapsed"])
    daily = defaultdict(lambda:dict(income=0., spent=0., sold=0, unknown=0))
    def day(at):
        return time.strftime("%d.%m",time.localtime(at))
    for sale in sales:
        row = daily[day(sale["sold"])]
        row["sold"] += 1
        rate = rates.get(sale["currency"])
        if rate:
            row["income"] += sale["amount"]*rate
        else:
            row["unknown"] += 1
    materials = Counter()
    income = sum(categories.values())
    spent = 0
    for at, base, cost, material in costs:
        if since <= at <= now:
            daily[day(at)]["spent"] += cost
            materials[material] += cost
            spent += cost
            categories[base] -= cost
    dates = sorted({at for at, *_ in costs if since<=at<=now} | {s["sold"] for s in sales}, reverse=True)
    daily_rows = [dict(date=d, **daily[d]) for d in dict.fromkeys(map(day,dates))]
    from app.economy_details import audit, craft_report
    return dict(audit=audit(receipts,matches,league,since,now),
                realized=craft_report(receipts,costs,league,since,now),
                league=league, days=days, count=len(sales), totals=totals, unknown=unknown,
                daily=daily_rows, materials=materials.most_common(10),
                median=statistics.median(elapsed) if elapsed else None, within_day=sum(t<=DAY for t in elapsed),
                income=income, spent=spent, net=income-spent, timed=len(elapsed),
                average=statistics.mean(elapsed) if elapsed else None, top=categories.most_common(6),
                quality=coverage,
                accuracy=accuracy(history, league, since, rates, events, matched=all_matches, now=now, audit=validation),
                validation=validation)
