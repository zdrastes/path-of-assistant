"""Read-only, as-of-snapshot view for the overlay's merchant highlighter."""
from app.listing_priority import current

AGE = 48 * 3600
LISTING_TTL = 15 * 60
MAP_TTL = 120


def report(data, league, panel, now):
    snap = data.get("stash") or {}
    at, periods = snap.get("at"), snap.get("periods")
    if (not league or not data.get("paired") or snap.get("league") != league
            or type(snap.get("partial")) is not bool or not isinstance(periods, list)
            or not isinstance(at, (int, float)) or not 0 < at <= now <= at + LISTING_TTL):
        return None  # Unknown, not zero.

    offers = data.get("offers", {})
    total = snap.get("total")
    latest = {}
    for key, o in offers.items():
        indexed = o.get("indexed")
        if o.get("league") == league and type(indexed) is int:
            ref = key.partition(":")[0]
            latest[ref] = max(latest.get(ref, 0), indexed)
    active = [key for key in current(data, periods, league)
              if type(offers[key].get("indexed")) is int
              and offers[key]["indexed"] == latest.get(key.partition(":")[0])
              and offers[key].get("seen") == at and not offers[key].get("sold")]

    # Positive observations establish this listing's age, even with missing pages.
    # An unobserved listing could share the same base: only a complete snapshot
    # can support unambiguous placement on the merchant grid.
    partial = (snap["partial"] or (total is not None and total != len(periods))
               or len(active) != len(periods))
    boxes = {}
    seen = (panel or {}).get("seen", 0)
    grid = (panel or {}).get("grid") or []
    if not partial and grid and at <= seen <= now <= seen + MAP_TTL:
        groups = {}
        occupied = {}
        for b in panel.get("items", []):
            x, y, w, h = (b.get(k) for k in ("x", "y", "w", "h"))
            if not all(type(v) is int for v in (x, y, w, h)) or min(x, y) < 0 or min(w, h) <= 0 or y+h > len(grid) or any(x+w > len(row) for row in grid[y:y+h]):
                continue
            cells = [(i, j) for j in range(y, y+h) for i in range(x, x+w)]
            for cell in cells:
                occupied[cell] = occupied.get(cell, 0) + 1
            if b.get("match") == "matched" and b.get("base") and b.get("offer_id") and all(grid[j][i] == "#" for i,j in cells):
                groups.setdefault(b["offer_id"], []).append(([x,y,w,h], cells))
        boxes = {k:rects[0][0] for k,rects in groups.items() if len(rects)==1 and all(occupied[c]==1 for c in rects[0][1])}

    rows = []
    for key in active:
        o = offers[key]
        indexed = o["indexed"]
        if indexed <= 0:
            continue
        since = o.get("continuous_since") if o.get("gap") else indexed
        if not isinstance(since, (int,float)) or not indexed <= since <= at - AGE:
            continue
        rows.append(dict(name=o.get("name") or "", base=o.get("base") or "", since=since, box=boxes.get(key)))
    return dict(at=at, expires=at+LISTING_TTL, partial=partial, observed=len(active), total=total,
                map_expires=seen+MAP_TTL if boxes else 0,
                items=sorted(rows,key=lambda r:(r["since"],r["name"],r["base"])))
