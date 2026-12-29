"""One definition of a confirmed merchant outcome for reports and training."""
def classify(row, now, hours=24):
    if row.get("changed"):
        return None, "repriced"
    if row.get("gap"):
        return None, "gap"
    sold = row.get("sold")
    end = sold if sold is not None else row.get("seen")
    if end is None or not 0 < end <= now:
        return None, "unknown"
    start = row.get("indexed")
    if start is None and sold is not None and row.get("elapsed") is not None:
        start = sold - row["elapsed"]
    if start is None:
        earliest, latest = row.get("start_min"), row.get("first_seen", end)
    else:
        earliest = latest = start
    if earliest is None or not 0 < earliest <= latest <= end:
        return None, "unknown"
    limit = hours * 3600
    if sold is not None:
        if end - earliest <= limit:
            return True, "sold"
        if end - latest > limit:
            return False, "late"
        return None, "interval"
    if end - latest >= limit:
        return False, "active"
    return None, "open"
