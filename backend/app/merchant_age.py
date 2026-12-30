"""Read-only, as-of-snapshot view for the overlay's merchant highlighter."""
from app.listing_priority import current

AGE = 48 * 3600
LISTING_TTL = 15 * 60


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
    # Cached screen geometry has no authoritative item or active-tab identity.
    # Do not advertise a live position; the user can search by name in the game.
    partial = (snap["partial"] or (total is not None and total != len(periods))
               or len(active) != len(periods))

    rows = []
    for key in active:
        o = offers[key]
        indexed = o["indexed"]
        if indexed <= 0:
            continue
        since = o.get("continuous_since") if o.get("gap") else indexed
        if not isinstance(since, (int,float)) or not indexed <= since <= at - AGE:
            continue
        rows.append(dict(name=o.get("name") or "", base=o.get("base") or "", since=since, box=None))
    return dict(at=at, expires=at+LISTING_TTL, partial=partial, observed=len(active), total=total,
                map_expires=0,
                items=sorted(rows,key=lambda r:(r["since"],r["name"],r["base"])))
